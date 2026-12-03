#!/usr/bin/env python3
"""Score pothole models on the pothole test set AND on pothole-free road.

For every ``--model name=weights.pt`` this predicts once (conf 0.001, iou 0.7,
max 300 boxes) on the test images of ``--split`` plus the pothole-free test
frames, caches the boxes in ``<out dir>/preds_<name>.json``, and reports:

1. Pothole test: AP50 (COCO 101-point, greedy IoU>=0.5 matching by confidence;
   the same scorer for every model) and precision / recall at fixed confidence
   thresholds, pooled and per source, on
   * ``v2_common``: the clean_split_v2 test images still in the split
     (test_v2_common.txt), the set clean_v2's earlier scores are comparable to,
   * ``full``: the split's whole test set.
2. False alarms: the share of pothole-free test frames with at least one box
   at or above each threshold, and false boxes per frame, per source and kind.
   Pothole-free frames = the split's test images with empty labels (South
   Africa), the ``--negatives`` test images (scripts/add_negatives.py:
   BharatPotHole empty frames; RDD road with only cracks, markings or nothing)
   and the test entries of ``--neg-list`` (stellenbosch_unused_negatives.txt).
   None of them is in any training split. BharatPotHole's empty frames include
   real, unlabelled potholes (runs/data_audit, 2026-11-28), so a "false alarm"
   there may be a correct detection: use "ALL except Bharat" as the headline.

Every number is reported twice: with all potholes, and with potholes smaller
than ``--ignore-below`` of the image ignored (COCO-style: they count neither as
misses nor, when detected, as false alarms; unmatched boxes that small are
dropped too). Pothole scores are also given without BharatPotHole's phone
recordings (``--phone-prefix``), whose labels are unreliable until relabelled.
The full test set is always reported; the reduced views never replace it.

    .venv/bin/python scripts/eval_false_alarms.py \\
        --model clean_v2=runs/clean_v2-yolo26m/weights/best.pt \\
        --model ft_v3neg=runs/ft_v3neg-yolo26m/weights/best.pt \\
        --out runs/eval_false_alarms/results.json
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

THRESHOLDS = (0.25, 0.45)


def read_boxes(label: Path) -> np.ndarray:
    out = []
    if label.exists():
        for line in label.read_text().splitlines():
            v = line.split()
            if len(v) == 5:
                _, x, y, w, h = map(float, v)
                out.append([x - w / 2, y - h / 2, x + w / 2, y + h / 2])
    return np.array(out, dtype=float).reshape(-1, 4)


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ix = np.maximum(0, np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0]))
    iy = np.maximum(0, np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1]))
    inter = ix * iy
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-12)


def ap101(tp: np.ndarray, conf: np.ndarray, npos: int) -> float:
    if npos == 0:
        return float("nan")
    o = np.argsort(-conf)
    tp = tp[o]
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec, prec = ctp / npos, ctp / np.maximum(ctp + cfp, 1e-12)
    mrec = np.concatenate([[0], rec, [1]])
    mpre = np.flip(np.maximum.accumulate(np.flip(np.concatenate([[1], prec, [0]]))))
    x = np.linspace(0, 1, 101)
    return float(np.trapezoid(np.interp(x, mrec, mpre), x))


def area(b: np.ndarray) -> np.ndarray:
    return (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])


def match(pred: np.ndarray, gt: np.ndarray, min_area: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Greedy IoU>=0.5 matching of predictions (sorted by confidence, high first).

    Returns (tp, keep) per prediction. With min_area > 0, GT boxes smaller than
    min_area (fraction of the image) are "ignore" boxes, COCO style: a prediction
    matching only an ignore box is dropped, and so is an unmatched prediction
    smaller than min_area. Otherwise every prediction is kept."""
    tp, keep = np.zeros(len(pred)), np.ones(len(pred), bool)
    if not len(pred):
        return tp, keep
    ign = area(gt) < min_area if len(gt) else np.zeros(0, bool)
    m = iou(pred[:, :4], gt) if len(gt) else np.zeros((len(pred), 0))
    used = np.zeros(len(gt), bool)
    for i in range(len(pred)):
        j = np.where(~used & ~ign & (m[i] >= 0.5))[0]
        if len(j):
            used[j[np.argmax(m[i, j])]] = True
            tp[i] = 1
        elif min_area and ((ign & (m[i] >= 0.5)).any() or area(pred[i:i + 1, :4])[0] < min_area):
            keep[i] = False
    return tp, keep


def pothole_scores(names: list[str], gts: dict, src: dict, preds: dict, min_area: float = 0.0) -> dict:
    acc = defaultdict(lambda: {"tp": [], "conf": [], "npos": 0, "images": 0})
    for n in names:
        p = np.array(preds.get(n, []), dtype=float).reshape(-1, 5)
        p = p[np.argsort(-p[:, 4])]
        g = gts[n]
        tp, keep = match(p, g, min_area)
        npos = int((area(g) >= min_area).sum()) if len(g) else 0
        for key in ("ALL", src[n]):
            a = acc[key]
            a["npos"] += npos
            a["images"] += 1
            a["tp"] += tp[keep].tolist()
            a["conf"] += p[keep, 4].tolist()
    out = {}
    for key, a in sorted(acc.items(), key=lambda kv: (kv[0] != "ALL", kv[0])):
        tp, conf = np.array(a["tp"]), np.array(a["conf"])
        r = {"images": a["images"], "potholes": a["npos"], "AP50": round(ap101(tp, conf, a["npos"]), 4)}
        for t in THRESHOLDS:
            k = conf >= t
            found, flagged = int(tp[k].sum()), int(k.sum())
            r[f"conf{t}"] = {"found": found, "recall": round(found / max(a["npos"], 1), 4),
                             "precision": round(found / max(flagged, 1), 4), "false_boxes": flagged - found}
        out[key] = r
    return out


def false_alarms(neg: dict, preds: dict, min_area: float = 0.0) -> dict:
    groups = defaultdict(list)
    for n, g in neg.items():
        groups["ALL"].append(n)
        if not g.startswith("BharatPotHole"):
            groups["ALL except Bharat"].append(n)
        groups[g].append(n)
    out = {}
    for g, names in sorted(groups.items(), key=lambda kv: (kv[0] != "ALL", kv[0] != "ALL except Bharat", kv[0])):
        r = {"frames": len(names)}
        for t in THRESHOLDS:
            nb = [sum(1 for b in preds.get(n, []) if b[4] >= t and (b[2] - b[0]) * (b[3] - b[1]) >= min_area)
                  for n in names]
            r[f"conf{t}"] = {"frames_flagged": sum(1 for x in nb if x),
                             "share_flagged": round(sum(1 for x in nb if x) / len(names), 4),
                             "false_boxes_per_frame": round(sum(nb) / len(names), 3)}
        out[g] = r
    return out


def predict(weights: str, paths: list[Path], imgsz: int, device: str) -> dict:
    from ultralytics import YOLO

    m = YOLO(weights)
    res = {}
    for i in range(0, len(paths), 32):
        chunk = [str(p) for p in paths[i:i + 32]]
        for p, r in zip(chunk, m.predict(chunk, imgsz=imgsz, conf=0.001, iou=0.7, max_det=300,
                                         verbose=False, half=True, device=device, batch=16)):
            b = r.boxes
            res[p] = [[*map(float, xy), float(c)] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())]
    return res


def main(a: argparse.Namespace) -> int:
    split = Path(a.split).resolve()
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    src_rows = [r for r in csv.DictReader(open(split / "sources.csv")) if r["split"] == "test"]
    test = {str(split / "test" / "images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(split / "test" / "labels" / (Path(p).stem + ".txt")) for p in test}
    common = None
    if (split / a.subset).exists():
        common = [str(split / l.strip()[2:]) if l.startswith("./") else l.strip()
                  for l in open(split / a.subset) if l.strip()]
        missing = [p for p in common if p not in test]
        if missing:
            raise SystemExit(f"{len(missing)} {a.subset} images not in the test split, e.g. {missing[0]}")
    # pothole-free test frames: group = "<source> <kind>"
    neg = {p: f"{test[p]} empty" for p in test if len(gts[p]) == 0}
    nd = Path(a.negatives).resolve()
    if (nd / "negatives.csv").exists():
        for r in csv.DictReader(open(nd / "negatives.csv")):
            if r["split"] == "test":
                neg[str(nd / "test" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    if a.neg_list and Path(a.neg_list).exists():
        for line in open(a.neg_list):
            s, p = line.rstrip("\n").split("\t")
            if s == "test":
                neg[str(Path(p).resolve())] = "Stellenbosch empty"
    sets = {"test_full": list(test)}
    if common:
        sets = {"test_v2_common": common, **sets}
    if a.phone_prefix:  # BharatPotHole phone recordings: labels unreliable until relabelled (issue 3)
        sets["test_without_phone_recordings"] = [
            p for p in test if not (test[p] == "BharatPotHole" and Path(p).name.startswith(a.phone_prefix))]
    paths = sorted({Path(p) for p in list(test) + list(neg)})
    print(f"test images {len(test)} (v2_common {len(common) if common else 0}), "
          f"pothole-free test frames {len(neg)}, predicting on {len(paths)}", flush=True)

    results = {"split": str(split), "imgsz": a.imgsz, "thresholds": THRESHOLDS, "models": {}}
    for spec in a.model:
        name, weights = spec.split("=", 1)
        cache = out.parent / f"preds_{name}.json"
        if cache.exists() and json.loads(cache.read_text()).get("weights") == weights:
            preds = json.loads(cache.read_text())["preds"]
        else:
            print(f"predicting {name} ({weights})", flush=True)
            preds = predict(weights, paths, a.imgsz, a.device)
            cache.write_text(json.dumps({"weights": weights, "imgsz": a.imgsz, "preds": preds}))
        modes = {"all_sizes": 0.0}
        if a.ignore_below:
            modes[f"ignore_below_{a.ignore_below:g}"] = a.ignore_below
        r = {"weights": weights}
        for mode, mn in modes.items():
            r[mode] = {f"pothole_{k}": pothole_scores(v, gts, test, preds, mn) for k, v in sets.items()}
            r[mode]["false_alarms"] = false_alarms(neg, preds, mn)
        results["models"][name] = r
    results["sets"] = {k: len(v) for k, v in sets.items()}
    out.write_text(json.dumps(results, indent=2) + "\n")

    # summary table
    names = list(results["models"])
    def row(label, vals):
        print(f"{label:46s}" + "".join(f"{v:>14s}" for v in vals))
    first = results["models"][names[0]]
    for mode in [m for m in first if m != "weights"]:
        print(f"\n======== {mode} ========")
        row("", names)
        for setname in [k for k in first[mode] if k.startswith("pothole_")]:
            al = first[mode][setname]["ALL"]
            print(f"{setname} ({al['images']} images, {al['potholes']} potholes)")
            keys = first[mode][setname] if setname == "pothole_test_full" else ["ALL"]
            for key in keys:
                row(f"  AP50 {key}", [f"{results['models'][n][mode][setname].get(key, {}).get('AP50', float('nan')):.3f}"
                                      for n in names])
            for t in THRESHOLDS:
                row(f"  conf {t}: found / share real", [
                    f"{results['models'][n][mode][setname]['ALL'][f'conf{t}']['found']} / "
                    f"{results['models'][n][mode][setname]['ALL'][f'conf{t}']['precision']:.2f}" for n in names])
        print("pothole-free test frames flagged (at least one box)")
        for g in first[mode]["false_alarms"]:
            fr = first[mode]["false_alarms"][g]["frames"]
            for t in THRESHOLDS:
                row(f"  {g} ({fr}) conf {t}", [
                    f"{results['models'][n][mode]['false_alarms'][g][f'conf{t}']['share_flagged'] * 100:.1f}%"
                    for n in names])
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", action="append", required=True, help="name=weights.pt (repeatable)")
    p.add_argument("--split", default="datasets/clean_split_v3_1280")
    p.add_argument("--subset", default="test_v2_common.txt")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--device", default="0")
    p.add_argument("--out", default="runs/eval_false_alarms/results.json")
    p.add_argument("--ignore-below", type=float, default=0.0005,
                   help="also score with potholes smaller than this fraction of the image ignored "
                        "(the cutoff of scripts/ignore_small_boxes.py); 0 = off")
    p.add_argument("--phone-prefix", default="signal-",
                   help="also score without BharatPotHole images whose name starts with this; '' = off")
    raise SystemExit(main(p.parse_args()))
