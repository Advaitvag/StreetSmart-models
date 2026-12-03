#!/usr/bin/env python3
"""Make a training copy of a split with large images downscaled.

The pool keeps full-resolution originals (HRP4K 3840x2160, GoPro 3680x2760,
RDD Norway 3650x2044). Training at 640-1024 px never uses those pixels, but
every dataloader worker still decodes the 25 MB frame for each mosaic tile.
With 12 workers that exhausted RAM on 2026-11-27 and systemd-oomd killed the
whole terminal session.

This writes ``--out`` with the same ``{train,val,test}/{images,labels}``
layout as ``--split``: images whose long side is above ``--max-side`` are
re-encoded (JPEG quality 95, Lanczos), the rest are symlinked to the same pool
file. YOLO labels are normalised, so they are copied unchanged.
``data.yaml``, ``sources.csv``, ``split_manifest.json`` and the
unseen-by-night lists are copied with their paths pointed at ``--out``.

``--drop-sources A,B`` leaves those sources out of every split (decided with
``scripts/ablate_sources.py``); the remaining images keep their split, so
results stay comparable with the full split.

Example::

    .venv/bin/python scripts/materialize_split.py --split datasets/clean_split_v2 \\
        --out datasets/clean_split_v2_1280 --max-side 1280
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from multiprocessing import Pool
from pathlib import Path

from PIL import Image

SPLITS = ("train", "val", "test")
_MAX = 1280


def one(job: tuple[str, str]) -> str:
    src, dst = Path(job[0]), Path(job[1])
    real = src.resolve()
    with Image.open(real) as im:
        w, h = im.size
        if max(w, h) <= _MAX:
            dst.symlink_to(os.path.relpath(real, dst.parent))
            return "linked"
        im.draft("RGB", (_MAX, _MAX))
        im = im.convert("RGB")
        s = _MAX / max(w, h)
        im = im.resize((round(w * s), round(h * s)), Image.LANCZOS)
        im.save(dst.with_suffix(".jpg"), quality=95)
        return "resized"


def init(max_side: int) -> None:
    global _MAX
    _MAX = max_side


def main(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve()
    rel = lambda p: Path(p) if Path(p).is_absolute() else repo / p  # noqa: E731
    split, out = rel(args.split), rel(args.out)
    if out.exists() and any(out.iterdir()) and not args.force:
        print(f"error: {out} exists and is not empty (use --force).")
        return 1
    if out.exists() and args.force:
        shutil.rmtree(out)

    drop = {x for x in (args.drop_sources or "").split(",") if x}
    dropped: set[str] = set()  # "split/image"
    if drop:
        import csv
        rows = list(csv.DictReader(open(split / "sources.csv")))
        unknown = drop - {r["source"] for r in rows}
        if unknown:
            print(f"error: unknown source(s) {sorted(unknown)}")
            return 1
        dropped = {f"{r['split']}/{r['image']}" for r in rows if r["source"] in drop}

    jobs = []
    renamed: dict[str, str] = {}
    for s in SPLITS:
        (out / s / "images").mkdir(parents=True, exist_ok=True)
        (out / s / "labels").mkdir(parents=True, exist_ok=True)
        for img in sorted((split / s / "images").iterdir()):
            if f"{s}/{img.name}" in dropped:
                continue
            shutil.copy2(split / s / "labels" / f"{img.stem}.txt",
                         out / s / "labels" / f"{img.stem}.txt")
            dst = out / s / "images" / img.name
            jobs.append((str(img), str(dst)))

    with Pool(args.workers, initializer=init, initargs=(args.max_side,)) as pool:
        results = pool.map(one, jobs, chunksize=16)
    for (src, dst), r in zip(jobs, results):
        if r == "resized" and Path(dst).suffix != ".jpg":  # .JPG/.png -> .jpg
            renamed[Path(src).name] = Path(dst).with_suffix(".jpg").name

    def repoint(text: str) -> str:
        text = text.replace(str(split), str(out))
        for old, new in renamed.items():
            text = text.replace(old, new)
        return text

    def keep_line(line: str) -> bool:  # drop list/CSV lines of dropped images
        if not dropped:
            return True
        if line.startswith("./"):        # test_unseen_by_night.txt
            sp, _, img = line[2:].strip().partition("/images/")
            return f"{sp}/{img}" not in dropped
        parts = line.split(",")          # sources.csv
        return len(parts) < 3 or f"{parts[0]}/{parts[1]}" not in dropped

    for name in ("data.yaml", "data_unseen_by_night.yaml", "test_unseen_by_night.txt",
                 "sources.csv", "split_manifest.json"):
        if (split / name).exists():
            text = (split / name).read_text()
            if name in ("test_unseen_by_night.txt", "sources.csv"):
                text = "".join(l for l in text.splitlines(keepends=True) if keep_line(l))
            (out / name).write_text(repoint(text))
    m = out / "split_manifest.json"
    if m.exists():
        d = json.loads(m.read_text())
        d["materialized_from"] = str(split.relative_to(repo)) if split.is_relative_to(repo) else str(split)
        d["max_side"] = args.max_side
        if drop:
            d["dropped_sources"] = sorted(drop)
            d["totals_after_drop"] = {s: sum(1 for j in jobs if f"/{s}/images/" in j[1])
                                      for s in SPLITS}
        m.write_text(json.dumps(d, indent=2) + "\n")

    n = {k: results.count(k) for k in ("resized", "linked")}
    print(f"{len(jobs)} images: {n['resized']} resized to <= {args.max_side} px, "
          f"{n['linked']} linked -> {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v2")
    p.add_argument("--out", default="datasets/clean_split_v2_1280")
    p.add_argument("--max-side", type=int, default=1280)
    p.add_argument("--drop-sources", default=None,
                   help="Comma-separated sources (as in sources.csv) to leave out.")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--force", action="store_true")
    return p


if __name__ == "__main__":
    raise SystemExit(main(build_parser().parse_args()))
