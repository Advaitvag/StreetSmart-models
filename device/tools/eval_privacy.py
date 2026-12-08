#!/usr/bin/env python3
"""Compare face / plate detector candidates on test-video frames (no labels: by-eye review).

Runs each candidate on frames sampled every ``--step-s`` seconds, saves every detection with
its score, and draws crop montages sorted by score, so precision at each threshold can be
judged by eye and models compared by what one finds that another misses. This is not the
NFR-07 measurement (>= 95% of faces and plates found): that needs frames labelled by a
person, see StreetSmart_docs/Code/Device_ML_Pipeline.md.

    .venv/bin/python device/tools/eval_privacy.py --video ".../Take a pothole tour of Greater Sudbury.mp4"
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
from pipeline.privacy import YuNet  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
M = ROOT / "runs/device/models"
CANDIDATES = {
    "plate_yolo11n_1088x1920": "plate", "plate_yolo11s_1088x1920": "plate", "plate_yolo26n_1088x1920": "plate",
    "plate_yolo11s_640x640": "plate", "face_yunet_1088x1920": "face",
}


def montage(crops: list[tuple[np.ndarray, str]], cols: int = 10, size: int = 128) -> np.ndarray:
    tiles = []
    for im, lab in crops:
        t = cv2.resize(im, (size, size // 2 * 1), interpolation=cv2.INTER_LINEAR) if im.size else np.zeros((size // 2, size, 3), np.uint8)
        t = cv2.copyMakeBorder(t, 14, 0, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        cv2.putText(t, lab, (2, 11), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 255, 255), 1)
        tiles.append(t)
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    return np.concatenate([np.concatenate(tiles[i:i + cols], 1) for i in range(0, len(tiles), cols)], 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--from-s", type=float, default=28.6, help="skip the intro cards")
    ap.add_argument("--to-s", type=float, default=418.0, help="skip the end card")
    ap.add_argument("--step-s", type=float, default=2.0)
    ap.add_argument("--floor", type=float, default=0.1)
    ap.add_argument("--models", nargs="*", default=list(CANDIDATES))
    ap.add_argument("--out", default="runs/device/privacy_eval")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = {}
    for t in np.arange(a.from_s, a.to_s, a.step_s):
        fi = int(round(t * fps))
        cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok, f = cap.read()
        if ok:
            frames[fi] = f
    res, summary = {}, {}
    for name in a.models:
        m = Model(M / f"{name}.onnx")
        det = YuNet(m, floor=a.floor) if CANDIDATES[name] == "face" else Detector(m, floor=a.floor)
        dets, ms = {}, []
        for fi, f in frames.items():
            d = det(f)[:, :5]
            ms.append(m.last_ms)
            dets[fi] = d.tolist()
        res[name] = dets
        allsc = np.array([d[4] for v in dets.values() for d in v]) if any(dets.values()) else np.zeros(0)
        summary[name] = {"frames": len(frames), "pc_cpu_ms_median": round(float(np.median(ms)), 1),
                         **{f"boxes_ge_{t}": int((allsc >= t).sum()) for t in (0.1, 0.2, 0.3, 0.5, 0.7)},
                         **{f"frames_with_box_ge_{t}": int(sum(any(d[4] >= t for d in v) for v in dets.values())) for t in (0.3, 0.5)}}
        crops = []
        for fi, v in dets.items():
            for d in v:
                x1, y1, x2, y2, s = d
                w, h = x2 - x1, y2 - y1
                a_, b_ = int(max(0, x1 - w)), int(max(0, y1 - h))
                c_, d_ = int(min(1920, x2 + w)), int(min(1080, y2 + h))
                crops.append((s, frames[fi][b_:d_, a_:c_], f"{s:.2f} f{fi}"))
        crops.sort(key=lambda c: -c[0])
        if crops:
            # every detection >= floor, highest first, at most 200
            cv2.imwrite(str(out / f"{name}_crops.jpg"), montage([(c[1], c[2]) for c in crops[:200]]),
                        [cv2.IMWRITE_JPEG_QUALITY, 85])
        print(name, json.dumps(summary[name]))
    (out / "detections.json").write_text(json.dumps({"frames": list(frames), "dets": res}))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
