#!/usr/bin/env python3
"""Collect pothole-free road images (negatives) and assign them to the split
of the drive they belong to.

``build_dataset.py`` skips every image without a pothole box, so the model
never trains on plain road, cracks, patches, lane paint or manhole covers, and
the val/test splits cannot measure false alarms on such road. The upstream
sources hold thousands of these images:

* BharatPotHole: frames with an empty label file (same dashcam clips as the
  positives);
* HRP4K: the dataset's "pothole-absent" images (empty label files);
* RDD (except China_Drone): images with no class-4 (pothole) box, i.e. bare
  road or only cracks / lane markings / manholes (class 0-3). Sampled down to
  ``--rdd-max`` images.

Split assignment follows ``build_clean_split.py``: a Bharat negative joins the
split of any positive from a clip less than 2 min away; an RDD negative joins
the split of a positive of the same country whose number is <= 5 away. A
negative linked to two splits is dropped. Unlinked negatives go to train.
HRP4K negatives have no drive key and go to train only (a train negative that
shares a road with a val/test positive can only lower the score on it, not
raise it).

Output: ``--out/{train,val,test}/{images,labels}`` (images over ``--max-side``
downscaled, empty label files) plus ``negatives.csv`` (split, image, source,
kind, upstream path) and ``manifest.json``.

Example::

    .venv/bin/python scripts/add_negatives.py --split datasets/clean_split_v2 \\
        --out datasets/negatives_v2_1280
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
from collections import Counter, defaultdict
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

from PIL import Image

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
RF_RE = re.compile(r"^(.+?)\.rf\.[0-9a-f]+$")
BHARAT_RE = re.compile(r"^(?:(\d{14})_\d+|signal-(\d{4}-\d\d-\d\d-\d{6})(?:_\d+)?)_frame_\d+")
RDD_RE = re.compile(r"^(Japan|India|Czech|Norway|United_States|China_MotorBike|China_Drone)_(\d+)$")


def stem_of(name: str) -> str:
    s = Path(name).stem
    m = RF_RE.match(s)
    return m.group(1) if m else s


def bharat_time(stem: str) -> float | None:
    m = BHARAT_RE.match(stem)
    if not m:
        return None
    if m.group(1):
        return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").timestamp()
    return datetime.strptime(m.group(2), "%Y-%m-%d-%H%M%S").timestamp()


def find_image(img_dir: Path, stem: str) -> Path | None:
    for ext in (".jpg", ".jpeg", ".png", ".JPG", ".PNG", ".bmp", ".webp"):
        p = img_dir / f"{stem}{ext}"
        if p.exists():
            return p
    return None


def link_splits(pos: list[tuple[float, str]], neg: list[tuple[float, int]], gap: float,
                ) -> dict[int, set[str]]:
    """Runs of consecutive keys (gap <= ``gap``) over positives + negatives;
    returns, for each negative index, the splits of positives in its run."""
    items = [(k, 0, s) for k, s in pos] + [(k, 1, i) for k, i in neg]
    items.sort(key=lambda t: t[0])
    runs: list[list[tuple[int, object]]] = []
    prev = None
    for k, kind, v in items:
        if prev is None or k - prev > gap:
            runs.append([])
        runs[-1].append((kind, v))
        prev = k
    out: dict[int, set[str]] = {}
    for run in runs:
        splits = {v for kind, v in run if kind == 0}
        for kind, v in run:
            if kind == 1:
                out[v] = splits
    return out


_MAX = 1280


def materialize(job: tuple[str, str]) -> None:
    src, dst = Path(job[0]), Path(job[1])
    with Image.open(src) as im:
        w, h = im.size
        if max(w, h) <= _MAX and src.suffix.lower() in {".jpg", ".jpeg"}:
            dst.write_bytes(src.read_bytes())
            return
        im.draft("RGB", (_MAX, _MAX))
        im = im.convert("RGB")
        s = min(1.0, _MAX / max(w, h))
        if s < 1.0:
            im = im.resize((round(w * s), round(h * s)), Image.LANCZOS)
        im.save(dst, quality=95)


def init(max_side: int) -> None:
    global _MAX
    _MAX = max_side


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    split = (repo / a.split).resolve()
    out = (repo / a.out).resolve()
    src_dir = repo / "datasets"
    if out.exists() and any(out.iterdir()) and not a.force:
        raise SystemExit(f"{out} exists and is not empty (use --force)")

    pos_rows = list(csv.DictReader(open(split / "sources.csv")))
    pos_bharat: list[tuple[float, str]] = []
    pos_rdd: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for r in pos_rows:
        st = stem_of(r["image"])
        # build_dataset prefixes colliding stems with "<source>_"; strip it
        for pre in ("BharatPotHole_", "RDD_"):
            if st.startswith(pre):
                st = st[len(pre):]
        if r["source"] == "BharatPotHole" and (t := bharat_time(st)) is not None:
            pos_bharat.append((t, r["split"]))
        elif r["source"] == "RDD" and (m := RDD_RE.match(st)):
            pos_rdd[m.group(1)].append((float(m.group(2)), r["split"]))

    cands: list[dict] = []  # {path, source, kind, key}
    # BharatPotHole
    for s in ("train", "valid", "test"):
        root = src_dir / "BharatPotHole" / "BharatPotHole" / s
        for lbl in sorted((root / "labels").glob("*.txt")):
            if lbl.read_text().strip():
                continue
            img = find_image(root / "images", lbl.stem)
            if img is not None:
                cands.append({"path": img, "source": "BharatPotHole", "kind": "empty",
                              "key": bharat_time(stem_of(img.name))})
    # HRP4K
    for s in ("train", "valid", "test"):
        root = src_dir / "HRP4K" / s
        for lbl in sorted((root / "labels").glob("*.txt")):
            if lbl.read_text().strip():
                continue
            img = find_image(root / "images", lbl.stem)
            if img is not None:
                cands.append({"path": img, "source": "HRP4K", "kind": "empty", "key": None})
    # RDD: no class-4 box
    rdd = []
    for s in ("train", "val", "test"):
        root = src_dir / "RDD_SPLIT" / s
        for lbl in sorted((root / "labels").glob("*.txt")):
            m = RDD_RE.match(lbl.stem)
            if not m or m.group(1) == "China_Drone":
                continue
            classes = {int(float(l.split()[0])) for l in lbl.read_text().splitlines() if l.split()}
            if 4 in classes:
                continue
            img = find_image(root / "images", lbl.stem)
            if img is None:
                continue
            kind = ("markings" if 3 in classes else "cracks" if classes & {0, 1, 2} else
                    "other" if classes else "empty")
            rdd.append({"path": img, "source": "RDD", "kind": kind,
                        "key": (m.group(1), float(m.group(2)))})
    random.Random(a.seed).shuffle(rdd)
    cands += rdd[: a.rdd_max]

    # split assignment
    split_of: list[str | None] = [None] * len(cands)
    bh = [(c["key"], i) for i, c in enumerate(cands) if c["source"] == "BharatPotHole" and c["key"] is not None]
    for i, splits in link_splits(pos_bharat, bh, 120).items():
        split_of[i] = "drop" if len(splits) > 1 else (next(iter(splits)) if splits else "train")
    for country in {c["key"][0] for c in cands if c["source"] == "RDD"}:
        neg = [(c["key"][1], i) for i, c in enumerate(cands)
               if c["source"] == "RDD" and c["key"][0] == country]
        for i, splits in link_splits(pos_rdd[country], neg, 5).items():
            split_of[i] = "drop" if len(splits) > 1 else (next(iter(splits)) if splits else "train")
    for i, c in enumerate(cands):
        if split_of[i] is None:
            split_of[i] = "train"

    # dedupe Roboflow copies are fine (same split by key); write files
    jobs, rows = [], []
    used = set()
    for c, sp in zip(cands, split_of):
        if sp == "drop":
            continue
        name = f"neg_{c['source']}_{c['path'].stem}.jpg"
        if name in used:
            continue
        used.add(name)
        d = out / sp
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        (d / "labels" / f"{Path(name).stem}.txt").write_text("")
        jobs.append((str(c["path"].resolve()), str(d / "images" / name)))
        rows.append({"split": sp, "image": name, "source": c["source"], "kind": c["kind"],
                     "upstream": str(c["path"].relative_to(repo))})
    with Pool(a.workers, initializer=init, initargs=(a.max_side,)) as pool:
        for k, _ in enumerate(pool.imap_unordered(materialize, jobs, chunksize=8)):
            if k % 1000 == 0:
                print(f"  {k}/{len(jobs)}", flush=True)
    with open(out / "negatives.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source", "kind", "upstream"])
        w.writeheader()
        w.writerows(rows)
    counts = Counter((r["split"], r["source"], r["kind"]) for r in rows)
    dropped = sum(1 for s in split_of if s == "drop")
    man = {"split": str(split), "seed": a.seed, "rdd_max": a.rdd_max, "max_side": a.max_side,
           "dropped_linked_to_two_splits": dropped,
           "counts": {"/".join(k): v for k, v in sorted(counts.items())}}
    (out / "manifest.json").write_text(json.dumps(man, indent=2) + "\n")
    for sp in ("train", "val", "test"):
        print(sp, sum(v for k, v in counts.items() if k[0] == sp),
              dict(Counter({f"{k[1]}/{k[2]}": v for k, v in counts.items() if k[0] == sp})))
    print("dropped (linked to two splits):", dropped)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v2")
    p.add_argument("--out", default="datasets/negatives_v2_1280")
    p.add_argument("--rdd-max", type=int, default=3000)
    p.add_argument("--max-side", type=int, default=1280)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--force", action="store_true")
    return p


if __name__ == "__main__":
    raise SystemExit(main(build_parser().parse_args()))
