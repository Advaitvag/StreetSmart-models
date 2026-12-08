#!/usr/bin/env python3
"""Which motion model predicts where a pothole box will be one sample (0.2 s) later?

For every confident detection (score >= --src) in a sampled frame t, its box is moved to
frame t + every with each candidate motion model, and it counts as a hit if a detection
(score >= --dst) in frame t + every overlaps the moved box at IoU >= --iou. Pairs that
cross a verified cut are skipped. Same cached detections for every model, so only the
prediction differs. No labels: a "hit" means the detector fired where the model said the
box would be, which is what the tracker needs.

Models:
  identity        box stays where it was (what plain IoU tracking assumes)
  direct 5fps     homography from LK between the two sampled frames
  chain N fps     product of the homographies between frames N times a second (camera frames
                  in between the samples are read only for this; no NPU work on them)
If no homography is found for a pair, the box stays where it was (as in the tracker).

    .venv/bin/python device/tools/eval_motion.py --video ".../Sudbury.mp4" \
        --cache runs/device/cache/sudbury_ms_budget_384x640.npz
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.motion import RoadMotion, warp_boxes  # noqa: E402
from tools_common import SUDBURY_CUTS, iou  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--every", type=int, default=6)
    ap.add_argument("--src", type=float, default=0.5)
    ap.add_argument("--dst", type=float, default=0.25)
    ap.add_argument("--iou", type=float, default=0.3)
    ap.add_argument("--out", default="runs/device/motion_eval.json")
    a = ap.parse_args()
    z = np.load(ROOT / a.cache)
    dets = {int(k[1:]): z[k] for k in z.files}
    cuts = sorted(SUDBURY_CUTS)
    cap = cv2.VideoCapture(a.video)
    # name -> (stride in camera frames, RoadMotion kwargs). stride == every: direct between samples;
    # smaller strides chain the homographies of the steps in between.
    configs = {
        "direct 5fps (default)": (a.every, {}),
        "direct 5fps (q .001, ransac 4, win 31, lower 60%)": (a.every, dict(quality=0.001, ransac_px=4.0, win=31, top=0.4)),
        "chain 30fps (default)": (1, {}),
        "chain 30fps w320": (1, dict(width=320)),
        "chain 15fps (default)": (2, {}),
        "chain 15fps (q .001, ransac 4, win 31, lower 60%)": (2, dict(quality=0.001, ransac_px=4.0, win=31, top=0.4)),
        "chain 10fps (q .001, ransac 4, win 31, lower 60%)": (3, dict(quality=0.001, ransac_px=4.0, win=31, top=0.4)),
    }
    for st, _ in configs.values():
        assert a.every % st == 0
    est = {k: RoadMotion(**kw) for k, (st, kw) in configs.items()}
    acc = {k: np.eye(3) for k in configs}
    Hs = {k: {} for k in configs}  # sample frame -> H from the previous sample (None = unknown)
    found = {k: [0, 0] for k in configs}
    ms = {k: [] for k in configs}
    fi = 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if fi in cuts:
            for k in configs:
                est[k].reset(); acc[k] = None
        for k, (st, _) in configs.items():
            if fi % st:
                continue
            H = est[k].update(f)
            ms[k].append(est[k].last["ms"])
            if est[k].last.get("tracked") is not None or est[k].last["ok"]:
                found[k][1] += 1
                found[k][0] += int(H is not None)
            if acc[k] is not None:
                acc[k] = (H if H is not None else np.eye(3)) @ acc[k]
            if fi % a.every == 0:
                Hs[k][fi] = acc[k]
                acc[k] = np.eye(3)
        fi += 1
    n_frames = fi
    res = {k: [0, 0] for k in ["identity"] + list(configs)}
    for t in range(0, n_frames - a.every, a.every):
        u = t + a.every
        if any(t < c <= u for c in cuts) or t not in dets or u not in dets:
            continue
        src = dets[t][dets[t][:, 4] >= a.src, :4]
        dst = dets[u][dets[u][:, 4] >= a.dst, :4]
        if len(src) == 0:
            continue
        for name, H in [("identity", np.eye(3))] + [(k, Hs[k].get(u)) for k in configs]:
            pred = warp_boxes(src, H) if H is not None else src
            hit = (iou(pred, dst).max(1) >= a.iou) if len(dst) else np.zeros(len(src), bool)
            res[name][0] += int(hit.sum())
            res[name][1] += len(src)
    out = {"settings": vars(a),
           "hit_rate": {k: round(v[0] / max(v[1], 1), 3) for k, v in res.items()},
           "boxes": res["identity"][1],
           "homography_found_share_per_step": {k: round(v[0] / max(v[1], 1), 3) for k, v in found.items()},
           "lk_ms_per_step_this_pc_median": {k: round(float(np.median(v)), 1) for k, v in ms.items()},
           "lk_ms_per_second_of_video_this_pc": {k: round(float(np.median(ms[k])) * 30 / configs[k][0])
                                                 for k in configs}}
    print(json.dumps(out, indent=1))
    (ROOT / a.out).write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
