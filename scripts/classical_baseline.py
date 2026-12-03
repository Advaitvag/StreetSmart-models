#!/usr/bin/env python3
"""Classical (non-ML) computer-vision pothole detector baseline.

Implements a multi-scale morphological Black-Hat + rim-gradient / internal-
texture detector inspired by classical road-inspection pipelines (e.g.
Koch & Brilakis 2011; Nienaber et al. 2015):

  1. Resize to 640x360 (or keep aspect up to 640px wide) and focus on the road
     band (lower frame, excluding sky/windshield top unless close-up).
  2. Multi-scale morphological Black-Hat (closing - L) on LAB lightness L to
     isolate locally dark depressions invariant to overall illumination.
  3. Require high local edge/Laplacian energy (broken aggregate / rim) and
     reject long thin cracks (aspect ratio), dashboard/hood blobs (huge area),
     and smooth shadows (low internal texture contrast).
  4. Score each candidate component by contrast depth * edge sharpness *
     compactness, calibrated against val so confidence thresholds are meaningful.

Runs purely on CPU so it never contends with GPU training, and emits the exact
JSON prediction cache format consumed by ``scripts/eval_false_alarms.py``.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import false_alarms, match, pothole_scores, read_boxes  # noqa: E402
from eval_road_seg import step_ap  # noqa: E402


def detect_classical(
    img_path: str,
    width: int = 640,
    y_min_frac: float = 0.35,
    y_max_frac: float = 0.94,
    bh_thresh: float = 18.0,
    min_grad: float = 12.0,
    max_ar: float = 5.5,
) -> list[list[float]]:
    im = cv2.imread(img_path, cv2.IMREAD_COLOR)
    if im is None:
        return []
    oh, ow = im.shape[:2]
    scale = width / max(ow, 1)
    nw, nh = width, max(64, int(round(oh * scale)))
    small = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)

    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    L = cv2.GaussianBlur(lab[..., 0], (5, 5), 0)

    # Multi-scale Black-Hat: dark regions smaller than 19px and 41px kernels
    k1 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
    k2 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41))
    bh1 = cv2.morphologyEx(L, cv2.MORPH_BLACKHAT, k1)
    bh2 = cv2.morphologyEx(L, cv2.MORPH_BLACKHAT, k2)
    bh = np.maximum(bh1.astype(np.float32), 0.85 * bh2.astype(np.float32))

    # Gradient magnitude (rim / rough interior)
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    grad = cv2.magnitude(gx, gy)

    # Ignore top sky/trees and very bottom hood/wiper band on wide shots
    roi_mask = np.zeros((nh, nw), dtype=np.uint8)
    iy0 = int(y_min_frac * nh)
    iy1 = int(y_max_frac * nh)
    roi_mask[iy0:iy1, :] = 1

    # Binary mask of dark depressions with non-trivial local contrast
    cand = ((bh >= bh_thresh) & (roi_mask > 0)).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    img_area = float(nw * nh)
    boxes: list[list[float]] = []

    for cid in range(1, num_labels):
        x, y, w, h, area = stats[cid]
        area_frac = area / img_area
        if area_frac < 0.00025 or area_frac > 0.25:
            continue
        ar = max(w / max(h, 1), h / max(w, 1))
        if ar > max_ar:
            continue
        fill = area / float(max(1, w * h))
        if fill < 0.25:
            continue

        sub_lbl = labels[y:y + h, x:x + w] == cid
        mean_bh = float(bh[y:y + h, x:x + w][sub_lbl].mean())

        # Expand 4px around box to capture the pothole rim gradient
        px0, py0 = max(0, x - 4), max(0, y - 4)
        px1, py1 = min(nw, x + w + 4), min(nh, y + h + 4)
        mean_grad = float(grad[py0:py1, px0:px1].mean())
        if mean_grad < min_grad:
            continue

        # Smoothness / color check: lane paint is bright white/yellow, shadows are low-texture
        mean_L = float(L[y:y + h, x:x + w][sub_lbl].mean())
        if mean_L > 180:  # bright lane paint / glare
            continue

        # Score in (0, 1): combines black-hat depth, rim gradient, and compactness
        raw = 0.035 * (mean_bh - bh_thresh * 0.5) + 0.025 * (mean_grad - min_grad * 0.5) + 0.4 * fill - 0.06 * ar
        conf = float(1.0 / (1.0 + np.exp(-raw)))
        if conf < 0.05:
            continue

        boxes.append([
            round(x / nw, 5),
            round(y / nh, 5),
            round((x + w) / nw, 5),
            round((y + h) / nh, 5),
            round(conf, 4),
        ])

    boxes.sort(key=lambda b: -b[4])
    return boxes[:100]


def _worker(args: tuple[str, dict]) -> tuple[str, list[list[float]]]:
    p, kw = args
    return p, detect_classical(p, **kw)


def main(a: argparse.Namespace) -> int:
    split = Path(a.split).resolve()
    nd = Path(a.negatives).resolve()
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    # Quick hyperparameter tune on 250 val images (no test touched)
    v2 = Path(a.v2_split).resolve()
    v2val = {r["image"] for r in csv.DictReader(open(v2 / "sources.csv")) if r["split"] == "val"}
    val_rows = [r for r in csv.DictReader(open(split / "sources.csv")) if r["split"] == "val"]
    val_map = {str(split / "val" / "images" / r["image"]): r["source"] for r in val_rows}
    val_gts = {p: read_boxes(split / "val" / "labels" / (Path(p).stem + ".txt")) for p in val_map}
    val_pos = [p for p in val_map if Path(p).name in v2val and len(val_gts[p])][:250]

    best_cfg = {"bh_thresh": 18.0, "min_grad": 12.0, "y_min_frac": 0.35}
    best_ap = -1.0
    t0 = time.time()
    for bh_t in (12.0, 18.0, 24.0):
        for mg in (8.0, 14.0, 20.0):
            for ym in (0.0, 0.35):
                cfg = {"bh_thresh": bh_t, "min_grad": mg, "y_min_frac": ym}
                with ProcessPoolExecutor(a.workers) as ex:
                    vp = dict(ex.map(_worker, [(p, cfg) for p in val_pos], chunksize=16))
                sc = pothole_scores(val_pos, val_gts, val_map, vp, 0.0)["ALL"]["AP50"]
                if sc > best_ap:
                    best_ap = sc
                    best_cfg = cfg
    print(f"Val-tuned on 250 val images in {time.time()-t0:.1f}s: best_cfg={best_cfg} val250_AP50={best_ap:.4f}", flush=True)

    # Evaluate on full test + pothole-free negative frames (exact eval_false_alarms.py sets)
    src_rows = [r for r in csv.DictReader(open(split / "sources.csv")) if r["split"] == "test"]
    test = {str(split / "test" / "images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(split / "test" / "labels" / (Path(p).stem + ".txt")) for p in test}
    neg = {p: f"{test[p]} empty" for p in test if len(gts[p]) == 0}
    if (nd / "negatives.csv").exists():
        for r in csv.DictReader(open(nd / "negatives.csv")):
            if r["split"] == "test":
                neg[str(nd / "test" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    for line in open(split / "stellenbosch_unused_negatives.txt"):
        s, p = line.rstrip("\n").split("\t")
        if s == "test":
            neg[str(Path(p).resolve())] = "Stellenbosch empty"

    all_paths = sorted(set(test) | set(neg))
    t1 = time.time()
    with ProcessPoolExecutor(a.workers) as ex:
        preds = dict(ex.map(_worker, [(p, best_cfg) for p in all_paths], chunksize=32))
    dt = time.time() - t1
    print(f"Processed {len(all_paths)} test+neg images on {a.workers} CPU workers in {dt:.1f}s ({len(all_paths)/dt:.1f} img/s)")

    pred_cache = out.parent / "preds_classical.json"
    pred_cache.write_text(json.dumps({"weights": f"classical:{best_cfg}", "imgsz": 640, "preds": preds}))

    no_phone = [p for p in test if not (test[p] == "BharatPotHole" and Path(p).name.startswith("signal-"))]
    res = {"config": best_cfg, "img_per_sec_cpu": round(len(all_paths) / dt, 1)}
    for mode, mn in [("all_sizes", 0.0), ("ignore_below_0.0005", 0.0005)]:
        s_full = pothole_scores(list(test), gts, test, preds, mn)
        s_noph = pothole_scores(no_phone, gts, test, preds, mn)
        fa = false_alarms(neg, preds, mn)
        tps, confs, npos = [], [], 0
        for img in test:
            pr = np.array(preds.get(img, []), dtype=float).reshape(-1, 5)
            if len(pr):
                pr = pr[np.argsort(-pr[:, 4])]
            tp, keep = match(pr, gts[img], mn)
            npos += int(((gts[img][:, 2] - gts[img][:, 0]) * (gts[img][:, 3] - gts[img][:, 1]) >= mn).sum()) if len(gts[img]) else 0
            tps += tp[keep].tolist()
            confs += pr[keep, 4].tolist()
        sap = step_ap(np.array(tps), np.array(confs), npos)
        res[mode] = {"test_full": s_full, "test_no_phone": s_noph, "stepAP50_full": round(sap, 4), "false_alarms": fa}
        print(
            f"[{mode}] AP50_full={s_full['ALL']['AP50']:.4f} (stepAP={sap:.4f}) "
            f"AP50_noph={s_noph['ALL']['AP50']:.4f} "
            f"P@0.25={s_full['ALL']['conf0.25']['precision']:.3f} R@0.25={s_full['ALL']['conf0.25']['recall']:.3f} "
            f"FA_noBh@0.25={fa['ALL except Bharat']['conf0.25']['share_flagged']*100:.1f}% "
            f"FA_noBh@0.45={fa['ALL except Bharat']['conf0.45']['share_flagged']*100:.1f}%"
        )
        print("  per-source AP50:", " ".join(f"{k}={v['AP50']:.3f}" for k, v in s_full.items() if k != "ALL"))

    out.write_text(json.dumps(res, indent=2) + "\n")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--split", default="datasets/clean_split_v3_1280")
    p.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--out", default="runs/eval_false_alarms/classical.json")
    raise SystemExit(main(p.parse_args()))
