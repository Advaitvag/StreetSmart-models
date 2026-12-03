#!/usr/bin/env python3
"""Make a copy of a split with extra pothole-free images in train and val.

The copy is per-file relative symlinks, like clean_split_v3_1280 itself: every
train/val/test image and label of ``--base``, plus the train and val images of
``--negatives`` (scripts/add_negatives.py: HRP4K pothole-absent images, RDD
road with only cracks / markings / nothing). Their label files are empty, which
Ultralytics trains on as background.

BharatPotHole's empty-label frames are left out by default (--exclude-sources):
the 2026-11-28 audit (runs/data_audit) found real, unlabelled potholes in many
of them, mostly in frames next to labelled ones of the same clip. Training on
those would teach the model that potholes are background.

The test split is left exactly as in ``--base`` so test scores stay comparable
with models trained on the base split. The negatives' own test images are not
linked anywhere: scripts/eval_false_alarms.py uses them to count false alarms.

sources.csv gains a ``kind`` column (``base`` or the negative's kind: empty,
cracks, markings); the negatives keep their source name, so per-source val
scores include that source's pothole-free images. The base split's extra test
subsets (data_unseen_by_night.yaml, data_test_v2_common.yaml and their lists)
are copied unchanged: they point at the base split's test images, which are
the same files.

    .venv/bin/python scripts/add_negatives_to_split.py \\
        --base datasets/clean_split_v3_1280 --negatives datasets/negatives_v2_1280 \\
        --out datasets/clean_split_v3neg_1280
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


def link(src: Path, dst: Path) -> None:
    os.symlink(os.path.relpath(src, dst.parent), dst)


def main(a: argparse.Namespace) -> int:
    base, neg, out = Path(a.base).resolve(), Path(a.negatives).resolve(), Path(a.out).resolve()
    if out.exists():
        raise SystemExit(f"{out} exists; remove it first")
    rows = [{**r, "kind": "base"} for r in csv.DictReader(open(base / "sources.csv"))]
    skip = set(filter(None, a.exclude_sources.split(",")))
    neg_rows = [r for r in csv.DictReader(open(neg / "negatives.csv"))
                if r["split"] in a.parts.split(",") and r["source"] not in skip]
    counts: Counter = Counter()
    for part in ("train", "val", "test"):
        for sub in ("images", "labels"):
            (out / part / sub).mkdir(parents=True)
        for img in sorted((base / part / "images").iterdir()):
            link(img, out / part / "images" / img.name)
            lab = base / part / "labels" / (img.stem + ".txt")
            if lab.exists():
                link(lab, out / part / "labels" / lab.name)
            counts[(part, "base")] += 1
    for r in neg_rows:
        img = neg / r["split"] / "images" / r["image"]
        lab = neg / r["split"] / "labels" / (img.stem + ".txt")
        dst = out / r["split"] / "images" / img.name
        if dst.exists() or os.path.lexists(dst):
            raise SystemExit(f"name collision: {dst.name}")
        if lab.read_text().strip():
            raise SystemExit(f"negative with boxes: {lab}")
        link(img, dst)
        link(lab, out / r["split"] / "labels" / lab.name)
        rows.append({"split": r["split"], "image": r["image"], "source": r["source"], "kind": r["kind"]})
        counts[(r["split"], f"negative {r['source']} {r['kind']}")] += 1
    with open(out / "sources.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source", "kind"])
        w.writeheader()
        w.writerows(rows)
    for extra in ("data_unseen_by_night.yaml", "test_unseen_by_night.txt",
                  "data_test_v2_common.yaml", "test_v2_common.txt"):
        if (base / extra).exists():
            shutil.copy2(base / extra, out / extra)
    (out / "data.yaml").write_text(
        f"# {base.name} + pothole-free train/val images from {neg.name} (scripts/add_negatives_to_split.py)\n"
        f"path: {out}\ntrain: train/images\nval: val/images\ntest: test/images\n\nnc: 1\nnames:\n  0: pothole\n")
    manifest = json.loads((base / "split_manifest.json").read_text())
    manifest["negatives_added"] = {
        "built": datetime.now().isoformat(timespec="seconds"), "from": str(neg), "parts": a.parts,
        "excluded_sources": sorted(skip),
        "counts": {f"{p} {k}": v for (p, k), v in sorted(counts.items())},
    }
    (out / "split_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for (p, k), v in sorted(counts.items()):
        print(f"{p:5s} {k:32s} {v:6d}")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", required=True)
    p.add_argument("--negatives", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--parts", default="train,val", help="negative splits to add (never test)")
    p.add_argument("--exclude-sources", default="BharatPotHole",
                   help="comma list of negative sources to leave out. BharatPotHole by default: its "
                        "empty-label frames include unlabelled potholes (runs/data_audit, 2026-11-28)")
    a = p.parse_args()
    if "test" in a.parts.split(","):
        p.error("adding test negatives would change the test set")
    raise SystemExit(main(a))
