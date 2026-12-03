#!/usr/bin/env python3
"""Structural audit of a YOLO split's labels, per split and source.

Checks every label file (reads text only, no images): lines that are not
"0 cx cy w h", classes other than 0, coordinates outside 0..1 or boxes that
leave the image, zero/negative sizes, exact and near duplicate boxes (IoU >= 0.9
in one image), boxes nested inside another box, implausibly tiny (< 0.01% of
the image) or huge (> 80%) boxes, extreme aspect ratios (> 8:1), images with
many boxes, images without a label file. Prints a per-source table of box
statistics so labelling-style differences between sources stand out, and
writes every flagged label file to ``--out`` (JSON) for a visual check.

    .venv/bin/python scripts/audit_labels.py --split datasets/clean_split_v3neg_1280
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np


def iou_matrix(b: np.ndarray) -> np.ndarray:
    x1, y1, x2, y2 = b[:, 0] - b[:, 2] / 2, b[:, 1] - b[:, 3] / 2, b[:, 0] + b[:, 2] / 2, b[:, 1] + b[:, 3] / 2
    iw = np.clip(np.minimum(x2[:, None], x2[None]) - np.maximum(x1[:, None], x1[None]), 0, None)
    ih = np.clip(np.minimum(y2[:, None], y2[None]) - np.maximum(y1[:, None], y1[None]), 0, None)
    inter = iw * ih
    area = b[:, 2] * b[:, 3]
    return inter / (area[:, None] + area[None] - inter + 1e-12), inter / (area[:, None] + 1e-12)


def main(a: argparse.Namespace) -> int:
    split = Path(a.split)
    rows = list(csv.DictReader(open(split / "sources.csv")))
    stats = defaultdict(lambda: {"images": 0, "empty": 0, "boxes": [], "per_img": []})
    issues = defaultdict(list)
    for r in rows:
        key = (r["split"], r["source"])
        lab = split / r["split"] / "labels" / (Path(r["image"]).stem + ".txt")
        s = stats[key]
        s["images"] += 1
        if not lab.exists():
            issues["no label file"].append(str(lab))
            s["empty"] += 1
            s["per_img"].append(0)
            continue
        boxes = []
        for ln, line in enumerate(lab.read_text().splitlines(), 1):
            v = line.split()
            if not v:
                continue
            if len(v) != 5:
                issues["malformed line"].append(f"{lab}:{ln}")
                continue
            try:
                c, cx, cy, w, h = int(v[0]), *map(float, v[1:])
            except ValueError:
                issues["malformed line"].append(f"{lab}:{ln}")
                continue
            if c != 0:
                issues["class not 0"].append(f"{lab}:{ln}")
            if w <= 0 or h <= 0:
                issues["zero/negative size"].append(f"{lab}:{ln}")
                continue
            if min(cx - w / 2, cy - h / 2) < -0.01 or max(cx + w / 2, cy + h / 2) > 1.01:
                issues["box outside image"].append(f"{lab}:{ln}")
            boxes.append([cx, cy, w, h])
        b = np.array(boxes).reshape(-1, 4)
        s["per_img"].append(len(b))
        if not len(b):
            s["empty"] += 1
            continue
        s["boxes"] += b.tolist()
        area, ar = b[:, 2] * b[:, 3], np.maximum(b[:, 2] / b[:, 3], b[:, 3] / b[:, 2])
        if (area < 1e-4).any():
            issues["tiny box (<0.01% of image)"].append(str(lab))
        if (area > 0.8).any():
            issues["huge box (>80% of image)"].append(str(lab))
        if (ar > 8).any():
            issues["aspect ratio > 8:1"].append(str(lab))
        if len(b) >= a.many:
            issues[f">= {a.many} boxes in one image"].append(str(lab))
        if len(b) > 1:
            iou, cover = iou_matrix(b)
            np.fill_diagonal(iou, 0)
            np.fill_diagonal(cover, 0)
            if (iou >= 0.999).any():
                issues["exact duplicate box"].append(str(lab))
            elif (iou >= 0.9).any():
                issues["near-duplicate box (IoU>=0.9)"].append(str(lab))
            if (cover >= 0.95).any() and not (iou >= 0.9).any():
                issues["box inside another box"].append(str(lab))

    print(f"{'split':5s} {'source':16s} {'images':>7s} {'no-pothole':>10s} {'boxes':>7s} {'box/img':>7s} "
          f"{'max':>4s} {'med area%':>9s} {'<0.1%':>6s} {'>10%':>6s} {'med w/h':>7s}")
    for (sp, src), s in sorted(stats.items()):
        b = np.array(s["boxes"]).reshape(-1, 4)
        pos = [n for n in s["per_img"] if n]
        area = b[:, 2] * b[:, 3] if len(b) else np.array([np.nan])
        print(f"{sp:5s} {src:16s} {s['images']:7d} {s['empty']:10d} {len(b):7d} "
              f"{(np.mean(pos) if pos else 0):7.2f} {max(s['per_img']):4d} {np.median(area) * 100:9.2f} "
              f"{(area < 0.001).mean() * 100:5.1f}% {(area > 0.1).mean() * 100:5.1f}% "
              f"{(np.median(b[:, 2] / b[:, 3]) if len(b) else float('nan')):7.2f}")
    print("\nissues (label files):")
    for k, v in sorted(issues.items(), key=lambda kv: -len(kv[1])):
        by = Counter(Path(x.split(":")[0]).parts[-3] for x in v)
        print(f"  {k:34s} {len(v):6d}   by split {dict(by)}")
    if not issues:
        print("  none")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(issues, indent=1) + "\n")
    print(f"\n-> {a.out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--split", default="datasets/clean_split_v3neg_1280")
    p.add_argument("--many", type=int, default=20)
    p.add_argument("--out", default="runs/data_audit/label_issues.json")
    raise SystemExit(main(p.parse_args()))
