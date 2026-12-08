"""YOLO-family box detectors: letterbox, run, decode, map boxes back to the frame.

Two output layouts are decoded (``meta["decode"]``):

* ``split`` - one box tensor and one score tensor per stride, as written by
  ``device/export/export_detector.py`` and ``device/export/cut_yolo_onnx.py``.
  Box channels 4 = YOLO26 (DFL-free), 4*16 = YOLO11/v8 (DFL, decoded here).
  This is the layout the board uses: each tensor gets its own INT8 scale.
* ``concat`` - Ultralytics' default ONNX output [1, 4+nc, N] (xywh in input
  pixels, sigmoid scores). PC only, for checking third-party models as shipped.

``meta["postprocess"]``: ``o2o`` = YOLO26's NMS-free head (keep the top
``max_det`` scores, no NMS); ``nms`` = greedy NMS at ``meta["nms_iou"]``.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from .backends import Model


def letterbox(img: np.ndarray, hw: tuple[int, int], pad: int = 114) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Ultralytics LetterBox(auto=False, center=True): resize keeping aspect, pad to hw."""
    h, w = img.shape[:2]
    nh, nw = hw
    r = min(nh / h, nw / w)
    uw, uh = int(round(w * r)), int(round(h * r))
    if (uw, uh) != (w, h):
        img = cv2.resize(img, (uw, uh), interpolation=cv2.INTER_LINEAR)
    dw, dh = (nw - uw) / 2, (nh - uh) / 2
    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
    img = cv2.copyMakeBorder(img, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(pad, pad, pad))
    return img, r, (left, top)


def nms(boxes: np.ndarray, scores: np.ndarray, iou: float, max_det: int) -> np.ndarray:
    """Greedy class-agnostic NMS, returns kept indices sorted by score."""
    order = np.argsort(-scores)
    keep = []
    x1, y1, x2, y2 = boxes.T
    area = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    while order.size and len(keep) < max_det:
        i = order[0]
        keep.append(i)
        rest = order[1:]
        iw = np.clip(np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]), 0, None)
        ih = np.clip(np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]), 0, None)
        inter = iw * ih
        o = inter / (area[i] + area[rest] - inter + 1e-9)
        order = rest[o <= iou]
    return np.asarray(keep, np.int64)


def _logit(p: float) -> float:
    p = min(max(p, 1e-7), 1 - 1e-7)
    return float(np.log(p / (1 - p)))


def decode_split(outs: list[np.ndarray], strides: list[int], floor: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-stride (box, score-logit) pairs -> xyxy boxes in input pixels, scores, class ids."""
    thr = _logit(floor)
    all_b, all_s, all_c = [], [], []
    for i, s in enumerate(strides):
        b, c = outs[2 * i][0], outs[2 * i + 1][0]  # [4 or 4*reg, H, W], [nc, H, W]
        nc, h, w = c.shape
        logit = c.reshape(nc, -1)
        best = logit.max(0)
        idx = np.nonzero(best >= thr)[0]  # threshold in logit space: sigmoid only on survivors
        if idx.size == 0:
            continue
        cls = logit[:, idx].argmax(0)
        sc = 1.0 / (1.0 + np.exp(-best[idx]))
        reg = b.shape[0] // 4
        d = b.reshape(4, reg, -1)[:, :, idx]  # [4, reg, k]
        if reg > 1:  # DFL: softmax over bins, expected bin index
            d = d - d.max(1, keepdims=True)
            e = np.exp(d)
            d = (e / e.sum(1, keepdims=True) * np.arange(reg, dtype=np.float32)[None, :, None]).sum(1)
        else:
            d = d[:, 0]
        gy, gx = np.divmod(idx, w)
        ax, ay = gx + 0.5, gy + 0.5
        xyxy = np.stack([ax - d[0], ay - d[1], ax + d[2], ay + d[3]], 1) * s
        all_b.append(xyxy)
        all_s.append(sc)
        all_c.append(cls)
    if not all_b:
        return np.zeros((0, 4), np.float32), np.zeros(0, np.float32), np.zeros(0, np.int64)
    return np.concatenate(all_b).astype(np.float32), np.concatenate(all_s).astype(np.float32), np.concatenate(all_c)


def decode_concat(out: np.ndarray, floor: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ultralytics [1, 4+nc, N] (cx, cy, w, h, sigmoid scores...) -> xyxy, scores, class ids."""
    p = out[0]
    scores = p[4:]
    best = scores.max(0)
    idx = np.nonzero(best >= floor)[0]
    cx, cy, w, h = p[:4, idx]
    xyxy = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], 1)
    return xyxy.astype(np.float32), best[idx].astype(np.float32), scores[:, idx].argmax(0)


class Detector:
    """Letterbox -> model -> decode -> boxes in frame pixels as an (N, 6) array:
    x1, y1, x2, y2, score, class. ``floor`` is the lowest score kept."""

    def __init__(self, model: Model, floor: float | None = None, max_det: int | None = None):
        self.model = model
        m = model.meta
        self.decode = m.get("decode_layout", "split")
        self.post = m.get("postprocess", "o2o")
        self.nms_iou = float(m.get("nms_iou", 0.7))
        self.strides = m.get("strides", [8, 16, 32])
        self.floor = float(floor if floor is not None else m.get("floor", 0.005))
        self.max_det = int(max_det if max_det is not None else m.get("max_det", 300))
        self.timing: dict[str, float] = {}

    def __call__(self, frame_bgr: np.ndarray) -> np.ndarray:
        t0 = time.perf_counter()
        img, r, (px, py) = letterbox(frame_bgr, (self.model.h, self.model.w))
        if self.model.color == "RGB":
            img = img[:, :, ::-1]
        t1 = time.perf_counter()
        outs = self.model.run(img)
        t2 = time.perf_counter()
        if self.decode == "split":
            b, s, c = decode_split(outs, self.strides, self.floor)
        else:
            b, s, c = decode_concat(outs[0], self.floor)
        if len(s):
            if self.post == "nms":
                k = nms(b, s, self.nms_iou, self.max_det)
            else:  # o2o: NMS-free, keep the top max_det
                k = np.argsort(-s)[: self.max_det]
            b, s, c = b[k], s[k], c[k]
            b = (b - np.array([px, py, px, py], np.float32)) / r
            H, W = frame_bgr.shape[:2]
            b[:, [0, 2]] = b[:, [0, 2]].clip(0, W)
            b[:, [1, 3]] = b[:, [1, 3]].clip(0, H)
        t3 = time.perf_counter()
        self.timing = {"pre_ms": (t1 - t0) * 1e3, "npu_ms": (t2 - t1) * 1e3, "post_ms": (t3 - t2) * 1e3}
        return np.concatenate([b, s[:, None], c[:, None].astype(np.float32)], 1) if len(s) else np.zeros((0, 6), np.float32)
