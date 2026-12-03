#!/usr/bin/env python3
"""Score models on VALIDATION data for model selection (merges, thresholds).

Same scorer as scripts/eval_false_alarms.py (imported from it), but on val
images, so a choice made here leaves the test split untouched for the final
report. The val sets are chosen so that no model descended from clean_v2 has
trained on them:

* pothole val: clean_split_v3 val images that were also val in clean_split_v2
  (and are val in v3neg and v4): never in any training split (1,279 images).
  Labels are v3's (v4's val copies have small potholes inpainted);
* pothole-free val: negatives_v2 val frames (RDD cracks / markings / empty road)
  and the v3 val images with empty labels (Stellenbosch). No BharatPotHole
  empty frames: they hide unlabelled potholes (runs/data_audit).

    .venv/bin/python scripts/eval_val_selection.py \\
        --model clean_v2=runs/clean_v2-yolo26m/weights/best.pt \\
        --model wise_v4_a50=runs/merge_v4/wise_v4_a50.pt \\
        --out runs/merge_v4/val_selection.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import THRESHOLDS, false_alarms, pothole_scores, predict, read_boxes  # noqa: E402


def main(a: argparse.Namespace) -> int:
    v3, v2 = Path(a.split).resolve(), Path(a.v2_split).resolve()
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    v2val = {r["image"] for r in csv.DictReader(open(v2 / "sources.csv")) if r["split"] == "val"}
    rows = [r for r in csv.DictReader(open(v3 / "sources.csv")) if r["split"] == "val"]
    val = {str(v3 / "val" / "images" / r["image"]): r["source"] for r in rows}
    gts = {p: read_boxes(v3 / "val" / "labels" / (Path(p).stem + ".txt")) for p in val}
    common = [p for p in val if Path(p).name in v2val and len(gts[p])]
    neg = {p: f"{val[p]} empty" for p in val if len(gts[p]) == 0}
    nd = Path(a.negatives).resolve()
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "val" and r["source"] != "BharatPotHole":
            neg[str(nd / "val" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    paths = sorted({Path(p) for p in common + list(neg)})
    print(f"pothole val images {len(common)}, pothole-free val frames {len(neg)}", flush=True)

    results = {"split": str(v3), "imgsz": a.imgsz, "thresholds": THRESHOLDS, "models": {}}
    for spec in a.model:
        name, weights = spec.split("=", 1)
        cache = out.parent / f"val_preds_{name}.json"
        if cache.exists() and json.loads(cache.read_text()).get("weights") == weights:
            preds = json.loads(cache.read_text())["preds"]
        else:
            print(f"predicting {name} ({weights})", flush=True)
            preds = predict(weights, paths, a.imgsz, a.device)
            cache.write_text(json.dumps({"weights": weights, "imgsz": a.imgsz, "preds": preds}))
        results["models"][name] = {"weights": weights,
                                   "pothole_val": pothole_scores(common, gts, val, preds),
                                   "false_alarms_val": false_alarms(neg, preds)}
    out.write_text(json.dumps(results, indent=2) + "\n")

    names = list(results["models"])
    first = results["models"][names[0]]
    print(f"\n{'model':16s}{'AP50':>8s}" + "".join(f"{'found@' + str(t):>12s}{'P@' + str(t):>8s}" for t in THRESHOLDS)
          + "".join(f"{'neg@' + str(t):>10s}" for t in THRESHOLDS) + "   per-source AP50")
    srcs = [k for k in first["pothole_val"] if k != "ALL"]
    for n in names:
        pv, fa = results["models"][n]["pothole_val"], results["models"][n]["false_alarms_val"]["ALL"]
        line = f"{n:16s}{pv['ALL']['AP50']:8.3f}"
        for t in THRESHOLDS:
            line += f"{pv['ALL'][f'conf{t}']['found']:12d}{pv['ALL'][f'conf{t}']['precision']:8.2f}"
        for t in THRESHOLDS:
            line += f"{fa[f'conf{t}']['share_flagged'] * 100:9.1f}%"
        line += "   " + " ".join(f"{s[:6]} {pv[s]['AP50']:.3f}" for s in srcs)
        print(line)
    print(f"(pothole val {first['pothole_val']['ALL']['images']} images / {first['pothole_val']['ALL']['potholes']} "
          f"potholes; neg = share of {first['false_alarms_val']['ALL']['frames']} pothole-free val frames flagged)")
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", action="append", required=True, help="name=weights.pt (repeatable)")
    p.add_argument("--split", default="datasets/clean_split_v3_1280")
    p.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--device", default="0")
    p.add_argument("--out", default="runs/merge_v4/val_selection.json")
    raise SystemExit(main(p.parse_args()))
