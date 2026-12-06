#!/usr/bin/env python3
"""Evaluate a Stage-1 detector at several inference sizes by recall at a false-box budget.

1. Predicts the selection val set and the v3 test set (+ pothole-free frames)
   at each ``--sizes`` (cached per size in the run dir), plus a same-weights
   test-time union of two sizes (``--tta``, NMS 0.6).
2. Picks configurations on VAL ONLY (rule fixed before looking at test):
     * ``selected``: highest val pFROC among the new model's configs;
     * ``board``: the new model at ``--board-size`` (what fits the ROCK 4D budget).
3. Reports val and test for those, all other configs of the new model, and
   baselines (clean_v2 640, clean_v2_1280-yolo26s 1280, their union).
   Test subsets: all, without the two suspect phone recordings, ignoring
   GT < 0.05% of the image.

Writes ``<run>/budget_eval.json`` and the selected config's val/test
predictions as ``<run>/preds_{val,test}_selected.json`` (input for Stage 2).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
from torchvision.ops import nms

sys.path.insert(0, str(Path(__file__).resolve().parent))
from budget_metrics import HEADER, budget_report, fmt_row  # noqa: E402
from eval_false_alarms import predict  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402

BASELINES = {
    "clean_v2 m640": ("runs/eval_false_alarms/val_preds_clean_v2.json", "runs/eval_false_alarms/preds_clean_v2.json"),
    "clean_v2_1280 s@1280": ("runs/road_roi_1280_eval/preds_clean_v2_1280_s_val.json",
                             "runs/road_roi_1280_eval/preds_clean_v2_1280_s_test.json"),
}


def union_nms(dicts: list[dict], iou_thr: float = 0.6, max_det: int = 300) -> dict:
    out = {}
    for p in set().union(*dicts):
        boxes = [list(b[:5]) for d in dicts for b in d.get(p, [])]
        if not boxes:
            out[p] = []
            continue
        arr = np.array(boxes, np.float32)
        keep = nms(torch.from_numpy(arr[:, :4]), torch.from_numpy(arr[:, 4]), iou_thr)[:max_det].numpy()
        out[p] = arr[keep].tolist()
    return out


def load_preds(path: str) -> dict:
    d = json.loads(Path(path).read_text())
    return d.get("preds", d)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--name", required=True, help="label for the new model")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--sizes", default="640,960,1280")
    ap.add_argument("--tta", default="640+1280", help="'a+b' same-weights union, empty to skip")
    ap.add_argument("--board-size", type=int, default=640)
    ap.add_argument("--device", default="0")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    v3, nd = Path(args.v3_split).resolve(), Path(args.negatives).resolve()
    vpos, vsrc, vgts, vneg = load_val_sets(v3, Path(args.v2_split).resolve(), nd)
    vneg = sorted(p for p, g in vneg.items() if not g.startswith("BharatPotHole"))
    tpos, tsrc, tgts, tneg_all = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
    tneg = sorted(p for p, g in tneg_all.items() if not g.startswith("BharatPotHole"))
    val_paths = sorted(set(vpos) | set(vneg))
    test_paths = sorted(set(tpos) | set(tneg_all))

    sizes = [int(s) for s in args.sizes.split(",") if s]
    cfg: dict[str, dict[str, dict]] = {}
    for s in sizes:
        cfg[f"{args.name} @{s}"] = {}
        for split, paths in (("val", val_paths), ("test", test_paths)):
            cache = out_dir / f"preds_{split}_{s}.json"
            if cache.exists():
                preds = load_preds(str(cache))
            else:
                print(f"[predict] {args.name} {split} @{s} ({len(paths)} images)", flush=True)
                preds = predict(args.weights, [Path(p) for p in paths], s, args.device)
                cache.write_text(json.dumps({"weights": args.weights, "imgsz": s, "preds": preds}))
            cfg[f"{args.name} @{s}"][split] = preds
    if args.tta:
        a, b = (int(x) for x in args.tta.split("+"))
        if a in sizes and b in sizes:
            cfg[f"{args.name} TTA {a}+{b}"] = {
                sp: union_nms([cfg[f"{args.name} @{a}"][sp], cfg[f"{args.name} @{b}"][sp]]) for sp in ("val", "test")}
    new_cfgs = list(cfg)

    base = {k: {"val": load_preds(v), "test": load_preds(t)} for k, (v, t) in BASELINES.items()}
    base["union clean_v2 640 + 1280 s"] = {
        sp: union_nms([base["clean_v2 m640"][sp], base["clean_v2_1280 s@1280"][sp]]) for sp in ("val", "test")}

    report: dict = {"weights": args.weights, "val": {}, "test": {}}
    print("\n======== VAL (selection set: %d pothole imgs, %d pothole-free frames) ========" % (len(vpos), len(vneg)))
    print(HEADER)
    for k, d in {**cfg, **base}.items():
        r = budget_report(d["val"], vpos, vgts, vneg, 0.0, vsrc)
        report["val"][k] = r
        print(fmt_row(k, r))

    selected = max(new_cfgs, key=lambda k: report["val"][k]["pFROC"])
    board = f"{args.name} @{args.board_size}"
    report["selected"], report["board"] = selected, board
    print(f"\nSelected on val (max pFROC): {selected}   board config: {board}")

    phone = lambda p: "signal-" in Path(p).name  # noqa: E731
    subsets = {
        "all": (tpos, 0.0),
        "without_phone_recordings": ([p for p in tpos if not phone(p)], 0.0),
        "ignore_below_0.0005": (tpos, 0.0005),
    }
    for sname, (pos, ma) in subsets.items():
        print(f"\n======== TEST | {sname} ({len(pos)} pothole imgs, {len(tneg)} non-Bharat pothole-free frames) ========")
        print(HEADER)
        report["test"][sname] = {}
        for k, d in {**cfg, **base}.items():
            r = budget_report(d["test"], pos, tgts, tneg, ma, tsrc)
            report["test"][sname][k] = r
            tag = "  <- selected" if k == selected else ("  <- board" if k == board else "")
            print(fmt_row(k, r) + tag)
    print("\nTest R@1 per source (all sizes):")
    for k in [selected, board, "clean_v2 m640", "union clean_v2 640 + 1280 s"]:
        r = report["test"]["all"][k]
        print(f"  {k:34s} " + " ".join(f"{s[:10]}={v:.2f}" for s, v in r["src_R@1"].items()))

    for sp in ("val", "test"):
        (out_dir / f"preds_{sp}_selected.json").write_text(
            json.dumps({"config": selected, "weights": args.weights, "preds": cfg[selected][sp]}))
    (out_dir / "budget_eval.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"\n-> {out_dir / 'budget_eval.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
