#!/usr/bin/env python3
"""Check that the device detector (split-head ONNX + numpy decode) gives the same boxes as
Ultralytics ``predict`` with the same weights. Run with the project ``.venv``.

Ultralytics letterboxes a single image to a multiple of 32 (rect), so a 1920x1080 frame
becomes 384x640 at imgsz 640: compare against the 384x640 export.

    .venv/bin/python device/tools/check_detector_parity.py \
        --onnx runs/device/models/detector_ms_budget_384x640.onnx \
        --video "/run/media/ad/smallSSD/pothole_data/datasets/test_videos/Take a pothole tour of Greater Sudbury.mp4"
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


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", default="runs/device/models/detector_ms_budget_384x640.onnx")
    ap.add_argument("--video", required=True)
    ap.add_argument("--frames", type=int, default=40, help="frames sampled evenly from the video")
    ap.add_argument("--min-conf", type=float, default=0.05, help="compare boxes at or above this score")
    ap.add_argument("--out", default="runs/device/parity_ultralytics_vs_onnx.json")
    a = ap.parse_args()

    from ultralytics import YOLO

    model = Model(ROOT / a.onnx)
    det = Detector(model, floor=0.001)
    yolo = YOLO(str(ROOT / model.meta["weights"]))
    cap = cv2.VideoCapture(a.video)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    idxs = np.linspace(n * 0.1, n * 0.95, a.frames).astype(int)
    matched, only_u, only_o, dscore, ious = 0, 0, 0, [], []
    for fi in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
        ok, frame = cap.read()
        if not ok:
            continue
        r = yolo.predict(frame, imgsz=640, conf=0.001, max_det=300, device="cpu", verbose=False)[0]
        ub = r.boxes.xyxy.numpy(); us = r.boxes.conf.numpy()
        o = det(frame)
        ob, os_ = o[:, :4], o[:, 4]
        uk, ok_ = us >= a.min_conf, os_ >= a.min_conf
        if uk.sum() and len(ob):
            m = iou_matrix(ub[uk], ob)
            best = m.argmax(1); bi = m.max(1)
            for j, (k, v) in enumerate(zip(best, bi)):
                if v >= 0.9:
                    matched += 1; ious.append(v); dscore.append(abs(us[uk][j] - os_[k]))
                else:
                    only_u += 1
        else:
            only_u += int(uk.sum())
        if ok_.sum() and len(ub):
            m = iou_matrix(ob[ok_], ub)
            only_o += int((m.max(1) < 0.9).sum())
        else:
            only_o += int(ok_.sum())
    res = {"frames": len(idxs), "min_conf": a.min_conf, "matched_iou_ge_0.9": matched,
           "ultralytics_only": only_u, "onnx_only": only_o,
           "max_abs_score_diff": float(max(dscore)) if dscore else None,
           "mean_abs_score_diff": float(np.mean(dscore)) if dscore else None,
           "min_iou_matched": float(min(ious)) if ious else None}
    print(json.dumps(res, indent=2))
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
