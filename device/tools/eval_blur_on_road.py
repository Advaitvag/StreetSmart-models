#!/usr/bin/env python3
"""Which face/vehicle/plate blur boxes in a run sit on bare road? (input for the privacy false-box rule)

On Sudbury, YuNet returns 450-600 px "faces" over empty road (scores 0.51-0.72), and their blur
erases the pothole in the saved crop. A real face is on a person, never on the road surface, so
the share of a blur box that the road mask calls road should separate them. For every blur box
in a run's records this re-reads the ORIGINAL (unblurred) frame from the video, runs the road
model, and reports the box's size, score, road share and overlap with the pothole box, and a
montage of the boxes sorted by road share for checking by eye.

    .venv/bin/python device/tools/eval_blur_on_road.py --run runs/device/sudbury_full --video ".../Sudbury.mp4"
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.roadseg import RoadSeg, road_share  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--roadseg", default="runs/device/models/roadseg_segformer_b0_288x512.onnx")
    a = ap.parse_args()
    run = ROOT / a.run
    recs = [json.load(open(f)) for f in sorted(glob.glob(str(run / "records" / "*.json")))]
    seg = RoadSeg(Model(ROOT / a.roadseg))
    cap = cv2.VideoCapture(a.video)
    rows, tiles = [], []
    for r in recs:
        boxes = [(k, b) for k in ("faces", "vehicles", "plates") for b in (r.get("blurred") or {}).get(k, [])]
        if not boxes:
            continue
        cap.set(cv2.CAP_PROP_POS_FRAMES, r["frame"])
        ok, f = cap.read()
        if not ok:
            continue
        H, W = f.shape[:2]
        mask = seg(f)
        bb = np.array([b[:4] for _, b in boxes], np.float32)
        share = road_share(mask, bb, (H, W))
        px1, py1, px2, py2 = r["box_xyxy"]
        for (k, b), s in zip(boxes, share):
            ix = max(0, min(b[2], px2) - max(b[0], px1)) * max(0, min(b[3], py2) - max(b[1], py1))
            rows.append({"track_id": r["track_id"], "kind": k, "score": b[4], "w": round(b[2] - b[0]),
                         "h": round(b[3] - b[1]), "road_share": round(float(s), 3),
                         "covers_pothole": round(ix / max((px2 - px1) * (py2 - py1), 1e-9), 3)})
            x1, y1, x2, y2 = (int(v) for v in b[:4])
            pad = max(8, (y2 - y1) // 3)
            c = f[max(0, y1 - pad):min(H, y2 + pad), max(0, x1 - pad):min(W, x2 + pad)]
            if c.size:
                t = cv2.resize(c, (128, 96))
                cv2.putText(t, f"{k[0]} {b[4]:.2f} rs{s:.2f}", (2, 10), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (0, 255, 255), 1)
                tiles.append((float(s), t))
    out = run / "blur_on_road.json"
    summary = {}
    for k in ("faces", "vehicles", "plates"):
        v = [x for x in rows if x["kind"] == k]
        if not v:
            continue
        rs = np.array([x["road_share"] for x in v])
        summary[k] = {"boxes": len(v), **{f"road_share_ge_{t}": int((rs >= t).sum()) for t in (0.3, 0.5, 0.7, 0.9)},
                      "covering_pothole_ge_0.5": int(sum(x["covers_pothole"] >= 0.5 for x in v)),
                      "covering_pothole_ge_0.5_and_road_ge_0.5": int(sum(x["covers_pothole"] >= 0.5 and x["road_share"] >= 0.5 for x in v))}
    out.write_text(json.dumps({"summary": summary, "boxes": rows}, indent=1))
    print(json.dumps(summary, indent=1))
    tiles.sort(key=lambda t: -t[0])
    if tiles:
        grid = [np.concatenate([t for _, t in tiles[i:i + 12]] + [np.zeros((96, 128, 3), np.uint8)] * (12 - len(tiles[i:i + 12])), 1)
                for i in range(0, min(len(tiles), 120), 12)]
        cv2.imwrite(str(run / "blur_on_road.jpg"), np.concatenate(grid, 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
