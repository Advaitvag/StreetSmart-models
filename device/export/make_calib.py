#!/usr/bin/env python3
"""Make letterboxed image sets at a model's input size, for INT8 calibration and for the
INT8-vs-FP32 simulator check.

    # calibration: train split only, weighted toward dashcam-like sources
    .venv/bin/python device/export/make_calib.py --set calib --size 384 640 --n 300
    # simulator check: images from the selection val set (labels mapped later)
    .venv/bin/python device/export/make_calib.py --set eval --size 640 640 --n 300

Writes runs/device/calib/<set>_<H>x<W>/*.png, a list file <set>_<H>x<W>.txt (one path per
line, what rknn.build(dataset=...) and to_rknn.py --sim read) and <set>_<H>x<W>.csv with the
original image, letterbox scale and padding. Never uses test images. Seeded, so reruns
give the same set. Replace with the team's own Arducam frames once they exist.
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.detector import letterbox  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CALIB_WEIGHTS = {"BharatPotHole": 60, "HRP4K": 60, "RDD": 60, "Stellenbosch": 60, "PData": 20,
                 "CuratedRGB": 15, "Roboflow-YOLOv8": 10, "dataset-generic": 15}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["calib", "eval"], required=True)
    ap.add_argument("--size", type=int, nargs=2, required=True, metavar=("H", "W"))
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--eval-csv", default="datasets/selection_val_v3/selection.csv")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--resize", choices=["letterbox", "stretch"], default="letterbox",
                    help="letterbox = detectors; stretch = road segmentation (whole frame to the input size)")
    a = ap.parse_args()

    rng = random.Random(a.seed)
    h, w = a.size
    if a.set == "calib":
        rows = [r for r in csv.DictReader(open(ROOT / a.split / "sources.csv")) if r["split"] == "train"]
        by = {}
        for r in rows:
            by.setdefault(r["source"], []).append(ROOT / a.split / "train" / "images" / r["image"])
        total = sum(CALIB_WEIGHTS.values())
        picks = []
        for src, k in CALIB_WEIGHTS.items():
            pool = sorted(by.get(src, []))
            picks += [(p, src, "") for p in rng.sample(pool, min(len(pool), round(a.n * k / total)))]
    else:
        rows = list(csv.DictReader(open(ROOT / a.eval_csv)))
        rows.sort(key=lambda r: r["image"])
        picks = [(Path(r["original"]), r["source"], r["kind"]) for r in rng.sample(rows, min(a.n, len(rows)))]

    name = f"{a.set}_{h}x{w}" + ("_stretch" if a.resize == "stretch" else "")
    out_dir = ROOT / "runs/device/calib" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    lst, meta = [], []
    for i, (p, src, kind) in enumerate(picks):
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is None:
            raise SystemExit(f"cannot read {p}")
        if a.resize == "stretch":
            lb, r, (px, py) = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA), float("nan"), (0, 0)
        else:
            lb, r, (px, py) = letterbox(img, (h, w))
        q = out_dir / f"{i:04d}.png"
        cv2.imwrite(str(q), lb)
        lst.append(str(q))
        meta.append({"lb": str(q), "original": str(p), "source": src, "kind": kind, "r": r, "pad_x": px,
                     "pad_y": py, "orig_w": img.shape[1], "orig_h": img.shape[0]})
    (ROOT / "runs/device/calib" / f"{name}.txt").write_text("\n".join(lst) + "\n")
    with open(ROOT / "runs/device/calib" / f"{name}.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(meta[0]))
        wr.writeheader()
        wr.writerows(meta)
    print(f"{len(lst)} images -> runs/device/calib/{name}.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
