#!/usr/bin/env python3
"""Build a leak-free multi-class road-damage split from clean_split_v3neg_1280.

Keeps distinct damage classes from RDD2022 and CuratedRGB instead of discarding
or merging them, while keeping train/val free of BharatPotHole ``signal-*``
phone recordings (noisy wet-asphalt boxes) and WITHOUT v4's Telea inpainting.

Classes:
    0: pothole              (all sources)
    1: longitudinal_crack   (RDD D00)
    2: transverse_crack     (RDD D10)
    3: alligator_crack      (RDD D20)
    4: road_marking_other   (RDD D43: markings, crosswalks, manholes)
    5: crack_generic        (CuratedRGB Crack)
    6: surface_erosion      (CuratedRGB Surface Erosion)

Each row in ``sources.csv`` records ``annotated_classes`` (e.g. ``0;1;2;3;4``
for RDD, ``0;5;6`` for CuratedRGB, ``0`` for pothole-only sources) so training
can mask out loss on unannotated auxiliary classes instead of penalizing them
as background.

``test/`` is linked unchanged from ``--base`` (single-class pothole labels)
so test evaluations remain 100% comparable with earlier models.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

NAMES = [
    "pothole",
    "longitudinal_crack",
    "transverse_crack",
    "alligator_crack",
    "road_marking_other",
    "crack_generic",
    "surface_erosion",
]

RDD_MAP = {0: 1, 1: 2, 2: 3, 3: 4, 4: 0}
CURATED_MAP = {0: 5, 1: 0, 2: 6}


def clean_multiclass_lines(text: str, cls_map: dict[int, int]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        raw_cls = int(float(parts[0]))
        if raw_cls not in cls_map:
            continue
        mapped = cls_map[raw_cls]
        cx, cy, w, h = map(float, parts[1:5])
        x0 = min(max(cx - w / 2.0, 0.0), 1.0)
        x1 = min(max(cx + w / 2.0, 0.0), 1.0)
        y0 = min(max(cy - h / 2.0, 0.0), 1.0)
        y1 = min(max(cy + h / 2.0, 0.0), 1.0)
        if x1 - x0 <= 1e-4 or y1 - y0 <= 1e-4:
            continue
        box = (
            f"{mapped} {(x0 + x1) / 2.0:.6f} {(y0 + y1) / 2.0:.6f} "
            f"{x1 - x0:.6f} {y1 - y0:.6f}"
        )
        if box not in seen:
            seen.add(box)
            out.append(box)
    return out


def link_real(src: Path, dst: Path) -> None:
    real = Path(os.path.realpath(src))
    os.symlink(os.path.relpath(real, dst.parent), dst)


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    base = (repo / a.base).resolve()
    out = (repo / a.out).resolve()
    if os.path.lexists(out):
        if not a.force:
            raise SystemExit(f"{out} exists (use --force to rebuild)")
        shutil.rmtree(out)

    rdd_dir = repo / "datasets" / "RDD_SPLIT"
    cur_dir = repo / "datasets" / "A Curated RGB Dataset for Real-Time Road Damage De" / "Data Y12 Final"
    rdd_lbls = {p.stem: p for s in ("train", "val", "test") for p in (rdd_dir / s / "labels").glob("*.txt")}
    cur_lbls = {p.stem: p for s in ("train", "valid") for p in (cur_dir / s / "labels").glob("*.txt")}

    for part in ("train", "val", "test"):
        (out / part / "images").mkdir(parents=True, exist_ok=True)
        (out / part / "labels").mkdir(parents=True, exist_ok=True)

    rows = list(csv.DictReader(open(base / "sources.csv")))
    out_rows: list[dict[str, str]] = []
    stats: Counter = Counter()
    cls_counts: dict[str, Counter] = {"train": Counter(), "val": Counter(), "test": Counter()}

    for r in rows:
        part = r["split"]
        img_name = r["image"]
        src_name = r["source"]
        kind = r.get("kind", "base")
        img_path = base / part / "images" / img_name
        lbl_path = base / part / "labels" / f"{Path(img_name).stem}.txt"

        if part != "test" and src_name == "BharatPotHole" and img_name.startswith("signal-"):
            stats[f"{part}_excluded_signal"] += 1
            continue

        link_real(img_path, out / part / "images" / img_name)

        if part == "test":
            if lbl_path.exists():
                link_real(lbl_path, out / part / "labels" / lbl_path.name)
            ann_cls = "0"
            for ln in (lbl_path.read_text().splitlines() if lbl_path.exists() else []):
                v = ln.split()
                if v:
                    cls_counts["test"][int(float(v[0]))] += 1
            out_rows.append({
                "split": part,
                "image": img_name,
                "source": src_name,
                "kind": kind,
                "annotated_classes": ann_cls,
            })
            stats["test_linked"] += 1
            continue

        stem = Path(img_name).stem
        lines: list[str]
        if src_name == "RDD":
            up_stem = stem
            for pre in ("neg_RDD_", "RDD_"):
                if up_stem.startswith(pre):
                    up_stem = up_stem[len(pre):]
            up_lbl = rdd_lbls[up_stem]
            lines = clean_multiclass_lines(up_lbl.read_text(), RDD_MAP)
            ann_cls = "0;1;2;3;4"
            stats[f"{part}_rdd_multiclass"] += 1
        elif src_name == "CuratedRGB":
            up_stem = stem[len("CuratedRGB_"):] if stem.startswith("CuratedRGB_") else stem
            up_lbl = cur_lbls[up_stem]
            lines = clean_multiclass_lines(up_lbl.read_text(), CURATED_MAP)
            ann_cls = "0;5;6"
            stats[f"{part}_curated_multiclass"] += 1
        else:
            lines = [ln.strip() for ln in lbl_path.read_text().splitlines() if ln.strip()] if lbl_path.exists() else []
            ann_cls = "0"
            stats[f"{part}_pothole_only"] += 1

        (out / part / "labels" / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        for ln in lines:
            cls_counts[part][int(ln.split()[0])] += 1

        out_rows.append({
            "split": part,
            "image": img_name,
            "source": src_name,
            "kind": kind,
            "annotated_classes": ann_cls,
        })

    with open(out / "sources.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source", "kind", "annotated_classes"])
        w.writeheader()
        w.writerows(out_rows)

    for extra in ("data_unseen_by_night.yaml", "test_unseen_by_night.txt",
                  "data_test_v2_common.yaml", "test_v2_common.txt"):
        if (base / extra).exists():
            txt = (base / extra).read_text().replace(str(base), str(out))
            (out / extra).write_text(txt)

    names_block = "\n".join(f"  {i}: {n}" for i, n in enumerate(NAMES))
    (out / "data.yaml").write_text(
        f"# Multi-class leak-free split from {base.name} (scripts/build_multiclass_split.py)\n"
        f"path: {out}\n"
        "train: train/images\n"
        "val: val/images\n"
        "test: test/images\n\n"
        f"nc: {len(NAMES)}\n"
        f"names:\n{names_block}\n"
    )

    manifest = json.loads((base / "split_manifest.json").read_text()) if (base / "split_manifest.json").exists() else {}
    manifest["multiclass_split"] = {
        "built": datetime.now(timezone.utc).isoformat(),
        "base": str(base),
        "names": {i: n for i, n in enumerate(NAMES)},
        "stats": dict(sorted(stats.items())),
        "class_counts": {sp: {NAMES[k]: v for k, v in sorted(c.items())} for sp, c in cls_counts.items()},
    }
    (out / "split_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    print("Stats:", dict(sorted(stats.items())))
    for sp in ("train", "val", "test"):
        print(f"  {sp}: " + ", ".join(f"{NAMES[k]}={v}" for k, v in sorted(cls_counts[sp].items())))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--base", default="datasets/clean_split_v3neg_1280")
    p.add_argument("--out", default="datasets/clean_split_v5_mc_1280")
    p.add_argument("--force", action="store_true")
    raise SystemExit(main(p.parse_args()))
