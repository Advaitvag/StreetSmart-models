#!/usr/bin/env python3
"""Compare an INT8 .rknn detector (Rockchip simulator outputs from ``to_rknn.py --sim``) with
the FP32 ONNX model on the same letterboxed images. Run with the project ``.venv``.

    .venv/bin/python device/tools/check_int8.py \
        --onnx runs/device/models/detector_ms_budget_640x640.onnx \
        --sim runs/device/int8/detector_640x640_i8_normal.sim.npz \
        --set runs/device/calib/eval_640x640.csv --out runs/device/int8/check_640x640_i8_normal.json

Reports, for FP32 and INT8 decoded by the same device code: step AP50 against the val labels,
recall at 0.25 / 1 false box per image, and how far scores of the same boxes move. The images
are a 300-image sample of the selection val set, so this measures quantization loss, not
model quality. The simulator is meant to match the NPU but is not the NPU: repeat on the
board with ``device/tools/bench_board.py --dump`` once it arrives.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import decode_split  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)


def gt_boxes(orig: str, r: float, px: int, py: int, w0: int, h0: int) -> np.ndarray:
    p = Path(orig)
    lab = p.parent.parent / "labels" / (p.stem + ".txt")
    if not lab.exists():
        return np.zeros((0, 4), np.float32)
    rows = [list(map(float, l.split()[1:5])) for l in lab.read_text().splitlines() if l.strip()]
    if not rows:
        return np.zeros((0, 4), np.float32)
    a = np.array(rows, np.float32)
    cx, cy, bw, bh = a[:, 0] * w0, a[:, 1] * h0, a[:, 2] * w0, a[:, 3] * h0
    xyxy = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], 1)
    return xyxy * r + np.array([px, py, px, py], np.float32)


def score_dets(dets: list[np.ndarray], gts: list[np.ndarray]) -> dict:
    """Greedy matching at IoU 0.5 by descending score, step AP and recall at FP budgets."""
    npos = sum(len(g) for g in gts)
    allr = []
    for i, (d, g) in enumerate(zip(dets, gts)):
        used = np.zeros(len(g), bool)
        m = iou(d[:, :4], g)
        for j in np.argsort(-d[:, 4]):
            tp = 0
            if len(g):
                cand = np.where(~used & (m[j] >= 0.5))[0]
                if len(cand):
                    k = cand[m[j, cand].argmax()]
                    used[k] = True
                    tp = 1
            allr.append((d[j, 4], tp))
    allr.sort(key=lambda t: -t[0])
    tp = np.array([t for _, t in allr]); conf = np.array([c for c, _ in allr])
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec, prec = ctp / max(npos, 1), ctp / np.maximum(ctp + cfp, 1)
    mrec = np.concatenate([[0.0], rec]); mpre = np.concatenate([[0.0], prec])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    idx = np.where(mrec[1:] != mrec[:-1])[0]
    ap = float(np.sum((mrec[idx + 1] - mrec[idx]) * mpre[idx + 1]))
    out = {"step_ap50": round(ap, 4), "potholes": int(npos), "boxes": int(len(tp))}
    n_img = len(dets)
    for b in (0.25, 1.0):
        ok = cfp <= b * n_img
        out[f"recall_at_{b}_fp_per_img"] = round(float(rec[ok].max()) if ok.any() else 0.0, 4)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--sim", required=True)
    ap.add_argument("--set", required=True, help="CSV written by make_calib.py --set eval")
    ap.add_argument("--floor", type=float, default=0.005)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    model = Model(ROOT / a.onnx)
    strides = model.meta["strides"]
    sim = np.load(ROOT / a.sim)
    rows = list(csv.DictReader(open(ROOT / a.set)))
    sim_paths = [str(p) for p in sim["paths"]]
    n_out = len(model.out_names)
    d_fp, d_i8, gts, cos = [], [], [], [[] for _ in range(n_out)]
    dscore, n_fp_ge, n_lost = [], 0, 0
    for i, row in enumerate(rows):
        if row["lb"] != sim_paths[i]:
            raise SystemExit(f"row {i}: set and simulator lists differ")
        img = cv2.imread(row["lb"], cv2.IMREAD_COLOR)[:, :, ::-1]
        fo = model.run(img)
        so = [sim[f"{i}_{k}"].reshape(fo[k].shape) for k in range(n_out)]
        for k in range(n_out):
            x, y = fo[k].ravel(), so[k].ravel()
            cos[k].append(float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-12)))
        res = []
        for outs in (fo, so):
            b, s, _ = decode_split(outs, strides, a.floor)
            k = np.argsort(-s)[:300]
            res.append(np.concatenate([b[k], s[k, None]], 1) if len(k) else np.zeros((0, 5), np.float32))
        d_fp.append(res[0]); d_i8.append(res[1])
        gts.append(gt_boxes(row["original"], float(row["r"]), int(row["pad_x"]), int(row["pad_y"]),
                            int(row["orig_w"]), int(row["orig_h"])))
        f = res[0][res[0][:, 4] >= 0.05]
        if len(f):
            n_fp_ge += len(f)
            m = iou(f[:, :4], res[1][:, :4])
            for j in range(len(f)):
                if m.shape[1] and m[j].max() >= 0.7:
                    dscore.append(float(res[1][m[j].argmax(), 4] - f[j, 4]))
                else:
                    n_lost += 1
    ds = np.array(dscore)
    out = {
        "images": len(rows), "floor": a.floor,
        "fp32": score_dets(d_fp, gts), "int8_sim": score_dets(d_i8, gts),
        "output_cosine_mean": {n: round(float(np.mean(c)), 5) for n, c in zip(model.out_names, cos)},
        "output_cosine_min": {n: round(float(np.min(c)), 5) for n, c in zip(model.out_names, cos)},
        "fp32_boxes_ge_0.05": n_fp_ge,
        "of_those_no_int8_box_iou_ge_0.7": n_lost,
        "score_change_int8_minus_fp32": {"mean": round(float(ds.mean()), 4), "mean_abs": round(float(np.abs(ds).mean()), 4),
                                         "p5": round(float(np.percentile(ds, 5)), 4), "p95": round(float(np.percentile(ds, 95)), 4)}
        if len(ds) else None,
    }
    print(json.dumps(out, indent=2))
    o = ROOT / a.out
    o.parent.mkdir(parents=True, exist_ok=True)
    o.write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
