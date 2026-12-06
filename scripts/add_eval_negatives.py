#!/usr/bin/env python3
"""Add more pothole-free road frames to val and test (evaluation only).

Why: the report-level metric (``report_metrics``, TP:FP >= 3) has to be judged
with pothole-free frames weighted at the share a real drive has, but val holds
only 183 such frames and test 452, so the confidence intervals are wide. Every
other source is used up: the unused Stellenbosch negatives are all from train
drives, BharatPotHole empty frames hide unlabelled potholes, and HRP4K empty
frames have no drive key. RDD has ~27k images, of which ``add_negatives.py``
sampled 3,000 and placed in val/test only those next to a val/test pothole.

Rule: chaining runs at gap 5 over every RDD image (as ``build_clean_split``
does over positives) links ~29.6k of the ~29.6k unused frames to a train image,
because RDD numbers are dense. So each frame is judged by a direct window
instead: kept only if it has no pothole box (RDD class 4), is not China_Drone,
no train image (v3 positives or negatives_v2, which also cover v5_mc and the
OOF folds) is within +-``--window`` numbers of it (default 10, stricter than
the project's 5), and at least one val or test image is within that window
(not both): it joins that split. Frames with no used image nearby are left out
(their drive might hold a train image further away). Optional cap per split.

Output (new folder; nothing existing changes): ``--out/{val,test}/images``
(downscaled to ``--max-side`` like negatives_v2), ``negatives.csv`` (same
columns as negatives_v2) and ``manifest.json``. No model has trained on these
frames or on any frame in their runs.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from add_negatives import RDD_RE, find_image, init, materialize, stem_of  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--rdd", default="datasets/RDD_SPLIT")
    ap.add_argument("--out", default="datasets/eval_negatives_v3")
    ap.add_argument("--window", type=int, default=10)
    ap.add_argument("--max-per-split", type=int, default=100000)
    ap.add_argument("--max-side", type=int, default=1280)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists() and not a.dry_run:
        raise SystemExit(f"{out} exists; delete it first to rebuild")

    used: dict[tuple[str, float], str] = {}  # (country, number) -> split of an image already in use
    for r in csv.DictReader(open(Path(a.v3_split) / "sources.csv")):
        if r["source"] != "RDD":
            continue
        st = stem_of(r["image"])
        st = st[4:] if st.startswith("RDD_") else st
        if m := RDD_RE.match(st):
            used[(m.group(1), float(m.group(2)))] = r["split"]
    for r in csv.DictReader(open(Path(a.negatives) / "negatives.csv")):
        if r["source"] == "RDD" and (m := RDD_RE.match(Path(r["upstream"]).stem)):
            used[(m.group(1), float(m.group(2)))] = r["split"]
    print(f"RDD images already used: {len(used)} {Counter(used.values())}", flush=True)

    cands = []
    for s in ("train", "val", "test"):
        root = Path(a.rdd) / s
        for lbl in sorted((root / "labels").glob("*.txt")):
            m = RDD_RE.match(lbl.stem)
            if not m or m.group(1) == "China_Drone":
                continue
            key = (m.group(1), float(m.group(2)))
            if key in used:
                continue
            classes = {int(float(ln.split()[0])) for ln in lbl.read_text().splitlines() if ln.split()}
            if 4 in classes:
                continue
            img = find_image(root / "images", lbl.stem)
            if img is None:
                continue
            kind = ("markings" if 3 in classes else "cracks" if classes & {0, 1, 2} else
                    "other" if classes else "empty")
            cands.append({"key": key, "path": img, "kind": kind})
    print(f"unused RDD frames without a pothole box: {len(cands)}", flush=True)

    by = defaultdict(dict)
    for (country, num), sp in used.items():
        by[country][int(num)] = sp
    stats = Counter()
    pool_by_split = defaultdict(list)
    for i, c in enumerate(cands):
        country, num = c["key"][0], int(c["key"][1])
        near = {by[country][x] for x in range(num - a.window, num + a.window + 1) if x in by[country]}
        if "train" in near:
            stats["dropped: train image within window"] += 1
        elif {"val", "test"} <= near:
            stats["dropped: val and test within window"] += 1
        elif not near:
            stats["dropped: no used image within window"] += 1
        else:
            sp = next(iter(near))
            stats[f"kept -> {sp}"] += 1
            pool_by_split[sp].append({"id": f"{country}:{num}", "cands": [i]})
    print(dict(stats), flush=True)

    rng = random.Random(a.seed)
    rows, jobs = [], []
    for sp in ("val", "test"):
        rs = pool_by_split[sp]
        rng.shuffle(rs)
        n = 0
        for r in rs:
            if n >= a.max_per_split:
                break
            for i in r["cands"]:
                c = cands[i]
                name = f"evalneg_RDD_{c['path'].stem}.jpg"
                rows.append({"split": sp, "image": name, "source": "RDD", "kind": c["kind"],
                             "upstream": str(c["path"]), "run": r["id"]})
                jobs.append((str(c["path"]), str(out / sp / "images" / name)))
                n += 1
    counts = Counter((r["split"], r["kind"]) for r in rows)
    countries = Counter((r["split"], r["run"].split(":")[0]) for r in rows)
    print("selected:", dict(sorted(counts.items())), "\nby country:", dict(sorted(countries.items())), flush=True)
    if a.dry_run:
        return 0
    for sp in ("val", "test"):
        (out / sp / "images").mkdir(parents=True, exist_ok=True)
    with Pool(a.workers, initializer=init, initargs=(a.max_side,)) as pool:
        pool.map(materialize, jobs, chunksize=32)
    with open(out / "negatives.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source", "kind", "upstream", "run"])
        w.writeheader()
        w.writerows(rows)
    (out / "manifest.json").write_text(json.dumps({
        "args": vars(a), "stats": dict(stats), "selected": {f"{k[0]} {k[1]}": v for k, v in counts.items()},
        "by_country": {f"{k[0]} {k[1]}": v for k, v in countries.items()}}, indent=1) + "\n")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
