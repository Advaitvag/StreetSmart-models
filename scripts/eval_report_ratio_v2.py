#!/usr/bin/env python3
"""v2 of the 3:1 selection: more pothole-free frames, scored as if most frames were empty road.

Same pipelines, counting rule (``report_metrics``) and families as
``eval_report_ratio.py`` (v1, left unchanged). Protocol changes, fixed
2026-12-05 before any v2 result was read:

* Pothole-free frames = v1's (non-Bharat) + ``datasets/eval_negatives_v3``
  (RDD frames with no pothole box and no train image within +-10 numbers;
  val +825, test +1,026). Stage-1 predictions for them come from
  ``predict_eval_negatives.py`` (same predict code and settings), verifier
  scores from ``score_stage2.py --all-images``.
* Pothole-free frames are reweighted, per frame, so that they make up a share
  s of all frames: weight s/(1-s) * pothole images / pothole-free frames.
* **Selection score = mean of R@3:1 at s = 75% and s = 90%** (on val; the real
  share on our own drives is not measured yet). Winner per family = highest
  score; ties: first in v1's order.
* Reported beside it: R@3:1 at the as-is mix, R@2:1 and R@4:1 at 90%. Test
  deployment numbers use the val threshold at the same share and the same
  weighting. 95% CIs: grouped bootstrap (2,000 resamples), paired.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_report_ratio as V1  # noqa: E402
from report_metrics import group_ids, paired_ci  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402

SHARES = (0.75, 0.9)
EXTRA = "runs/report_ratio/evalneg_preds"
EXTRA_S1 = {"ms_budget @640": "ms_budget_640", "ms_budget @960": "ms_budget_960",
            "ms_budget @1280": "ms_budget_1280", "ms_budget TTA 640+1280": "ms_budget_tta",
            "clean_v2 m640": "clean_v2_m640", "clean_v2_1280 s@1280": "clean_v2_1280_s"}
EXTRA_VER = {"ms_budget @640 + verifier": "stage2_ms_budget_640", "ms_budget TTA + verifier": "stage2_ms_budget_tta"}
W: dict = {}  # split -> share -> per-image weights (order = Scored.images)


def weights(split: str, share: float | None) -> np.ndarray | None:
    if share is None:
        return None
    s = V1.SETS[split]
    w = np.ones(len(s["pos"]) + len(s["neg"]))
    w[len(s["pos"]):] = share / (1 - share) * len(s["pos"]) / len(s["neg"])
    return w


def val_point(key):
    sc = V1.scored("val", *key)
    r = {f"R@3:1 {sh:g}": sc.at_ratio(3.0, W["val"][sh]) for sh in SHARES}
    r["as_is"] = sc.at_ratio(3.0)
    r["score"] = float(np.mean([r[f"R@3:1 {sh:g}"]["recall"] for sh in SHARES]))
    return key, r


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="runs/report_ratio/v2")
    ap.add_argument("--extra-negs", default="datasets/eval_negatives_v3")
    ap.add_argument("--boot", type=int, default=2000)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    out, t0 = Path(args.out), time.time()

    v3, nd = Path("datasets/clean_split_v3_1280").resolve(), Path("datasets/negatives_v2_1280").resolve()
    xn = Path(args.extra_negs).resolve()
    xrows = list(csv.DictReader(open(xn / "negatives.csv")))
    vpos, vsrc, vgts, vneg = load_val_sets(v3, Path("datasets/clean_split_v2_1280").resolve(), nd)
    tpos, tsrc, tgts, tneg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
    for sp, pos, src, gts, neg in (("val", vpos, vsrc, vgts, vneg), ("test", tpos, tsrc, tgts, tneg)):
        pos = sorted(p for p in pos if len(gts[p]))
        neg = {p: g for p, g in neg.items() if not g.startswith("BharatPotHole")}
        neg.update({str(xn / sp / "images" / r["image"]): f"RDD {r['kind']} (new)" for r in xrows if r["split"] == sp})
        negl = sorted(neg)
        V1.SETS[sp] = {"pos": pos, "neg": negl, "gts": gts, "src": src, "neg_group": neg,
                       "groups": group_ids(pos + negl, src, nd, extra_neg_dirs=(xn,))}
        print(f"{sp}: {len(pos)} pothole images ({sum(len(gts[p]) for p in pos)} potholes), {len(negl)} "
              f"pothole-free frames, {V1.SETS[sp]['groups'].max() + 1} groups", flush=True)
    V1.SETS["s1"] = {}
    for k, (v, t) in V1.STAGE1.items():
        V1.SETS["s1"][k] = {sp: {**V1.load(f), **V1.load(f"{EXTRA}/{EXTRA_S1[k]}_{sp}.json")}
                            for sp, f in (("val", v), ("test", t))}
    V1.SETS["s1"]["union clean_v2 640 + 1280 s"] = {
        sp: V1.union_nms([V1.SETS["s1"]["clean_v2 m640"][sp], V1.SETS["s1"]["clean_v2_1280 s@1280"][sp]])
        for sp in ("val", "test")}
    V1.SETS["ver"] = {k: {sp: {**V1.load(f), **V1.load(f"{EXTRA}/{EXTRA_VER[k]}_{sp}.json")}
                          for sp, f in (("val", v), ("test", t))} for k, (v, t) in V1.VERIFIED.items()}
    for sp in ("val", "test"):
        W[sp] = {sh: weights(sp, sh) for sh in SHARES}
        missing = [p for p in V1.SETS[sp]["neg"] if p not in V1.SETS["s1"]["ms_budget @640"][sp]]
        assert not missing, f"{len(missing)} {sp} pothole-free frames without Stage-1 predictions"

    keys = [(c, None, m) for c in V1.SETS["s1"] for m in V1.MERGES] + \
           [(c, a, m) for c in V1.SETS["ver"] for a in V1.ALPHAS for m in V1.MERGES]
    with Pool(args.workers) as pool:
        grid = dict(pool.map(val_point, keys, chunksize=4))
    print(f"val grid: {len(grid)} pipelines in {time.time() - t0:.0f}s", flush=True)
    fams = {"board": [k for k in keys if k[0] in V1.BOARD and k[1] is None],
            "board+ver": [k for k in keys if k[0] == "ms_budget @640 + verifier"],
            "overall": keys}
    winners = {f: max(ks, key=lambda k: (grid[k]["score"], -ks.index(k))) for f, ks in fams.items()}
    none = (1.0, None)
    refs = {"current pipeline (TTA + verifier a=0.65)": ("ms_budget TTA + verifier", 0.65, none),
            "v1 board winner (clean_v2 m640 + contain 0.8)": ("clean_v2 m640", None, (1.0, 0.8)),
            "v1 board+ver winner": ("ms_budget @640 + verifier", 0.35, (0.15, None)),
            "v1 overall winner (union, contain 0.5)": ("union clean_v2 640 + 1280 s", None, (1.0, 0.5)),
            "TTA stage 1 only": ("ms_budget TTA 640+1280", None, none),
            "ms_budget @640": ("ms_budget @640", None, none),
            "clean_v2 m640": ("clean_v2 m640", None, none)}

    rows = {}
    for label, key in [(f"WINNER {f}", k) for f, k in winners.items()] + list(refs.items()):
        sv, st = V1.scored("val", *key), V1.scored("test", *key)
        r = {"key": [key[0], key[1], list(key[2])], "pipeline": V1.name(key), "val_score": grid[key]["score"]}
        for sh in SHARES:
            wv, wt = W["val"][sh], W["test"][sh]
            rv = sv.at_ratio(3.0, wv)
            r[f"{sh:g}"] = {"val": rv, "test_oracle": st.at_ratio(3.0, wt),
                            "test_at_val_thr": st.at_threshold(rv["thr"], wt) if rv["thr"] is not None else None}
        r["as_is"] = {"val": sv.at_ratio(3.0), "test_oracle": st.at_ratio(3.0)}
        w90 = W["test"][0.9]
        r["test_oracle_0.9_R@2:1"] = st.at_ratio(2.0, w90)
        r["test_oracle_0.9_R@4:1"] = st.at_ratio(4.0, w90)
        thr90 = r["0.9"]["val"]["thr"]
        if thr90 is not None:
            r["test_recall_by_source_at_val_thr_0.9"] = st.recall_by_group(thr90, V1.SETS["test"]["src"])
            r["test_free_flagged_by_group_at_val_thr_0.9"] = st.free_flag_by_group(thr90, V1.SETS["test"]["neg_group"])
            r["test_iou0.3_oracle_0.9"] = V1.scored("test", *key, iou_thr=0.3).at_ratio(3.0, w90)
            r["test_iou0.5_oracle_0.9"] = V1.scored("test", *key, iou_thr=0.5).at_ratio(3.0, w90)
        rows[label] = r
        t = r["0.9"]["test_at_val_thr"] or {}
        print(f"{label:46s} val score {r['val_score']:.3f} | 90%: val {r['0.9']['val']['recall']:.3f} "
              f"test {r['0.9']['test_oracle']['recall']:.3f} test@valthr R {t.get('recall', 0):.3f} "
              f"TP:FP {t.get('ratio', 0):.2f} | 75%: test {r['0.75']['test_oracle']['recall']:.3f} | "
              f"as-is test {r['as_is']['test_oracle']['recall']:.3f}\n    {r['pipeline']}", flush=True)

    pairs = [("WINNER overall", "current pipeline (TTA + verifier a=0.65)"),
             ("WINNER overall", "WINNER board"), ("WINNER board+ver", "WINNER board"),
             ("WINNER overall", "WINNER board+ver"), ("WINNER board", "clean_v2 m640"),
             ("current pipeline (TTA + verifier a=0.65)", "TTA stage 1 only")]
    cis = {}
    for a, b in pairs:
        ka, kb = rows[a]["key"], rows[b]["key"]
        if ka == kb:
            continue
        ka, kb = (ka[0], ka[1], tuple(ka[2])), (kb[0], kb[1], tuple(kb[2]))
        for sp in ("val", "test"):
            sa, sb = V1.scored(sp, *ka), V1.scored(sp, *kb)
            for sh in SHARES:
                ci = paired_ci(sa, sb, V1.SETS[sp]["groups"], args.boot, base_w=W[sp][sh])
                cis[f"{a} vs {b} [{sp}, {sh:.0%}]"] = ci
                print(f"CI {sp:4s} {sh:.0%} {a} vs {b}: {ci['diff'][0]:+.3f}..{ci['diff'][1]:+.3f}", flush=True)

    top = sorted(grid.items(), key=lambda kv: -kv[1]["score"])[:25]
    report = {"protocol": __doc__, "shares": SHARES,
              "sets": {sp: {"pothole_images": len(V1.SETS[sp]["pos"]), "free_frames": len(V1.SETS[sp]["neg"]),
                            "groups": int(V1.SETS[sp]["groups"].max() + 1)} for sp in ("val", "test")},
              "winners": {f: V1.name(k) for f, k in winners.items()}, "rows": rows, "bootstrap_95ci": cis,
              "val_top25": [{"pipeline": V1.name(k), "score": v["score"],
                             **{s: v[s]["recall"] for s in v if s != "score"}} for k, v in top]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    print(f"-> {out / 'report.json'} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
