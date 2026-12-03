#!/usr/bin/env python3
"""Sweep low confidence thresholds on Stage-1 pothole detectors (val or test).

Reuses cached predictions from ``runs/eval_false_alarms/preds_*.json`` (which
already store boxes down to ``conf=0.001``) or predicts on the fly, and reports
AP50, recall, precision, F_beta (default beta=2), false boxes on pothole images,
and false-alarm share / false boxes per frame on pothole-free frames.

Examples::

    .venv/bin/python scripts/sweep_thresholds.py \\
        --mode val \\
        --model clean_v2=runs/clean_v2-yolo26m/weights/best.pt \\
        --model ft_v4=runs/ft_v4-yolo26m/weights/best.pt \\
        --model soup3=runs/merge_v4/soup3.pt

    .venv/bin/python scripts/sweep_thresholds.py \\
        --mode test \\
        --model clean_v2=runs/clean_v2-yolo26m/weights/best.pt \\
        --cache-dir runs/eval_false_alarms
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import ap101, area, match, predict, read_boxes  # noqa: E402


def f_beta(prec: float, rec: float, beta: float) -> float:
    b2 = beta * beta
    denom = b2 * prec + rec
    return (1.0 + b2) * prec * rec / denom if denom > 0 else 0.0


def load_val_sets(
    v3_dir: Path, v2_dir: Path, neg_dir: Path
) -> tuple[list[str], dict[str, str], dict[str, np.ndarray], dict[str, str]]:
    v2val = {r["image"] for r in csv.DictReader(open(v2_dir / "sources.csv")) if r["split"] == "val"}
    rows = [r for r in csv.DictReader(open(v3_dir / "sources.csv")) if r["split"] == "val"]
    src_map = {str(v3_dir / "val" / "images" / r["image"]): r["source"] for r in rows}
    gts = {p: read_boxes(v3_dir / "val" / "labels" / (Path(p).stem + ".txt")) for p in src_map}
    pos_paths = [p for p in src_map if Path(p).name in v2val and len(gts[p])]
    neg = {p: f"{src_map[p]} empty" for p in src_map if len(gts[p]) == 0}
    if (neg_dir / "negatives.csv").exists():
        for r in csv.DictReader(open(neg_dir / "negatives.csv")):
            if r["split"] == "val" and r["source"] != "BharatPotHole":
                neg[str(neg_dir / "val" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    return pos_paths, src_map, gts, neg


def load_test_sets(
    v3_dir: Path, neg_dir: Path, neg_list: Path
) -> tuple[list[str], dict[str, str], dict[str, np.ndarray], dict[str, str]]:
    rows = [r for r in csv.DictReader(open(v3_dir / "sources.csv")) if r["split"] == "test"]
    src_map = {str(v3_dir / "test" / "images" / r["image"]): r["source"] for r in rows}
    gts = {p: read_boxes(v3_dir / "test" / "labels" / (Path(p).stem + ".txt")) for p in src_map}
    neg = {p: f"{src_map[p]} empty" for p in src_map if len(gts[p]) == 0}
    if (neg_dir / "negatives.csv").exists():
        for r in csv.DictReader(open(neg_dir / "negatives.csv")):
            if r["split"] == "test":
                neg[str(neg_dir / "test" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    if neg_list.exists():
        for line in open(neg_list):
            s, p = line.rstrip("\n").split("\t")
            if s == "test":
                neg[str(Path(p).resolve())] = "Stellenbosch empty"
    return sorted(src_map), src_map, gts, neg


def score_sweep(
    pos_paths: list[str],
    gts: dict[str, np.ndarray],
    neg: dict[str, str],
    preds: dict[str, list],
    thresholds: list[float],
    min_area: float,
    beta: float,
) -> dict:
    all_tp, all_conf, npos = [], [], 0
    for p in pos_paths:
        pr = np.array(preds.get(p, []), dtype=float).reshape(-1, 5)
        if len(pr):
            pr = pr[np.argsort(-pr[:, 4])]
        g = gts[p]
        tp, keep = match(pr, g, min_area)
        npos += int((area(g) >= min_area).sum()) if len(g) else 0
        all_tp.extend(tp[keep].tolist())
        all_conf.extend(pr[keep, 4].tolist() if len(pr) else [])

    tp_arr = np.array(all_tp, dtype=float)
    conf_arr = np.array(all_conf, dtype=float)
    neg_non_bharat = [p for p, grp in neg.items() if not grp.startswith("BharatPotHole")]

    out = {
        "images": len(pos_paths),
        "potholes": npos,
        "neg_frames_non_bharat": len(neg_non_bharat),
        "AP50": round(ap101(tp_arr, conf_arr, npos), 4),
        "thresholds": {},
    }
    for t in thresholds:
        k = conf_arr >= t
        found = int(tp_arr[k].sum())
        flagged = int(k.sum())
        rec = found / max(npos, 1)
        prec = found / max(flagged, 1)
        fb_per_img = [
            sum(
                1
                for b in preds.get(n, [])
                if b[4] >= t and (b[2] - b[0]) * (b[3] - b[1]) >= min_area
            )
            for n in neg_non_bharat
        ]
        n_neg = max(len(neg_non_bharat), 1)
        out["thresholds"][f"{t:g}"] = {
            "found": found,
            "recall": round(rec, 4),
            "precision": round(prec, 4),
            f"F{beta:g}": round(f_beta(prec, rec, beta), 4),
            "pos_false_boxes": flagged - found,
            "neg_flagged_share": round(sum(1 for x in fb_per_img if x > 0) / n_neg, 4),
            "neg_boxes_per_frame": round(sum(fb_per_img) / n_neg, 3),
        }
    return out


def resolve_preds(
    name: str,
    weights: str,
    paths: list[Path],
    cache_dir: Path,
    mode: str,
    imgsz: int,
    device: str,
) -> dict[str, list]:
    candidates = [
        cache_dir / f"{mode}_preds_{name}.json",
        cache_dir / f"preds_{name}.json",
    ]
    needed = {str(p) for p in paths}
    for c in candidates:
        if c.exists():
            data = json.loads(c.read_text())
            preds = data.get("preds", {})
            if needed.issubset(preds.keys()):
                print(f"[cache hit] {name} <- {c}")
                return preds
    print(f"[predicting] {name} ({weights}) on {len(paths)} images...")
    preds = predict(weights, paths, imgsz, device)
    out_cache = cache_dir / f"{mode}_preds_{name}.json"
    out_cache.parent.mkdir(parents=True, exist_ok=True)
    out_cache.write_text(json.dumps({"weights": weights, "imgsz": imgsz, "preds": preds}))
    return preds


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("val", "test"), default="val")
    ap.add_argument("--model", action="append", required=True, help="name=weights.pt")
    ap.add_argument("--split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    ap.add_argument("--thresholds", default="0.05,0.10,0.15,0.25,0.45")
    ap.add_argument("--ignore-below", type=float, default=0.0005)
    ap.add_argument("--beta", type=float, default=2.0)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="0")
    ap.add_argument("--cache-dir", default="runs/eval_false_alarms")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    v3 = Path(args.split).resolve()
    v2 = Path(args.v2_split).resolve()
    nd = Path(args.negatives).resolve()
    neg_list = Path(args.neg_list).resolve()
    cache_dir = Path(args.cache_dir).resolve()
    thresholds = [float(x) for x in args.thresholds.split(",") if x.strip()]

    if args.mode == "val":
        pos_paths, _, gts, neg = load_val_sets(v3, v2, nd)
    else:
        pos_paths, _, gts, neg = load_test_sets(v3, nd, neg_list)

    all_paths = sorted({Path(p) for p in pos_paths + list(neg)})
    modes = [("all_sizes", 0.0)]
    if args.ignore_below > 0:
        modes.append((f"ignore_below_{args.ignore_below:g}", args.ignore_below))

    results: dict = {"mode": args.mode, "thresholds": thresholds, "beta": args.beta, "models": {}}
    for spec in args.model:
        name, weights = spec.split("=", 1)
        preds = resolve_preds(name, weights, all_paths, cache_dir, args.mode, args.imgsz, args.device)
        mres = {"weights": weights}
        for mname, mn in modes:
            mres[mname] = score_sweep(pos_paths, gts, neg, preds, thresholds, mn, args.beta)
        results["models"][name] = mres

    fkey = f"F{args.beta:g}"
    for mname, _ in modes:
        print(f"\n================ {args.mode.upper()} | {mname} ================")
        for name, mres in results["models"].items():
            s = mres[mname]
            print(f"\n[{name}] ({s['images']} pos imgs, {s['potholes']} potholes, "
                  f"{s['neg_frames_non_bharat']} non-Bharat neg frames) | AP50={s['AP50']:.4f}")
            print(f"  {'conf':>6s}  {'found':>6s}  {'Recall':>7s}  {'Prec':>7s}  {fkey:>7s}  "
                  f"{'posFP':>6s}  {'negFlag%':>8s}  {'negBox/fr':>9s}")
            for t in thresholds:
                r = s["thresholds"][f"{t:g}"]
                print(
                    f"  {t:6.2f}  {r['found']:6d}  {r['recall']:7.4f}  {r['precision']:7.4f}  "
                    f"{r[fkey]:7.4f}  {r['pos_false_boxes']:6d}  {r['neg_flagged_share']*100:7.1f}%  "
                    f"{r['neg_boxes_per_frame']:9.3f}"
                )

    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2) + "\n")
        print(f"\n-> saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
