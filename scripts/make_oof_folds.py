#!/usr/bin/env python3
"""Split clean_split_v3_1280/train into K grouped folds for out-of-fold Stage-2 data.

Why: the Stage-2 verifiers so far were trained on proposals that clean_v2 made
on its OWN training images, so they learned from in-sample boxes (easy true
positives, few confusing false boxes). Out-of-fold (cross-fitting): model k is
trained on every fold except k and proposes boxes only on fold k, which it has
never seen. Folds must not share near-copies, or the held-out images are not
really unseen, so images are grouped before assignment:

* ``build_clean_split.family_keys``: BharatPotHole drives (gap 120 s), PData
  sessions, RDD sequences, Roboflow copies of one upstream photo;
* Stellenbosch: GoPro frame runs per sequence with gap <= ``--sa-gap`` frames
  (EXIF drive times are not kept in v3, so this approximates drives);
* HRP4K: numbered video frames, grouped in blocks of ``--hrp-block`` numbers
  (approximation: the frame-to-video map is not kept);
* near-duplicates: dHash distance <= 22 (as build_clean_split) and the ResNet
  pairs in ``datasets/combined_v2/near_dups.json``, except ResNet pairs that
  touch ``--emb-skip-sources`` (HRP4K: its 5,387 cosine>=0.92 pairs join frames
  far apart in number and chain all 2,157 train images into one group, which
  would leave one fold model without any HRP4K; the 47 dHash pairs are kept).

Groups go to folds greedily per source (largest first, to the fold holding
fewer images of that source). Writes ``<out>/fold{k}_train/{images,labels}``
(symlinks to the resolved originals, so Ultralytics' labels.cache lands in this
new folder), ``data_fold{k}.yaml`` (val = selection set), and ``folds.csv``.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_clean_split import UnionFind, as_words, family_keys, fingerprint, near_dup_pairs  # noqa: E402

SA_RE = re.compile(r"^sa_(?:simplex|complex)_G(\d{3})(\d{4})$")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--near-dups", default="datasets/combined_v2/near_dups.json")
    ap.add_argument("--val", default="datasets/selection_val_v3/images")
    ap.add_argument("--out", default="datasets/oof2_v3")
    ap.add_argument("--k", type=int, default=2)
    ap.add_argument("--sa-gap", type=int, default=300)
    ap.add_argument("--hrp-block", type=int, default=100)
    ap.add_argument("--near-dup", type=int, default=22)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--emb-skip-sources", default="HRP4K")
    args = ap.parse_args()

    v3 = Path(args.v3_split).resolve()
    out = Path(args.out).absolute()
    if out.exists():
        raise SystemExit(f"{out} exists; delete it first to rebuild")
    rows = [r for r in csv.DictReader(open(v3 / "sources.csv")) if r["split"] == "train"]
    paths = [v3 / "train" / "images" / r["image"] for r in rows]
    sources = [r["source"] for r in rows]
    n = len(paths)
    uf = UnionFind(n)

    keys = family_keys(paths, sources)
    sa = defaultdict(list)
    for i, p in enumerate(paths):
        if m := SA_RE.match(p.stem):
            sa[m.group(1)].append((int(m.group(2)), i))
        elif sources[i] == "HRP4K" and p.stem.isdigit():
            keys[i].append(f"hrp:{int(p.stem) // args.hrp_block}")
    for seq, members in sa.items():
        members.sort()
        run, prev = 0, None
        for fr, i in members:
            if prev is not None and fr - prev > args.sa_gap:
                run += 1
            keys[i].append(f"sa:{seq}:{run}")
            prev = fr
    first: dict[str, int] = {}
    for i, ks in enumerate(keys):
        for k in ks:
            if k in first:
                uf.union(first[k], i)
            else:
                first[k] = i
    n_key = len({uf.find(i) for i in range(n)})

    print(f"fingerprinting {n} images...", flush=True)
    with Pool(args.workers) as pool:
        fps = pool.map(fingerprint, paths, chunksize=64)
    d = as_words([f[2] for f in fps])
    df = as_words([f[3] for f in fps])
    pairs = near_dup_pairs(d, d, df, args.near_dup, same=True)
    for i, j in pairs:
        uf.union(i, j)
    md5: dict[str, int] = {}
    for i, f in enumerate(fps):
        if f[1] in md5:
            uf.union(md5[f[1]], i)
        else:
            md5[f[1]] = i

    by_name = defaultdict(list)
    for i, p in enumerate(paths):
        by_name[p.name].append(i)
    n_emb = 0
    skip = {x for x in args.emb_skip_sources.split(",") if x}
    nd_path = Path(args.near_dups)
    if nd_path.exists():
        for a, b, _ in json.loads(nd_path.read_text())["pairs"]:
            ia, ib = by_name.get(Path(a).name, []), by_name.get(Path(b).name, [])
            for x in ia:
                for y in ib:
                    if sources[x] in skip or sources[y] in skip:
                        continue
                    uf.union(x, y)
                    n_emb += 1

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)
    print(f"groups: {n_key} after sequence keys, {len(groups)} after {len(pairs)} dHash + {n_emb} embedding pairs; "
          f"largest {sorted((len(g) for g in groups.values()), reverse=True)[:8]}", flush=True)

    fold = np.full(n, -1)
    per_src: dict[str, list[list[int]]] = defaultdict(list)
    for members in groups.values():
        src = max(set(sources[i] for i in members), key=lambda s: sum(sources[i] == s for i in members))
        per_src[src].append(members)
    counts = defaultdict(lambda: [0] * args.k)
    for src, gl in sorted(per_src.items()):
        for members in sorted(gl, key=len, reverse=True):
            f = int(np.argmin(counts[src]))
            fold[members] = f
            counts[src][f] += len(members)
    for src in sorted(counts):
        print(f"  {src:16s} " + " ".join(f"fold{f}={c}" for f, c in enumerate(counts[src])))

    out.mkdir(parents=True)
    with open(out / "folds.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["image", "source", "fold", "group"])
        for i, p in enumerate(paths):
            w.writerow([p.name, sources[i], int(fold[i]), uf.find(i)])
    val = Path(args.val).resolve()
    for k in range(args.k):
        td = out / f"fold{k}_train"
        (td / "images").mkdir(parents=True)
        (td / "labels").mkdir()
        m = 0
        for i, p in enumerate(paths):
            if fold[i] == k:
                continue
            (td / "images" / p.name).symlink_to(p.resolve())
            lab = v3 / "train" / "labels" / f"{p.stem}.txt"
            (td / "labels" / lab.name).symlink_to(lab.resolve())
            m += 1
        (out / f"data_fold{k}.yaml").write_text(
            f"# OOF fold {k}: trains on every fold except {k} (scripts/make_oof_folds.py)\n"
            f"train: {td / 'images'}\nval: {val}\n\nnc: 1\nnames:\n  0: pothole\n")
        print(f"fold{k}_train: {m} images (held-out fold {k}: {int((fold == k).sum())})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
