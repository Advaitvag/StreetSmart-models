"""Face and vehicle detection and blurring (REQ-04, NFR-07).

Plates are hidden by blurring every vehicle they could be on, not by finding the plates:
a stock COCO YOLO26s at 384x640 (car, motorcycle, bus, truck) covered every real plate the
plate model found on Sudbury, at 12.5 instead of 111.8 GFLOPs, and the plate model's other
boxes were signs, walls and snow (StreetSmart_docs/Code/Device_ML_Pipeline.md, Privacy). The
plate model can still be added (``plate``) on top. Faces: YuNet on the full 1080p frame.

Runs once per pothole record on the best frame, and on every frame of the
+-5 s clips while parked. Nothing leaves the unit, and no image is written to the queue,
before it has been through ``Privacy.apply``. If detection fails, the record is saved
without images (sheet 2 of the software flow).

Recall matters more than precision here: a missed plate is a privacy failure, an extra
blurred patch costs nothing. So thresholds are low and boxes get a margin.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from .backends import Model
from .detector import Detector, nms


class YuNet:
    """OpenCV Zoo YuNet on the whole frame (padded to the model size, no resize when they match)."""

    def __init__(self, model: Model, floor: float | None = None):
        self.model = model
        self.floor = float(floor if floor is not None else model.meta.get("floor", 0.5))
        self.nms_iou = float(model.meta.get("nms_iou", 0.3))
        self.names = model.meta["outputs"]

    def __call__(self, frame_bgr: np.ndarray) -> np.ndarray:
        H, W = frame_bgr.shape[:2]
        r = min(self.model.h / H, self.model.w / W)
        img = frame_bgr if r == 1 else cv2.resize(frame_bgr, (int(round(W * r)), int(round(H * r))))
        img = cv2.copyMakeBorder(img, 0, self.model.h - img.shape[0], 0, self.model.w - img.shape[1],
                                 cv2.BORDER_CONSTANT, value=(0, 0, 0))
        o = dict(zip(self.names, self.model.run(img)))
        boxes, scores = [], []
        for s in (8, 16, 32):
            cols = self.model.w // s
            cls = np.clip(o[f"cls_{s}"].reshape(-1), 0, 1)
            obj = np.clip(o[f"obj_{s}"].reshape(-1), 0, 1)
            sc = np.sqrt(cls * obj)
            idx = np.nonzero(sc >= self.floor)[0]
            if idx.size == 0:
                continue
            b = o[f"bbox_{s}"].reshape(-1, 4)[idx]
            row, col = np.divmod(idx, cols)
            cx, cy = (col + b[:, 0]) * s, (row + b[:, 1]) * s
            w, h = np.exp(b[:, 2]) * s, np.exp(b[:, 3]) * s
            boxes.append(np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], 1) / r)
            scores.append(sc[idx])
        if not boxes:
            return np.zeros((0, 5), np.float32)
        b, s = np.concatenate(boxes), np.concatenate(scores)
        k = nms(b, s, self.nms_iou, 200)
        return np.concatenate([b[k], s[k, None]], 1).astype(np.float32)


def blur_boxes(img: np.ndarray, boxes: np.ndarray, margin: float = 0.25) -> np.ndarray:
    """Pixelate then blur each box (+ margin on every side). Returns a new image."""
    out = img.copy()
    H, W = img.shape[:2]
    for x1, y1, x2, y2 in boxes[:, :4]:
        bw, bh = x2 - x1, y2 - y1
        a = int(max(0, x1 - margin * bw)); b = int(max(0, y1 - margin * bh))
        c = int(min(W, x2 + margin * bw + 1)); d = int(min(H, y2 + margin * bh + 1))
        if c - a < 2 or d - b < 2:
            continue
        roi = out[b:d, a:c]
        small = cv2.resize(roi, (max(1, (c - a) // 8), max(1, (d - b) // 8)), interpolation=cv2.INTER_AREA)
        roi = cv2.resize(small, (c - a, d - b), interpolation=cv2.INTER_LINEAR)
        k = max(3, ((min(c - a, d - b) // 4) | 1))
        out[b:d, a:c] = cv2.GaussianBlur(roi, (k, k), 0)
    return out


class Privacy:
    """Faces, vehicles (and optionally plates) on the whole frame, then blur.

    ``vehicle_margin``: vehicle boxes already contain their plate, so they get a small margin
    (for box jitter), not the 0.25 of faces and plates.

    ``face_max_px``: face boxes taller than this are not faces and are not blurred. A face
    (~0.25 m) is only that tall within ~0.6 m of the lens (height ~= focal_px * 0.25 / distance),
    i.e. pressed against the windshield. YuNet returns 465-614 px "faces" over empty road on
    Sudbury, and their blur erased the pothole in 17 of 448 records. Set it from the lens focal
    length at install (~0.4 x focal_px); None keeps every box. Ignored boxes are returned under
    "faces_ignored" so the record can list them for audit.
    """

    def __init__(self, face: YuNet | None, plate: Detector | None = None, vehicle: Detector | None = None,
                 margin: float = 0.25, vehicle_margin: float = 0.05, face_max_px: float | None = None):
        self.face, self.plate, self.vehicle = face, plate, vehicle
        self.margin, self.vehicle_margin, self.face_max_px = margin, vehicle_margin, face_max_px
        self.timing: dict[str, float] = {}

    def detect(self, frame_bgr: np.ndarray) -> dict[str, np.ndarray]:
        none = np.zeros((0, 5), np.float32)
        t0 = time.perf_counter()
        faces = self.face(frame_bgr) if self.face else none
        t1 = time.perf_counter()
        vehicles = self.vehicle(frame_bgr)[:, :5] if self.vehicle else none
        t2 = time.perf_counter()
        plates = self.plate(frame_bgr)[:, :5] if self.plate else none
        self.timing = {"face_ms": (t1 - t0) * 1e3, "vehicle_ms": (t2 - t1) * 1e3,
                       "plate_ms": (time.perf_counter() - t2) * 1e3}
        ignored = none
        if self.face_max_px is not None and len(faces):
            big = (faces[:, 3] - faces[:, 1]) > self.face_max_px
            faces, ignored = faces[~big], faces[big]
        return {"faces": faces, "vehicles": vehicles, "plates": plates, "faces_ignored": ignored}

    def apply(self, frame_bgr: np.ndarray, dets: dict[str, np.ndarray]) -> np.ndarray:
        small = [d[:, :4] for d in (dets["faces"], dets.get("plates", np.zeros((0, 5)))) if len(d)]
        out = blur_boxes(frame_bgr, np.concatenate(small), self.margin) if small else frame_bgr.copy()
        if len(dets.get("vehicles", ())):
            out = blur_boxes(out, dets["vehicles"][:, :4], self.vehicle_margin)
        return out
