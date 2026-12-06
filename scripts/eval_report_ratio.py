#!/usr/bin/env python3
"""Pick the pipeline with the most reported potholes at TP:FP >= 3, on val only.

Metric: ``report_metrics`` (a TP is a reported pothole: box IoU >= 0.1 with a
labelled pothole not yet reported; duplicates count as neither). Uses only
cached predictions; no training.

Protocol (fixed 2026-12-05 before any result was read):

* Pipeline = Stage-1 config -> optional verifier fusion s1^a * s2^(1-a)
  -> merge step (greedy NMS at ``nms`` + optional containment suppression).
  Boxes with Stage-1 conf < 0.005 are dropped everywhere (the verifier's floor).
* Three families, each with its own winner = highest val R@3:1 (ties: the
  first in the order below, i.e. the simpler pipeline):
    board      one 640 pass on the board, no verifier
    board+ver  one 640 pass + the OOF verifier (would run on the server)
    overall    every cached Stage-1 config, with or without the verifier
* Test is read once per family winner plus fixed reference rows (no selection
  among them on test). Test deployment numbers use the val threshold.
* 95% CIs: grouped bootstrap over recordings/sequences (2,000 resamples),
  paired for differences.

Test set note: ``load_test_sets`` returns every v3 test image as a "pothole
image", including 172 empty Stellenbosch frames that are also in the
pothole-free list, so budget_metrics test figures since 2026-12-03 counted
those frames twice. Here pothole images = test images with >= 1 labelled box.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_stage1_budget import union_nms  # noqa: E402
from report_metrics import Scored, group_ids, merge_boxes, paired_ci  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402

FLOOR = 0.005
MS = "runs/stage1_ms_budget-yolo26m"
STAGE1 = {
    "ms_budget @640": (f"{MS}/preds_val_640.json", f"{MS}/preds_test_640.json"),
    "clean_v2 m640": ("runs/eval_false_alarms/val_preds_clean_v2.json", "runs/eval_false_alarms/preds_clean_v2.json"),
    "ms_budget @960": (f"{MS}/preds_val_960.json", f"{MS}/preds_test_960.json"),
    "ms_budget @1280": (f"{MS}/preds_val_1280.json", f"{MS}/preds_test_1280.json"),
    "clean_v2_1280 s@1280": ("runs/road_roi_1280_eval/preds_clean_v2_1280_s_val.json",
                             "runs/road_roi_1280_eval/preds_clean_v2_1280_s_test.json"),
    "ms_budget TTA 640+1280": (f"{MS}/preds_val_selected.json", f"{MS}/preds_test_selected.json"),
}
VERIFIED = {  # [x1, y1, x2, y2, s1, s2], already floored at s1 >= 0.005
    "ms_budget @640 + verifier": ("runs/report_ratio/stage2_val_640.json", "runs/report_ratio/stage2_test_640.json"),
    "ms_budget TTA + verifier": ("runs/stage2_oof_convnext_s/val_scored_best.json",
                                 "runs/report_ratio/stage2_test_tta.json"),
}
ALPHAS = [0.0, 0.2, 0.35, 0.5, 0.65, 0.8]
MERGES = [(nms, c) for nms in (1.0, 0.5, 0.3, 0.15) for c in (None, 0.8, 0.5)]
BOARD = ["ms_budget @640", "clean_v2 m640"]

SETS: dict = {}  # filled in main, read by pool workers (fork)


def fuse_scores(raw: dict, alpha: float) -> dict:
    """s1^a * s2^(1-a), as eval_stage2_pipeline.fuse_scores (not imported: it pulls in timm)."""
    return {p: [[x1, y1, x2, y2, (max(s1, 1e-6) ** alpha) * (max(s2, 1e-6) ** (1.0 - alpha))]
                for x1, y1, x2, y2, s1, s2 in bs] for p, bs in raw.items()}


def load(path: str) -> dict:
    d = json.loads(Path(path).read_text())
    return d.get("preds", d)


def pipeline_preds(split: str, cfg: str, alpha: float | None, merge: tuple) -> dict:
    if alpha is None:
        raw = {p: [b[:5] for b in bs if b[4] >= FLOOR] for p, bs in SETS["s1"][cfg][split].items()}
    else:
        raw = fuse_scores(SETS["ver"][cfg][split], alpha)
    nms, c = merge
    return {p: merge_boxes(np.array(bs, float).reshape(-1, 5), nms, c).tolist() for p, bs in raw.items()}


def scored(split: str, cfg: str, alpha, merge, iou_thr=0.1, min_area=0.0, subset=None) -> Scored:
    s = SETS[split]
    pos = s["pos"] if subset is None else [p for p in s["pos"] if subset(p)]
    return Scored(pipeline_preds(split, cfg, alpha, merge), pos, s["gts"], s["neg"], iou_thr, min_area)


def val_point(key):
    cfg, alpha, merge = key
    return key, scored("val", cfg, alpha, merge).at_ratio()


def name(key) -> str:
    cfg, alpha, (nms, c) = key
    a = "" if alpha is None else f", a={alpha:g}"
    m = "no extra merge" if nms >= 1.0 and c is None else f"merge nms {nms:g}" + (f" + contain {c:g}" if c else "")
    return f"{cfg}{a}, {m}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="runs/report_ratio")
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    out = Path(args.out)
    t0 = time.time()

    v3, nd = Path("datasets/clean_split_v3_1280").resolve(), Path("datasets/negatives_v2_1280").resolve()
    vpos, vsrc, vgts, vneg = load_val_sets(v3, Path("datasets/clean_split_v2_1280").resolve(), nd)
    tpos, tsrc, tgts, tneg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
    for name_, pos, src, gts, neg in (("val", vpos, vsrc, vgts, vneg), ("test", tpos, tsrc, tgts, tneg)):
        pos = sorted(p for p in pos if len(gts[p]))
        neg = sorted(p for p, g in neg.items() if not g.startswith("BharatPotHole"))
        SETS[name_] = {"pos": pos, "neg": neg, "gts": gts, "src": src,
                       "groups": group_ids(pos + neg, src, nd)}
        print(f"{name_}: {len(pos)} pothole images ({sum(len(gts[p]) for p in pos)} potholes), "
              f"{len(neg)} pothole-free frames, {SETS[name_]['groups'].max() + 1} groups", flush=True)
    SETS["s1"] = {k: {"val": load(v), "test": load(t)} for k, (v, t) in STAGE1.items()}
    SETS["s1"]["union clean_v2 640 + 1280 s"] = {
        sp: union_nms([SETS["s1"]["clean_v2 m640"][sp], SETS["s1"]["clean_v2_1280 s@1280"][sp]]) for sp in ("val", "test")}
    SETS["ver"] = {k: {"val": load(v), "test": load(t)} for k, (v, t) in VERIFIED.items()}

    # ---- val grid
    keys = [(c, None, m) for c in SETS["s1"] for m in MERGES] + \
           [(c, a, m) for c in SETS["ver"] for a in ALPHAS for m in MERGES]
    with Pool(args.workers) as pool:
        grid = dict(pool.map(val_point, keys, chunksize=4))
    print(f"val grid: {len(grid)} pipelines in {time.time() - t0:.0f}s", flush=True)

    fams = {
        "board": [k for k in keys if k[0] in BOARD and k[1] is None],
        "board+ver": [k for k in keys if k[0] == "ms_budget @640 + verifier"],
        "overall": keys,
    }
    winners = {f: max(ks, key=lambda k: (grid[k]["recall"], -ks.index(k))) for f, ks in fams.items()}
    none = (1.0, None)
    refs = {
        "current pipeline (TTA + verifier a=0.65)": ("ms_budget TTA + verifier", 0.65, none),
        "TTA stage 1 only": ("ms_budget TTA 640+1280", None, none),
        "ms_budget @640": ("ms_budget @640", None, none),
        "clean_v2 m640": ("clean_v2 m640", None, none),
    }
    for f, k in winners.items():
        nomerge = (k[0], k[1], none)
        if k[2] != none:
            refs[f"{f} winner without merge"] = nomerge

    # ---- report rows
    phone = lambda p: "signal-" not in Path(p).name  # noqa: E731
    rows = {}
    for label, key in [(f"WINNER {f}", k) for f, k in winners.items()] + list(refs.items()):
        if any(r["key"] == list(key) for r in rows.values()):
            rows[label] = next(r for r in rows.values() if r["key"] == list(key))
            continue
        sv, st = scored("val", *key), scored("test", *key)
        rv = sv.at_ratio()
        r = {"key": list(key), "pipeline": name(key), "val": rv, "test_oracle": st.at_ratio()}
        if rv["thr"] is not None:
            r["test_at_val_thr"] = st.at_threshold(rv["thr"])
            r["test_recall_by_source_at_val_thr"] = st.recall_by_group(rv["thr"], SETS["test"]["src"])
            r["test_without_phone_at_val_thr"] = scored("test", *key, subset=phone).at_threshold(rv["thr"])
        r["test_oracle_iou0.3"] = scored("test", *key, iou_thr=0.3).at_ratio()
        r["test_oracle_iou0.5"] = scored("test", *key, iou_thr=0.5).at_ratio()
        r["test_oracle_ignore_below_0.0005"] = scored("test", *key, min_area=0.0005).at_ratio()
        r["test_oracle_without_phone"] = scored("test", *key, subset=phone).at_ratio()
        rows[label] = r
        tv = r.get("test_at_val_thr", {})
        print(f"{label:48s} val R@3:1 {rv['recall']:.3f} (thr {rv['thr']}) | test R@3:1 {r['test_oracle']['recall']:.3f}"
              f" | test @val thr: R {tv.get('recall', 0):.3f} TP:FP {tv.get('ratio', 0):.2f}\n    {r['pipeline']}", flush=True)

    # ---- paired bootstrap
    pairs = [("WINNER overall", "current pipeline (TTA + verifier a=0.65)"),
             ("WINNER overall", "WINNER board"),
             ("WINNER board+ver", "WINNER board"),
             ("WINNER board", "clean_v2 m640"),
             ("current pipeline (TTA + verifier a=0.65)", "TTA stage 1 only")]
    pairs += [(f"WINNER {f}", f"{f} winner without merge") for f in winners if f"{f} winner without merge" in refs]
    cis = {}
    for a, b in pairs:
        ka, kb = tuple(rows[a]["key"]), tuple(rows[b]["key"])
        if ka == kb:
            continue
        for sp in ("val", "test"):
            ka_, kb_ = (ka[0], ka[1], tuple(ka[2])), (kb[0], kb[1], tuple(kb[2]))
            ci = paired_ci(scored(sp, *ka_), scored(sp, *kb_), SETS[sp]["groups"], args.boot)
            cis[f"{a} vs {b} [{sp}]"] = ci
            print(f"CI {sp:4s} {a} vs {b}: diff {ci['diff'][0]:+.3f}..{ci['diff'][1]:+.3f}", flush=True)

    top = sorted(grid.items(), key=lambda kv: -kv[1]["recall"])[:25]
    report = {"protocol": __doc__, "target_ratio": 3.0, "report_iou": 0.1, "floor": FLOOR,
              "sets": {sp: {"pothole_images": len(SETS[sp]["pos"]), "free_frames": len(SETS[sp]["neg"]),
                            "potholes": int(sum(len(SETS[sp]["gts"][p]) for p in SETS[sp]["pos"])),
                            "groups": int(SETS[sp]["groups"].max() + 1)} for sp in ("val", "test")},
              "winners": {f: name(k) for f, k in winners.items()}, "rows": rows, "bootstrap_95ci": cis,
              "val_top25": [{"pipeline": name(k), **v} for k, v in top],
              "val_grid": [{"pipeline": name(k), "recall": v["recall"], "thr": v["thr"]} for k, v in grid.items()]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    print(f"-> {out / 'report.json'} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
