#!/usr/bin/env python3
"""Copy a split with every image colour/contrast-normalised.

Normalisation per image: CLAHE on the LAB lightness channel (clip 2.0, 8x8
tiles), which evens out exposure and local contrast; colours are untouched.
Gray-world white balance was tried and dropped: on frames dominated by sky and
trees it tints the road pink, adding colour variation instead of removing it.
The same function must run on the device before inference if a model trained
on this copy is deployed.

Labels, sources.csv and file names are unchanged (labels dirs are symlinks to
the source split's), so the copy plugs into ablate_sources.py --split and the
training scripts as is.

    .venv/bin/python scripts/normalize_split.py \\
        --src datasets/clean_split_v2_1280 --dst datasets/clean_split_v2_1280_norm
"""

from __future__ import annotations

import argparse
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

_CLAHE = None


def normalize(img: np.ndarray) -> np.ndarray:
    """BGR uint8 -> CLAHE-equalised (lightness only) BGR uint8."""
    global _CLAHE
    if _CLAHE is None:
        _CLAHE = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[..., 0] = _CLAHE.apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def one(job: tuple[str, str]) -> None:
    src, dst = job
    img = cv2.imread(src, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f"cannot read {src}")
    cv2.imwrite(dst, normalize(img), [cv2.IMWRITE_JPEG_QUALITY, 95])


def main(a: argparse.Namespace) -> int:
    src, dst = Path(a.src).resolve(), Path(a.dst).resolve()
    jobs = []
    for part in a.parts.split(","):
        (dst / part / "images").mkdir(parents=True, exist_ok=True)
        lab = dst / part / "labels"
        if not lab.exists():
            os.symlink(os.path.relpath((src / part / "labels").resolve(), dst / part), lab)
        for p in sorted((src / part / "images").iterdir()):
            out = dst / part / "images" / p.name  # same name: sources.csv and labels match
            if not out.exists():
                jobs.append((str(p), str(out)))
    with ProcessPoolExecutor(a.workers) as ex:
        for i, _ in enumerate(ex.map(one, jobs, chunksize=32)):
            if i % 2000 == 0:
                print(f"{i}/{len(jobs)}", flush=True)
    shutil.copy2(src / "sources.csv", dst / "sources.csv")
    (dst / "data.yaml").write_text(f"path: {dst}\ntrain: train/images\nval: val/images\ntest: test/images\n"
                                   "nc: 1\nnames:\n  0: pothole\n")
    print(f"done: {len(jobs)} images -> {dst}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--src", required=True)
    p.add_argument("--dst", required=True)
    p.add_argument("--parts", default="train,val,test")
    p.add_argument("--workers", type=int, default=4)
    raise SystemExit(main(p.parse_args()))
