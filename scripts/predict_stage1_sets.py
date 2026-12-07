#!/usr/bin/env python3
"""Stage-1 predictions on the report-metric sets, same code and settings as the cached ones.

Same images as ``eval_stage1_budget.py`` (val = selection set pothole images +
non-Bharat pothole-free frames; test = v3 test + pothole-free frames) plus
``datasets/eval_negatives_v3`` (as ``predict_eval_negatives.py``), predicted
with ``eval_false_alarms.predict`` (conf 0.001, NMS 0.7, max_det 300, half).

Writes ``<out>/<prefix>_{val,test,evalneg_val,evalneg_test}.json`` for the
requested splits; existing files are kept.

    .venv/bin/python scripts/predict_stage1_sets.py --weights W --prefix ft_fp_640 --out runs/fp_finetune/preds
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import predict  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--splits", default="val,test")
    ap.add_argument("--device", default="0")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--eval-negs", default="datasets/eval_negatives_v3")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    v3, nd, xn = Path(a.v3_split).resolve(), Path(a.negatives).resolve(), Path(a.eval_negs).resolve()
    xrows = list(csv.DictReader(open(xn / "negatives.csv")))
    for split in a.splits.split(","):
        if split == "val":
            pos, _, _, neg = load_val_sets(v3, Path(a.v2_split).resolve(), nd)
            paths = sorted(set(pos) | {p for p, g in neg.items() if not g.startswith("BharatPotHole")})
        else:
            pos, _, _, neg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
            paths = sorted(set(pos) | set(neg))
        for name, ps in ((split, paths),
                         (f"evalneg_{split}", [str(xn / split / "images" / r["image"]) for r in xrows if r["split"] == split])):
            f = out / f"{a.prefix}_{name}.json"
            if f.exists():
                continue
            print(f"[predict] {a.prefix} {name}: {len(ps)} images @{a.imgsz}", flush=True)
            preds = predict(a.weights, [Path(p) for p in ps], a.imgsz, a.device)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"weights": a.weights, "imgsz": a.imgsz, "preds": preds}))
            tmp.replace(f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
