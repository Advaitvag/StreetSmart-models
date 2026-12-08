#!/usr/bin/env python3
"""Can the context frame be stored small, with face/plate detection run on that small image?

The current pipeline runs the plate model (YOLO11s, 112 GFLOPs) and YuNet on the full 1080p
frame for every record, and stores the full frame. On Sudbury almost every blur box is in the
context frame, not in the pothole crop (6 of 340 touch the crop), and plates are tiny (median
20x12 px). If the context frame is stored at --store (default 640x360, 1/3 scale), detection can
run on that small image (plate model at 384x640: ~13 GFLOPs). The risk is a face or plate that
the small pass misses but that is still readable in the stored image. This counts, on Sudbury
frames, the full-resolution boxes the small pass does not cover, gives their size in the stored
image, and saves them in a montage at stored scale for checking by eye.

    .venv/bin/python device/tools/eval_privacy_scale.py --video ".../Sudbury.mp4"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import Detector  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
YUNET = "runs/device/third_party/opencv_yunet/face_detection_yunet_2023mar.onnx"


def covered(full: np.ndarray, small: np.ndarray, margin: float = 0.25) -> np.ndarray:
    """Share of each full-res box inside the union of the small-pass boxes (with the blur margin)."""
    out = np.zeros(len(full))
    for i, b in enumerate(full):
        x1, y1, x2, y2 = b[:4]
        area = max((x2 - x1) * (y2 - y1), 1e-9)
        m = np.zeros((max(1, int(y2 - y1)), max(1, int(x2 - x1))), bool)
        for s in small:
            w, h = s[2] - s[0], s[3] - s[1]
            sx1, sy1, sx2, sy2 = s[0] - margin * w, s[1] - margin * h, s[2] + margin * w, s[3] + margin * h
            m[max(0, int(sy1 - y1)):max(0, int(sy2 - y1)), max(0, int(sx1 - x1)):max(0, int(sx2 - x1))] = True
        out[i] = m.mean() if area > 0 else 0
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--start-s", type=float, default=28.6)
    ap.add_argument("--end-s", type=float, default=418.0)
    ap.add_argument("--every-s", type=float, default=2.0)
    ap.add_argument("--store", type=int, nargs=2, default=[360, 640], metavar=("H", "W"))
    ap.add_argument("--plate-full", default="runs/device/models/plate_yolo11s_1088x1920.onnx")
    ap.add_argument("--plate-small", default="runs/device/models/plate_yolo11s_384x640.onnx")
    ap.add_argument("--t-plate", type=float, default=0.3, help="full-res plate boxes that count")
    ap.add_argument("--t-face", type=float, default=0.5, help="full-res face boxes that count")
    ap.add_argument("--floor-plate", type=float, default=0.2, help="small-pass plate floor")
    ap.add_argument("--floor-face", type=float, default=0.3, help="small-pass face floor")
    ap.add_argument("--face-max-px", type=float, default=300.0)
    ap.add_argument("--out", default="runs/device/privacy_scale")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    sh, sw = a.store
    pf = Detector(Model(ROOT / a.plate_full), floor=a.t_plate)
    ps = Detector(Model(ROOT / a.plate_small), floor=a.floor_plate)
    yf = cv2.FaceDetectorYN.create(str(ROOT / YUNET), "", (1920, 1080), a.t_face, 0.3, 5000)
    ys = cv2.FaceDetectorYN.create(str(ROOT / YUNET), "", (sw, sh), a.floor_face, 0.3, 5000)
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    res = {"plates": [], "faces": []}
    tiles = []
    t = a.start_s
    n_frames = 0
    while t <= a.end_s:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
        ok, f = cap.read()
        t += a.every_s
        if not ok:
            continue
        n_frames += 1
        H, W = f.shape[:2]
        k = W / sw
        small = cv2.resize(f, (sw, sh), interpolation=cv2.INTER_AREA)
        _, fa = yf.detect(f)
        _, fb = ys.detect(small)
        faces_full = np.zeros((0, 5)) if fa is None else np.c_[fa[:, 0], fa[:, 1], fa[:, 0] + fa[:, 2], fa[:, 1] + fa[:, 3], fa[:, 14]]
        faces_full = faces_full[(faces_full[:, 3] - faces_full[:, 1]) <= a.face_max_px]
        faces_small = np.zeros((0, 5)) if fb is None else np.c_[fb[:, 0], fb[:, 1], fb[:, 0] + fb[:, 2], fb[:, 1] + fb[:, 3], fb[:, 14]]
        faces_small[:, :4] *= k
        plates_full = pf(f)[:, :5]
        plates_small = ps(small)[:, :5]
        plates_small[:, :4] *= k
        for kind, full, sm in (("plates", plates_full, plates_small), ("faces", faces_full, faces_small)):
            cov = covered(full, sm)
            for b, c in zip(full, cov):
                rec = {"frame": int(round((t - a.every_s) * fps)), "score": round(float(b[4]), 3),
                       "w_full": round(float(b[2] - b[0])), "h_full": round(float(b[3] - b[1])),
                       "w_stored": round(float(b[2] - b[0]) / k, 1), "h_stored": round(float(b[3] - b[1]) / k, 1),
                       "covered": round(float(c), 2)}
                res[kind].append(rec)
                if c < 0.8:  # missed by the small pass: show it at stored scale (x4 nearest, for viewing)
                    x1, y1, x2, y2 = (b[:4] / k).astype(int)
                    p = max(6, (y2 - y1))
                    crop = small[max(0, y1 - p):min(sh, y2 + p), max(0, x1 - 2 * p):min(sw, x2 + 2 * p)]
                    if crop.size:
                        v = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
                        v = cv2.resize(v, (192, 128))
                        cv2.putText(v, f"{kind[0]} {b[4]:.2f} {rec['w_stored']:.0f}x{rec['h_stored']:.0f}px", (2, 11),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 255, 255), 1)
                        tiles.append(v)
    summary = {"frames": n_frames, "store": [sh, sw]}
    for kind in ("plates", "faces"):
        v = res[kind]
        missed = [x for x in v if x["covered"] < 0.8]
        ws = np.array([x["w_stored"] for x in missed]) if missed else np.zeros(1)
        summary[kind] = {"full_res_boxes": len(v), "covered_by_small_pass": len(v) - len(missed), "missed": len(missed),
                         "missed_width_in_stored_px_p50_p90_max": [round(float(np.percentile(ws, 50)), 1),
                                                                   round(float(np.percentile(ws, 90)), 1), round(float(ws.max()), 1)]}
    (out / "summary.json").write_text(json.dumps({"summary": summary, "settings": vars(a), "boxes": res}, indent=1))
    if tiles:
        rows = [np.concatenate(tiles[i:i + 8] + [np.zeros((128, 192, 3), np.uint8)] * (8 - len(tiles[i:i + 8])), 1)
                for i in range(0, min(len(tiles), 96), 8)]
        cv2.imwrite(str(out / "missed_at_stored_scale.jpg"), np.concatenate(rows, 0))
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
