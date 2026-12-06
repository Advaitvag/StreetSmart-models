#!/usr/bin/env python3
"""Find duplicate proposals: the same object boxed more than once.

Used by ``build_manifest.py`` so each object is labelled once. Rule (chosen
2026-12-05 by looking at sample pairs per overlap band; see fp_labeler/README.md):

* Proposals are taken in descending Stage-1 confidence; each one is either kept
  or marked a duplicate of an already kept proposal.
* Same image: duplicate if IoU >= ``SAME_IMG_IOU`` (0.1) with a kept box, or if
  >= ``SAME_IMG_INSIDE`` (50%) of the smaller box lies inside the other.
  Pairs that only touch (IoU < 0.1, < 50% inside) are different objects.
* Near-identical frames (dHash distance <= ``FRAME_DHASH`` bits of 256, the
  dataset builder's near-duplicate threshold, plain or mirrored; e.g. a parked
  dashcam or Roboflow copies of one photo): duplicate if IoU >= ``FRAME_IOU``
  (0.5) with a kept box of the other frame (x mirrored when the match is).

Returns the kept rows and ``dup_of`` = {removed id: kept id it duplicates}, so
labels can be copied to the removed proposals later.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from build_clean_split import as_words, fingerprint  # noqa: E402

SAME_IMG_IOU = 0.1
SAME_IMG_INSIDE = 0.5
FRAME_DHASH = 22
FRAME_IOU = 0.5


def _overlap(a: list[float], b: list[float]) -> tuple[float, float]:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    aa, ab = (a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])
    return inter / (aa + ab - inter + 1e-12), inter / (min(aa, ab) + 1e-12)


def _mirror(b: list[float]) -> list[float]:
    return [1.0 - b[2], b[1], 1.0 - b[0], b[3]]


def near_identical_frames(images: list[str], repo_root: Path, workers: int = 4) -> dict[str, list[tuple[str, bool]]]:
    """{image: [(other image, mirrored), ...]} for dHash distance <= FRAME_DHASH."""
    with Pool(workers) as pool:
        fps = pool.map(fingerprint, [repo_root / p for p in images], chunksize=64)
    d = as_words([f[2] for f in fps])
    df = as_words([f[3] for f in fps])
    bits = lambda x: np.unpackbits(x.view(np.uint8), axis=-1).sum(-1)  # noqa: E731
    out: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for i in range(len(images)):
        plain = bits(d[i] ^ d[i + 1:])
        flip = bits(d[i] ^ df[i + 1:])
        for k in np.where(np.minimum(plain, flip) <= FRAME_DHASH)[0]:
            j = i + 1 + int(k)
            mirrored = bool(flip[k] < plain[k])
            out[images[i]].append((images[j], mirrored))
            out[images[j]].append((images[i], mirrored))
    return out


def find_duplicates(rows: list[dict], repo_root: Path) -> tuple[list[dict], dict[str, str], dict]:
    frames = near_identical_frames(sorted({r["image"] for r in rows}), repo_root)
    kept_by_img: dict[str, list[dict]] = defaultdict(list)
    kept, dup_of = [], {}
    why = defaultdict(int)
    for r in sorted(rows, key=lambda r: (-r["stage1_conf"], r["id"])):
        hit = None
        for k in kept_by_img[r["image"]]:
            iou, inside = _overlap(r["box"], k["box"])
            if iou >= SAME_IMG_IOU or inside >= SAME_IMG_INSIDE:
                hit, reason = k, "same image"
                break
        if hit is None:
            for other, mirrored in frames.get(r["image"], []):
                b = _mirror(r["box"]) if mirrored else r["box"]
                for k in kept_by_img[other]:
                    if _overlap(b, k["box"])[0] >= FRAME_IOU:
                        hit, reason = k, "near-identical frame"
                        break
                if hit is not None:
                    break
        if hit is None:
            kept.append(r)
            kept_by_img[r["image"]].append(r)
        else:
            dup_of[r["id"]] = hit["id"]
            why[reason] += 1
    stats = {"proposals": len(rows), "kept": len(kept), "removed": len(dup_of), "removed_by_rule": dict(why),
             "near_identical_frame_links": sum(len(v) for v in frames.values()) // 2,
             "rule": {"same_image_iou": SAME_IMG_IOU, "same_image_inside": SAME_IMG_INSIDE,
                      "frame_dhash_bits": FRAME_DHASH, "frame_iou": FRAME_IOU}}
    return kept, dup_of, stats
