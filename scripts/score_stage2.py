#!/usr/bin/env python3
"""Score cached Stage-1 boxes with a trained Stage-2 verifier and save them.

``train_stage2_oof.py`` saved verifier scores only for val
(``val_scored_best.json``). This writes the same format, {image: [[x1, y1, x2,
y2, s1, s2], ...]}, for any Stage-1 prediction file, so the end-to-end pipeline
can be re-scored offline with other metrics or fusion settings.

Only boxes with Stage-1 conf >= ``--min-s1-conf`` are scored (same floor as
training); only pothole images and non-Bharat pothole-free frames of the split
are scored (BharatPotHole empty frames hide unlabelled potholes and are left
out of every false-alarm figure).

Run with the comfy env (timm):
  /home/ad/miniconda3/envs/comfy/bin/python scripts/score_stage2.py \
      --preds runs/stage1_ms_budget-yolo26m/preds_test_selected.json --split test \
      --out runs/report_ratio/stage2_test_tta.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402
from train_stage2_oof import candidates, load_model, score  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preds", required=True, help="Stage-1 prediction json ({'preds': {...}} or {...})")
    ap.add_argument("--split", choices=["val", "test"], required=True)
    ap.add_argument("--ckpt", default="runs/stage2_oof_convnext_s/weights/best.pt")
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-s1-conf", type=float, default=0.005)
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--all-images", action="store_true",
                    help="score every image in --preds (e.g. eval_negatives_v3) instead of the split's sets")
    args = ap.parse_args()

    out = Path(args.out)
    if out.exists():
        print(f"{out} exists, skipping")
        return 0
    d = json.loads(Path(args.preds).read_text())
    preds = d.get("preds", d)
    v3, nd = Path(args.v3_split).resolve(), Path(args.negatives).resolve()
    if args.all_images:
        pos, neg = [], list(preds)
    elif args.split == "val":
        pos, _, _, neg = load_val_sets(v3, Path(args.v2_split).resolve(), nd)
    else:
        pos, _, _, neg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
    if not args.all_images:
        neg = [p for p, g in neg.items() if not g.startswith("BharatPotHole")]
    flat = candidates(preds, sorted(set(pos) | set(neg)), args.min_s1_conf)
    print(f"{len(flat)} candidates (s1 >= {args.min_s1_conf}) on {len(pos)} pothole + {len(neg)} free frames", flush=True)

    dev = torch.device("cuda")
    model, crop, draw = load_model(Path(args.ckpt), dev)
    t = time.time()
    scored = score(model, flat, crop, draw, dev, workers=args.workers)
    print(f"scored in {time.time() - t:.0f}s", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"stage1_preds": args.preds, "ckpt": args.ckpt, "min_s1_conf": args.min_s1_conf,
                               "split": args.split, "preds": scored}))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
