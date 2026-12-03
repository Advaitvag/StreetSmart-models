#!/usr/bin/env python3
"""Build a Road-Band ROI augmented training split for 1280px Stage-1 training.

From ``--base`` (e.g. ``datasets/clean_split_v2_1280`` or ``clean_split_v3neg_1280``):
  * Links all original ``train``, ``val``, and ``test`` images/labels unchanged
    so full-frame close-ups (CuratedRGB, dataset-generic, PData) stay intact.
  * For dashcam/road sources in ``train`` (HRP4K, Stellenbosch, RDD, BharatPotHole),
    adds cropped high-detail road-band views (``y in [0.25, 0.97]`` plus 2
    overlapping horizontal half-road tiles ``x in [0, 0.60]`` & ``[0.40, 1.0]``
    on wide >=1000px images like HRP4K & Stellenbosch), adjusting YOLO labels
    cleanly (dropping clipped edge boxes < 30% remaining area).
  * Keeps ``val`` and ``test`` 100% untouched so evaluation remains strictly
    leak-free and apples-to-apples with every earlier run.
"""

from __future__ import annotations

import argparse
import csv
import os
from collections import Counter
from pathlib import Path

import cv2

DASHCAM_FULL_BAND = {"HRP4K", "Stellenbosch", "RDD", "BharatPotHole"}
WIDE_TILE_SOURCES = {"HRP4K", "Stellenbosch"}


def link(src: Path, dst: Path) -> None:
    real = Path(os.path.realpath(src))
    os.symlink(os.path.relpath(real, dst.parent), dst)


def read_yolo(lbl: Path) -> list[tuple[int, float, float, float, float]]:
    out = []
    if lbl.exists():
        for ln in lbl.read_text().splitlines():
            v = ln.split()
            if len(v) >= 5:
                out.append((int(float(v[0])), float(v[1]), float(v[2]), float(v[3]), float(v[4])))
    return out


def crop_and_remap(
    im,
    boxes: list[tuple[int, float, float, float, float]],
    tx1: float,
    ty1: float,
    tx2: float,
    ty2: float,
    min_keep_frac: float = 0.45,
) -> tuple | None:
    h, w = im.shape[:2]
    px1, py1 = int(round(tx1 * w)), int(round(ty1 * h))
    px2, py2 = int(round(tx2 * w)), int(round(ty2 * h))
    if px2 - px1 < 64 or py2 - py1 < 64:
        return None
    crop = im[py1:py2, px1:px2]
    tw, th = tx2 - tx1, ty2 - ty1

    new_lines: list[str] = []
    for cls_id, cx, cy, bw, bh in boxes:
        x1, y1, x2, y2 = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
        ix1, iy1 = max(x1, tx1), max(y1, ty1)
        ix2, iy2 = min(x2, tx2), min(y2, ty2)
        if ix2 <= ix1 or iy2 <= iy1:
            continue
        orig_area = max(1e-9, bw * bh)
        kept_area = (ix2 - ix1) * (iy2 - iy1)
        if kept_area / orig_area < min_keep_frac:
            continue
        nx1, ny1 = (ix1 - tx1) / tw, (iy1 - ty1) / th
        nx2, ny2 = (ix2 - tx1) / tw, (iy2 - ty1) / th
        ncx, ncy = (nx1 + nx2) / 2, (ny1 + ny2) / 2
        nw, nh = nx2 - nx1, ny2 - ny1
        if nw > 0.002 and nh > 0.002:
            new_lines.append(f"{cls_id} {ncx:.6f} {ncy:.6f} {nw:.6f} {nh:.6f}")

    # Only add crops that contain at least one pothole (or original empty frames)
    if boxes and not new_lines:
        return None
    return crop, "\n".join(new_lines) + ("\n" if new_lines else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="datasets/clean_split_v2_1280")
    ap.add_argument("--out", default="datasets/clean_split_v2_road1280")
    ap.add_argument("--y-min", type=float, default=0.25)
    ap.add_argument("--y-max", type=float, default=0.97)
    args = ap.parse_args()

    base = Path(args.base).resolve()
    out = Path(args.out).resolve()
    if os.path.lexists(out):
        raise SystemExit(f"{out} already exists; remove it first if rebuilding.")

    for part in ("train", "val", "test"):
        (out / part / "images").mkdir(parents=True, exist_ok=True)
        (out / part / "labels").mkdir(parents=True, exist_ok=True)

    rows = list(csv.DictReader(open(base / "sources.csv")))
    out_rows: list[dict] = []
    counts: Counter = Counter()

    for r in rows:
        part = r["split"]
        img = base / part / "images" / r["image"]
        lbl = base / part / "labels" / f"{Path(r['image']).stem}.txt"
        link(img, out / part / "images" / img.name)
        if lbl.exists():
            link(lbl, out / part / "labels" / lbl.name)
        out_rows.append(r)
        counts[f"{part}_orig"] += 1

        if part != "train" or r["source"] not in DASHCAM_FULL_BAND:
            continue

        im = cv2.imread(str(img), cv2.IMREAD_COLOR)
        if im is None:
            continue
        boxes = read_yolo(lbl)
        stem = img.stem
        ext = img.suffix

        # 1. Full-width road-band crop
        res = crop_and_remap(im, boxes, 0.0, args.y_min, 1.0, args.y_max)
        if res is not None:
            crop, txt = res
            cname = f"{stem}__roiband{ext}"
            cv2.imwrite(str(out / "train" / "images" / cname), crop)
            (out / "train" / "labels" / f"{stem}__roiband.txt").write_text(txt)
            out_rows.append({**r, "image": cname})
            counts["train_roiband"] += 1

        # 2. Overlapping left/right road-band tiles on wide >=1000px dashcam sources
        if r["source"] in WIDE_TILE_SOURCES and im.shape[1] >= 1000:
            for tag, x0, x1 in (("roileft", 0.0, 0.60), ("roiright", 0.40, 1.0)):
                res_t = crop_and_remap(im, boxes, x0, args.y_min, x1, args.y_max)
                if res_t is not None:
                    crop_t, txt_t = res_t
                    cname_t = f"{stem}__{tag}{ext}"
                    cv2.imwrite(str(out / "train" / "images" / cname_t), crop_t)
                    (out / "train" / "labels" / f"{stem}__{tag}.txt").write_text(txt_t)
                    out_rows.append({**r, "image": cname_t})
                    counts[f"train_{tag}"] += 1

    with open(out / "sources.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    (out / "data.yaml").write_text(
        f"# Road-band ROI augmented split from {base.name} (val/test unchanged)\n"
        f"path: {out}\n"
        f"train: train/images\n"
        f"val: val/images\n"
        f"test: test/images\n\n"
        f"nc: 1\n"
        f"names:\n"
        f"  0: pothole\n"
    )
    print(f"Built {out}: {dict(counts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
