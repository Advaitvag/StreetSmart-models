#!/usr/bin/env python3
"""Evaluate Stage-1 YOLO + Stage-2 DualCropVerifier end-to-end on val and test.

Scores every Stage-1 candidate box with ``conf >= --min-stage1-conf`` (cached so
fusion weights and thresholds can be swept in milliseconds), selects the best
fusion ``alpha`` (``s1^alpha * s2^(1-alpha)``) on ``val`` (leak-free), and then
reports end-to-end ``AP50``, recall, precision, F2, and pothole-free false
alarms on both ``val`` and ``test`` alongside the Stage-1-only baseline.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sweep_thresholds import load_test_sets, load_val_sets, score_sweep  # noqa: E402
from train_stage2_verifier import DualCropVerifier, IMAGENET_MEAN, IMAGENET_STD, make_dual_crops  # noqa: E402


class InferenceCropDataset(Dataset):
    def __init__(self, items: list[tuple[str, int, list[float]]], crop_size: int = 224, draw_zoom_box: bool = False):
        self.items = items
        self.crop_size = crop_size
        self.draw_zoom_box = draw_zoom_box
        self._mean = np.array(IMAGENET_MEAN, dtype=np.float32).reshape(1, 1, 3)
        self._std = np.array(IMAGENET_STD, dtype=np.float32).reshape(1, 1, 3)

    def __len__(self) -> int:
        return len(self.items)

    def _norm(self, img: np.ndarray) -> torch.Tensor:
        x = (img.astype(np.float32) / 255.0 - self._mean) / self._std
        return torch.from_numpy(np.ascontiguousarray(x.transpose(2, 0, 1)))

    def __getitem__(self, idx: int):
        img_path, _, box = self.items[idx]
        im = cv2.imread(img_path, cv2.IMREAD_COLOR)
        if im is None:
            raise RuntimeError(f"cannot read {img_path}")
        im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
        zoom, wide, geom = make_dual_crops(im, box, crop_size=self.crop_size, jitter=0.0, draw_zoom_box=self.draw_zoom_box)
        return self._norm(zoom), self._norm(wide), torch.from_numpy(geom)


@torch.no_grad()
def score_predictions(
    preds: dict[str, list],
    paths: list[str],
    ckpt_path: Path,
    min_s1_conf: float,
    batch_size: int = 64,
    workers: int = 4,
) -> dict[str, list[list[float]]]:
    """Return {img_path: [[x1, y1, x2, y2, s1_conf, s2_prob], ...]} for boxes >= min_s1_conf."""
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    model = DualCropVerifier(
        ckpt["backbone"],
        pretrained=False,
        pool_patches=bool(ckpt.get("pool_patches", False)),
        head_dim=int(ckpt.get("head_dim", 256)),
    ).to(dev).eval()
    model.load_state_dict(ckpt["model"])
    crop_size = int(ckpt.get("crop_size", 224))
    draw_zoom_box = bool(ckpt.get("draw_zoom_box", False))

    flat: list[tuple[str, int, list[float]]] = []
    for p in paths:
        for idx, b in enumerate(preds.get(p, [])):
            if float(b[4]) >= min_s1_conf:
                flat.append((p, idx, [float(v) for v in b]))

    ds = InferenceCropDataset(flat, crop_size=crop_size, draw_zoom_box=draw_zoom_box)
    loader = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=workers, pin_memory=True)
    scores: list[float] = []
    for zoom, wide, geom in loader:
        zoom = zoom.to(dev, non_blocking=True)
        wide = wide.to(dev, non_blocking=True)
        geom = geom.to(dev, non_blocking=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            logits = model(zoom, wide, geom)
        scores.extend(logits.float().sigmoid().cpu().tolist())

    out: dict[str, list[list[float]]] = {p: [] for p in paths}
    for (p, _, box), s2 in zip(flat, scores):
        out[p].append([box[0], box[1], box[2], box[3], box[4], float(s2)])
    return out


def fuse_scores(raw: dict[str, list[list[float]]], alpha: float, min_s2: float = 0.0) -> dict[str, list[list[float]]]:
    fused: dict[str, list[list[float]]] = {}
    for p, boxes in raw.items():
        kept = []
        for x1, y1, x2, y2, s1, s2 in boxes:
            if s2 < min_s2:
                continue
            sc = (max(s1, 1e-6) ** alpha) * (max(s2, 1e-6) ** (1.0 - alpha))
            kept.append([x1, y1, x2, y2, float(sc)])
        fused[p] = kept
    return fused


def print_block(title: str, res: dict, thresholds: list[float]) -> None:
    print(f"  [{title}] AP50={res['AP50']:.4f} ({res['images']} pos, {res['potholes']} potholes, {res['neg_frames_non_bharat']} neg)")
    print(f"    {'conf':>6s}  {'found':>6s}  {'Recall':>7s}  {'Prec':>7s}  {'F2':>7s}  {'posFP':>6s}  {'negFlag%':>8s}  {'negBox/fr':>9s}")
    for t in thresholds:
        r = res["thresholds"][f"{t:g}"]
        print(
            f"    {t:6.2f}  {r['found']:6d}  {r['recall']:7.4f}  {r['precision']:7.4f}  "
            f"{r['F2']:7.4f}  {r['pos_false_boxes']:6d}  {r['neg_flagged_share']*100:7.1f}%  "
            f"{r['neg_boxes_per_frame']:9.3f}"
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage1-preds", required=True, help="Stage-1 test+neg prediction cache JSON")
    ap.add_argument("--stage1-val-preds", required=True, help="Stage-1 val prediction cache JSON")
    ap.add_argument("--stage2-ckpt", required=True, help="Trained Stage-2 verifier checkpoint (.pt)")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    ap.add_argument("--min-s1-conf", type=float, default=0.05)
    ap.add_argument("--ignore-below", type=float, default=0.0005)
    ap.add_argument("--thresholds", default="0.05,0.10,0.15,0.25,0.35,0.45")
    ap.add_argument("--alphas", default="0.0,0.2,0.35,0.5,0.65")
    ap.add_argument("--out", default="runs/stage2_convnext_s/end_to_end_eval.json")
    args = ap.parse_args()

    v3, v2, nd, neg_list = (
        Path(args.v3_split).resolve(),
        Path(args.v2_split).resolve(),
        Path(args.negatives).resolve(),
        Path(args.neg_list).resolve(),
    )
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    thresholds = [float(x) for x in args.thresholds.split(",") if x.strip()]
    alphas = [float(x) for x in args.alphas.split(",") if x.strip()]

    val_pos, _, val_gts, val_neg = load_val_sets(v3, v2, nd)
    val_paths = sorted(set(val_pos) | set(val_neg))
    test_pos, _, test_gts, test_neg = load_test_sets(v3, nd, neg_list)
    test_paths = sorted(set(test_pos) | set(test_neg))

    s1_val_preds = json.loads(Path(args.stage1_val_preds).read_text())["preds"]
    s1_test_preds = json.loads(Path(args.stage1_preds).read_text())["preds"]

    val_cache = out_path.parent / f"{out_path.stem}_scored_val.json"
    if val_cache.exists():
        raw_val = json.loads(val_cache.read_text())
    else:
        print(f"Scoring Stage-2 on val ({len(val_paths)} images, s1>={args.min_s1_conf})...", flush=True)
        raw_val = score_predictions(s1_val_preds, val_paths, Path(args.stage2_ckpt), args.min_s1_conf)
        val_cache.write_text(json.dumps(raw_val))

    test_cache = out_path.parent / f"{out_path.stem}_scored_test.json"
    if test_cache.exists():
        raw_test = json.loads(test_cache.read_text())
    else:
        print(f"Scoring Stage-2 on test ({len(test_paths)} images, s1>={args.min_s1_conf})...", flush=True)
        raw_test = score_predictions(s1_test_preds, test_paths, Path(args.stage2_ckpt), args.min_s1_conf)
        test_cache.write_text(json.dumps(raw_test))

    # Select best alpha on VAL AP50 (all_sizes)
    best_alpha, best_val_ap50 = alphas[0], -1.0
    val_alpha_summary = {}
    for a in alphas:
        fused_val = fuse_scores(raw_val, a)
        r = score_sweep(val_pos, val_gts, val_neg, fused_val, thresholds, 0.0, 2.0)
        val_alpha_summary[f"{a:g}"] = r["AP50"]
        if r["AP50"] > best_val_ap50:
            best_val_ap50 = r["AP50"]
            best_alpha = a
    print(f"\nVal AP50 by fusion alpha (s1^a * s2^(1-a)): {val_alpha_summary} -> selected alpha={best_alpha:g}")

    # Filter Stage-1 baseline to the exact same >= min_s1_conf candidates for fair comparison
    s1_val_cut = {p: [b for b in s1_val_preds.get(p, []) if b[4] >= args.min_s1_conf] for p in val_paths}
    s1_test_cut = {p: [b for b in s1_test_preds.get(p, []) if b[4] >= args.min_s1_conf] for p in test_paths}
    s2_val_fused = fuse_scores(raw_val, best_alpha)
    s2_test_fused = fuse_scores(raw_test, best_alpha)
    s2_val_pure = fuse_scores(raw_val, 0.0)
    s2_test_pure = fuse_scores(raw_test, 0.0)

    report: dict = {
        "stage1_preds": args.stage1_preds,
        "stage2_ckpt": args.stage2_ckpt,
        "min_s1_conf": args.min_s1_conf,
        "selected_alpha": best_alpha,
        "val_ap50_by_alpha": val_alpha_summary,
        "val": {},
        "test": {},
    }

    for split_name, pos, gts, neg, s1_p, s2_p, s2_pure in (
        ("val", val_pos, val_gts, val_neg, s1_val_cut, s2_val_fused, s2_val_pure),
        ("test", test_pos, test_gts, test_neg, s1_test_cut, s2_test_fused, s2_test_pure),
    ):
        for mode_name, mn in (("all_sizes", 0.0), (f"ignore_below_{args.ignore_below:g}", args.ignore_below)):
            print(f"\n================ {split_name.upper()} | {mode_name} ================")
            r1 = score_sweep(pos, gts, neg, s1_p, thresholds, mn, 2.0)
            r2_pure = score_sweep(pos, gts, neg, s2_pure, thresholds, mn, 2.0)
            r2_fused = score_sweep(pos, gts, neg, s2_p, thresholds, mn, 2.0)
            print_block(f"Stage-1 only (conf>={args.min_s1_conf})", r1, thresholds)
            print_block("Stage-1 + Stage-2 (pure p2, alpha=0)", r2_pure, thresholds)
            print_block(f"Stage-1 + Stage-2 (fused alpha={best_alpha:g})", r2_fused, thresholds)
            report[split_name][mode_name] = {
                "stage1_only": r1,
                "stage2_pure": r2_pure,
                "stage2_fused": r2_fused,
            }

    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n-> saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
