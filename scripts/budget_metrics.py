#!/usr/bin/env python3
"""Recall at a fixed false-box budget (partial FROC) for pothole detectors.

Why this metric (see runs/stage1_ms_budget/README.md): a recall-first Stage 1
hands every box above its threshold to Stage 2, so what matters is how many
real potholes it finds for a given number of false boxes per frame. Recall at
a fixed *confidence* can be raised by shifting every score up (the
``stage1_recall_v3neg`` run did exactly that and found fewer potholes at equal
false alarms); recall at a fixed *false-box budget* cannot.

* ``R@b``: share of GT potholes matched (IoU >= 0.5, greedy by confidence)
  when the threshold admits at most ``b * frames`` false boxes, counted over
  pothole images AND pothole-free frames together.
* ``pFROC``: mean of R@1, R@2, R@4 (the budgets a verifier can afford).
* ``maxR``: recall with every box kept (the stage-1 ceiling).
* ``stepAP``: COCO-style 101-point AP without the trailing (1, 0) ramp that
  ``eval_false_alarms.ap101`` adds (that ramp inflates AP for models that
  output fewer boxes).
* ``maxF1``: best F1 on pothole images (P, R, conf at that point).
* ``negflag@b``: share of pothole-free frames with any box at the R@b threshold.
"""

from __future__ import annotations

import numpy as np

from eval_false_alarms import area, match

BUDGETS = (0.25, 0.5, 1.0, 2.0, 4.0)
PFROC_BUDGETS = (1.0, 2.0, 4.0)


def _box5(boxes) -> np.ndarray:
    return np.array([list(b[:5]) for b in boxes], dtype=float).reshape(-1, 5)


def budget_from_arrays(
    tp: np.ndarray,
    conf: np.ndarray,
    npos: int,
    nframes: int,
    extra_fp_conf: np.ndarray | None = None,
    neg_max_conf: np.ndarray | None = None,
    budgets: tuple[float, ...] = BUDGETS,
) -> dict:
    """Core metric. ``tp``/``conf``: every kept prediction on pothole images
    (tp in {0,1}); ``extra_fp_conf``: predictions on pothole-free frames (all
    false); ``nframes``: pothole images + pothole-free frames;
    ``neg_max_conf``: per pothole-free frame, its highest box score (-1 if none)."""
    tp = np.asarray(tp, float)
    conf = np.asarray(conf, float)
    extra = np.asarray(extra_fp_conf if extra_fp_conf is not None else [], float)
    out: dict = {"npos": int(npos), "nframes": int(nframes)}
    if npos == 0 or nframes == 0:
        return out
    o = np.argsort(-conf, kind="stable")
    tp, conf = tp[o], conf[o]
    fp_conf = -np.sort(-np.concatenate([conf[tp == 0], extra]))
    for b in budgets:
        k = int(b * nframes)
        reached = k < len(fp_conf)
        thr = float(fp_conf[k]) if reached else (float(fp_conf[-1]) - 1e-9 if len(fp_conf) else -1.0)
        sel = conf > thr
        out[f"R@{b:g}"] = float(tp[sel].sum() / npos)
        out[f"thr@{b:g}"] = thr
        out[f"reached@{b:g}"] = bool(reached)
        if neg_max_conf is not None and len(neg_max_conf):
            out[f"negflag@{b:g}"] = float((np.asarray(neg_max_conf) > thr).mean())
    out["pFROC"] = float(np.mean([out[f"R@{b:g}"] for b in PFROC_BUDGETS if f"R@{b:g}" in out]))
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec = ctp / npos
    prec = ctp / np.maximum(ctp + cfp, 1)
    out["maxR"] = float(rec[-1]) if len(rec) else 0.0
    if len(rec):
        f1 = 2 * prec * rec / np.maximum(prec + rec, 1e-9)
        i = int(f1.argmax())
        out["maxF1"], out["P@maxF1"], out["R@maxF1"], out["conf@maxF1"] = (
            float(f1[i]), float(prec[i]), float(rec[i]), float(conf[i]))
        mpre = np.maximum.accumulate(prec[::-1])[::-1]
        idx = np.searchsorted(rec, np.linspace(0, 1, 101), side="left")
        out["stepAP"] = float(np.mean([mpre[j] if j < len(mpre) else 0.0 for j in idx]))
    else:
        out.update(maxF1=0.0, stepAP=0.0)
    return out


def budget_report(
    preds: dict[str, list],
    pos_paths: list[str],
    gts: dict[str, np.ndarray],
    neg_paths: list[str],
    min_area: float = 0.0,
    src: dict[str, str] | None = None,
    budgets: tuple[float, ...] = BUDGETS,
) -> dict:
    """Score a {image_path: [[x1,y1,x2,y2,score,...], ...]} prediction dict.
    ``neg_paths`` should already exclude BharatPotHole empty frames (they hide
    unlabelled potholes). With ``src``, also reports R@1 per source."""
    tp_all, conf_all, src_all, npos = [], [], [], 0
    gt_src: dict[str, int] = {}
    for p in pos_paths:
        pr = _box5(preds.get(p, []))
        if len(pr):
            pr = pr[np.argsort(-pr[:, 4], kind="stable")]
        g = gts[p]
        t, keep = match(pr, g, min_area)
        n = int((area(g) >= min_area).sum()) if len(g) else 0
        npos += n
        tp_all.append(t[keep])
        conf_all.append(pr[keep, 4] if len(pr) else np.zeros(0))
        if src is not None:
            gt_src[src[p]] = gt_src.get(src[p], 0) + n
            src_all += [src[p]] * int(keep.sum())
    extra, neg_max = [], []
    for p in neg_paths:
        pr = _box5(preds.get(p, []))
        if min_area and len(pr):
            pr = pr[area(pr[:, :4]) >= min_area]
        extra.append(pr[:, 4])
        neg_max.append(pr[:, 4].max() if len(pr) else -1.0)
    tp = np.concatenate(tp_all) if tp_all else np.zeros(0)
    conf = np.concatenate(conf_all) if conf_all else np.zeros(0)
    out = budget_from_arrays(
        tp, conf, npos, len(pos_paths) + len(neg_paths),
        np.concatenate(extra) if extra else None, np.array(neg_max), budgets)
    if src is not None and "thr@1" in out:
        sa = np.array(src_all)
        sel = conf > out["thr@1"]
        out["src_R@1"] = {
            s: round(float(tp[sel & (sa == s)].sum() / n), 4) for s, n in sorted(gt_src.items()) if n}
        out["src_npos"] = gt_src
    return out


def fmt_row(name: str, r: dict, width: int = 34) -> str:
    def f(b: float) -> str:
        k = f"R@{b:g}"
        return f"{r.get(k, float('nan')):.3f}" + ("" if r.get(f"reached@{b:g}", True) else "*")
    return (f"{name:{width}s} {f(0.25):>6s} {f(0.5):>6s} {f(1):>6s} {f(2):>6s} {f(4):>6s} "
            f"{r.get('pFROC', float('nan')):6.3f} {r.get('maxR', float('nan')):5.3f} "
            f"{r.get('stepAP', float('nan')):6.3f} {r.get('maxF1', float('nan')):6.3f} "
            f"{r.get('negflag@1', float('nan')):7.3f}")


HEADER = (f"{'pipeline':34s} {'R@.25':>6s} {'R@.5':>6s} {'R@1':>6s} {'R@2':>6s} {'R@4':>6s} "
          f"{'pFROC':>6s} {'maxR':>5s} {'stepAP':>6s} {'maxF1':>6s} {'negFl@1':>7s}")
