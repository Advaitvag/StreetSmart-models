#!/usr/bin/env python3
"""Make a training copy of a split where distant potholes are ignored and
unreliable recordings are left out. Never modifies the base split or any file
it links to: delete --out to undo everything.

Two fixes from the 2026-11-28 data audit (runs/data_audit):

1. Distant potholes (issue 4). Label boxes smaller than ``--min-area`` of the
   image (0.05% by default: ~10x10 px at the 640 px the model runs at, roughly a
   50 cm pothole 8 m ahead of the Arducam; geometry is an estimate) are removed
   from train and val, and their pixels are inpainted (OpenCV Telea) so the
   model sees neither a labelled pothole nor an unlabelled one there. A small box
   that touches a kept box only loses its label (inpainting would damage the kept
   pothole). Scoring must ignore the same boxes: scripts/eval_false_alarms.py
   --ignore-below.

2. Phone recordings with unreliable labels (issue 3). Images whose name starts
   with ``--exclude-prefix`` (BharatPotHole's motorbike phone recordings,
   ``signal-*``: 20-50 boxes per frame on a flooded road, some on plain wet
   asphalt) are left out of train and val until they are relabelled against
   StreetSmart_docs/Code/Labelling_Rule.md.

The test split is linked unchanged (real images, original labels), so test
scores stay comparable with every earlier model.

Layout: per-file symlinks to the real files, except inpainted images and edited
label files, which are new files in --out. Every change is listed in
--out/changes/: ignored_boxes.csv (image, original label line, area, action)
and excluded_images.csv.

    .venv/bin/python scripts/ignore_small_boxes.py \\
        --base datasets/clean_split_v3neg_1280 --out datasets/clean_split_v4_1280
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np


def link(src: Path, dst: Path) -> None:
    real = Path(os.path.realpath(src))
    os.symlink(os.path.relpath(real, dst.parent), dst)


def write_new(dst: Path, data: bytes) -> None:
    """Write a new regular file; refuse to write through a symlink."""
    if os.path.lexists(dst):
        raise SystemExit(f"refusing to overwrite {dst}")
    with open(dst, "xb") as f:
        f.write(data)


def boxes_of(label: Path) -> list[tuple[str, np.ndarray]]:
    out = []
    if label.exists():
        for line in label.read_text().splitlines():
            v = line.split()
            if len(v) == 5:
                out.append((line.strip(), np.array(list(map(float, v[1:])))))
    return out


def xyxy(b: np.ndarray, w: int, h: int, grow: float = 0.0) -> tuple[int, int, int, int]:
    cx, cy, bw, bh = b
    gw, gh = bw * (1 + grow) / 2, bh * (1 + grow) / 2
    pad = 3 if grow else 0
    return (max(0, int((cx - gw) * w) - pad), max(0, int((cy - gh) * h) - pad),
            min(w - 1, int((cx + gw) * w) + pad), min(h - 1, int((cy + gh) * h) + pad))


def touches(a: tuple, b: tuple) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def main(a: argparse.Namespace) -> int:
    base, out = Path(a.base).resolve(), Path(a.out).resolve()
    if os.path.lexists(out):
        raise SystemExit(f"{out} exists; delete it first (it holds only this script's output)")
    rows = list(csv.DictReader(open(base / "sources.csv")))
    fields = list(rows[0].keys())
    (out / "changes").mkdir(parents=True)
    kept_rows, excluded, ignored = [], [], []
    stats: Counter = Counter()
    for part in ("train", "val", "test"):
        for sub in ("images", "labels"):
            (out / part / sub).mkdir(parents=True)
    for r in rows:
        part = r["split"]
        img = base / part / "images" / r["image"]
        lab = base / part / "labels" / (img.stem + ".txt")
        dimg, dlab = out / part / "images" / img.name, out / part / "labels" / lab.name
        if part == "test":
            link(img, dimg)
            if lab.exists():
                link(lab, dlab)
            kept_rows.append(r)
            stats["test linked unchanged"] += 1
            continue
        if a.exclude_prefix and r["source"] == a.exclude_source and r["image"].startswith(a.exclude_prefix):
            excluded.append({"split": part, "image": r["image"], "source": r["source"],
                             "reason": "phone recording, labels unreliable (issue 3)"})
            stats[f"{part} excluded phone recording"] += 1
            continue
        kept_rows.append(r)
        bx = boxes_of(lab)
        small = [(l, b) for l, b in bx if b[2] * b[3] < a.min_area]
        if not small:
            link(img, dimg)
            if lab.exists():
                link(lab, dlab)
            stats[f"{part} linked unchanged"] += 1
            continue
        im = cv2.imread(str(img), cv2.IMREAD_COLOR)
        if im is None:
            raise SystemExit(f"cannot read {img}")
        h, w = im.shape[:2]
        big = [xyxy(b, w, h) for l, b in bx if b[2] * b[3] >= a.min_area]
        mask = np.zeros((h, w), np.uint8)
        for l, b in small:
            area = float(b[2] * b[3])
            g = xyxy(b, w, h, grow=a.grow)
            if any(touches(g, k) for k in big):
                action = "label_dropped_only (touches a kept box)"
            else:
                cv2.rectangle(mask, g[:2], g[2:], 255, -1)
                action = "inpainted"
            ignored.append({"split": part, "image": r["image"], "source": r["source"],
                            "label_line": l, "area_fraction": f"{area:.6f}", "action": action})
            stats[f"{part} small boxes {action.split(' ')[0]}"] += 1
        if mask.any():
            im = cv2.inpaint(im, mask, a.radius, cv2.INPAINT_TELEA)
            ok, buf = cv2.imencode(img.suffix or ".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise SystemExit(f"cannot encode {img}")
            write_new(dimg, buf.tobytes())
            stats[f"{part} images inpainted"] += 1
        else:
            link(img, dimg)
        keep = "".join(l + "\n" for l, b in bx if b[2] * b[3] >= a.min_area)
        write_new(dlab, keep.encode())
        stats[f"{part} label files edited"] += 1
        if not keep:
            stats[f"{part} images left with no pothole box"] += 1

    with open(out / "sources.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        wr.writerows(kept_rows)
    for name, items in (("ignored_boxes.csv", ignored), ("excluded_images.csv", excluded)):
        with open(out / "changes" / name, "w", newline="") as f:
            if items:
                wr = csv.DictWriter(f, fieldnames=list(items[0].keys()))
                wr.writeheader()
                wr.writerows(items)
    for extra in ("data_unseen_by_night.yaml", "test_unseen_by_night.txt",
                  "data_test_v2_common.yaml", "test_v2_common.txt"):
        if (base / extra).exists():
            shutil.copy2(base / extra, out / extra)
    (out / "data.yaml").write_text(
        f"# {base.name}, potholes < {a.min_area * 100:g}% of the image ignored (inpainted) in train/val, "
        f"phone recordings left out of train/val; test unchanged (scripts/ignore_small_boxes.py)\n"
        f"path: {out}\ntrain: train/images\nval: val/images\ntest: test/images\n\nnc: 1\nnames:\n  0: pothole\n")
    manifest = json.loads((base / "split_manifest.json").read_text())
    manifest["ignore_small_boxes"] = {
        "built": datetime.now().isoformat(timespec="seconds"), "base": str(base),
        "min_area": a.min_area, "grow": a.grow, "inpaint_radius": a.radius,
        "exclude_source": a.exclude_source, "exclude_prefix": a.exclude_prefix,
        "counts": dict(sorted(stats.items())), "undo": f"delete {out}",
    }
    (out / "split_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for k, v in sorted(stats.items()):
        print(f"  {k:48s} {v:6d}")
    print(f"-> {out}   (undo: delete this folder; the base split and all source files are untouched)")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--min-area", type=float, default=0.0005, help="box area as a fraction of the image")
    p.add_argument("--grow", type=float, default=0.3, help="inpaint this much beyond each small box")
    p.add_argument("--radius", type=int, default=5, help="Telea inpainting radius, px")
    p.add_argument("--exclude-source", default="BharatPotHole")
    p.add_argument("--exclude-prefix", default="signal-", help="'' keeps every image")
    raise SystemExit(main(p.parse_args()))
