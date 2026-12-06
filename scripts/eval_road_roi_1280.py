#!/usr/bin/env python3
"""Evaluate 1280px inference and Road-Band ROI tiling (+ Stage-2 verifier).

Modes:
  * ``full_1280``: Run a model directly at ``imgsz=1280`` on full images.
  * ``road_roi_tiles``: Run full-frame pass at ``imgsz`` PLUS 2 overlapping
    crops across the lower road band (``y in [y_min, y_max]``, left ``[0, 0.60]``
    and right ``[0.40, 1.00]``) mapped back to normalized full-frame coords and
    merged with torchvision NMS, giving ~1.7x effective road resolution using a
    standard square model.
  * ``road_roi_band``: Run full-frame pass at ``imgsz`` PLUS a single wide
    road-band crop (``y in [y_min, y_max], x in [0, 1]``) at ``imgsz=1280``
    (rectangular letterbox), merged with NMS.

Caches raw predictions per mode so Stage-2 scoring and threshold sweeps are fast.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
from torchvision.ops import nms

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_stage2_pipeline import fuse_scores, print_block, score_predictions  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets, score_sweep  # noqa: E402


def merge_nms(boxes: list[list[float]], iou_thr: float = 0.65, max_det: int = 300) -> list[list[float]]:
    if not boxes:
        return []
    arr = np.array(boxes, dtype=np.float32)
    t_b = torch.from_numpy(arr[:, :4])
    t_s = torch.from_numpy(arr[:, 4])
    keep = nms(t_b, t_s, iou_thr)[:max_det].numpy()
    return arr[keep].tolist()


def predict_full(weights: str, paths: list[Path], imgsz: int, device: str, conf: float = 0.001) -> dict[str, list]:
    from ultralytics import YOLO

    model = YOLO(weights)
    bs = 4 if imgsz >= 1280 else 16
    chunk_sz = 16 if imgsz >= 1280 else 32
    res: dict[str, list] = {}
    for i in range(0, len(paths), chunk_sz):
        chunk = [str(p) for p in paths[i : i + chunk_sz]]
        outs = model.predict(
            chunk,
            imgsz=imgsz,
            conf=conf,
            iou=0.7,
            max_det=300,
            verbose=False,
            half=True,
            device=device,
            batch=bs,
        )
        for p, r in zip(chunk, outs):
            b = r.boxes
            res[p] = [[*map(float, xy), float(c)] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())]
    return res


def predict_road_roi_tiles(
    weights: str,
    paths: list[Path],
    imgsz: int,
    device: str,
    y_min: float = 0.28,
    y_max: float = 0.96,
    conf: float = 0.001,
    roi_conf: float = 0.005,
) -> dict[str, list]:
    """Full-frame pass + 2 overlapping road-band tiles (left & right)."""
    from ultralytics import YOLO

    model = YOLO(weights)
    tiles_norm = [
        (0.0, 0.0, 1.0, 1.0, conf),
        (0.0, y_min, 0.60, y_max, roi_conf),
        (0.40, y_min, 1.0, y_max, roi_conf),
    ]
    res: dict[str, list] = {}
    for i in range(0, len(paths), 16):
        chunk = paths[i : i + 16]
        crops, meta = [], []
        for p in chunk:
            im = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if im is None:
                res[str(p)] = []
                continue
            h, w = im.shape[:2]
            for idx_t, (tx1, ty1, tx2, ty2, _) in enumerate(tiles_norm):
                px1, py1 = int(round(tx1 * w)), int(round(ty1 * h))
                px2, py2 = int(round(tx2 * w)), int(round(ty2 * h))
                crops.append(im[py1:py2, px1:px2])
                meta.append((str(p), idx_t, tx1, ty1, tx2 - tx1, ty2 - ty1))
        if not crops:
            continue
        outs = model.predict(
            crops,
            imgsz=imgsz,
            conf=conf,
            iou=0.7,
            max_det=150,
            verbose=False,
            half=True,
            device=device,
            batch=16,
        )
        per_img: dict[str, list[list[float]]] = {str(p): [] for p in chunk}
        for (p_str, idx_t, ox, oy, tw, th), r in zip(meta, outs):
            b = r.boxes
            min_c = tiles_norm[idx_t][4]
            for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist()):
                if c < min_c:
                    continue
                x1, y1, x2, y2 = xy
                # Drop boxes clipped hard on the inner vertical seam (unless close to edge)
                gx1 = ox + x1 * tw
                gy1 = oy + y1 * th
                gx2 = ox + x2 * tw
                gy2 = oy + y2 * th
                per_img[p_str].append([float(gx1), float(gy1), float(gx2), float(gy2), float(c)])
        for p_str, bx in per_img.items():
            res[p_str] = merge_nms(bx, iou_thr=0.65, max_det=300)
        if (i // 16) % 25 == 0 or i + 16 >= len(paths):
            print(f"  [road_roi_tiles] {min(i + 16, len(paths))}/{len(paths)}", flush=True)
    return res


def predict_road_roi_band(
    weights: str,
    paths: list[Path],
    full_imgsz: int,
    band_imgsz: int,
    device: str,
    y_min: float = 0.25,
    y_max: float = 0.97,
    conf: float = 0.001,
) -> dict[str, list]:
    """Full-frame pass + single high-res rectangular road-band pass."""
    from ultralytics import YOLO

    model = YOLO(weights)
    res: dict[str, list] = {str(p): [] for p in paths}
    # Pass 1: full frame
    full_preds = predict_full(weights, paths, full_imgsz, device, conf=conf)
    for p, bx in full_preds.items():
        res[p].extend(bx)

    # Pass 2: road-band crop at band_imgsz
    bs = 4 if band_imgsz >= 1280 else 8
    for i in range(0, len(paths), 16):
        chunk = paths[i : i + 16]
        crops, meta = [], []
        for p in chunk:
            im = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if im is None:
                continue
            h, w = im.shape[:2]
            py1, py2 = int(round(y_min * h)), int(round(y_max * h))
            crops.append(im[py1:py2, :])
            meta.append((str(p), y_min, y_max - y_min))
        outs = model.predict(
            crops,
            imgsz=band_imgsz,
            conf=conf,
            iou=0.7,
            max_det=200,
            verbose=False,
            half=True,
            device=device,
            batch=bs,
        )
        for (p_str, oy, th), r in zip(meta, outs):
            b = r.boxes
            for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist()):
                x1, y1, x2, y2 = xy
                res[p_str].append([float(x1), float(oy + y1 * th), float(x2), float(oy + y2 * th), float(c)])
        for p in chunk:
            res[str(p)] = merge_nms(res[str(p)], iou_thr=0.65, max_det=300)
        if (i // 16) % 25 == 0 or i + 16 >= len(paths):
            print(f"  [road_roi_band] {min(i + 16, len(paths))}/{len(paths)}", flush=True)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--preds-name", default=None, help="Optional cache name for Stage-1 preds_<preds-name>_<split>.json")
    ap.add_argument("--weights", required=True)
    ap.add_argument("--mode", choices=("full_1280", "road_roi_tiles", "road_roi_band"), required=True)
    ap.add_argument("--split-eval", choices=("val", "test", "both"), default="both")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--band-imgsz", type=int, default=1280)
    ap.add_argument("--y-min", type=float, default=0.28)
    ap.add_argument("--y-max", type=float, default=0.96)
    ap.add_argument("--stage2-ckpt", default=None)
    ap.add_argument("--min-s1-conf", type=float, default=0.01)
    ap.add_argument("--alpha", type=float, default=0.65)
    ap.add_argument("--device", default="0")
    ap.add_argument("--out-dir", default="runs/road_roi_1280_eval")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    v3, v2, nd, neg_list = (
        Path(args.v3_split).resolve(),
        Path(args.v2_split).resolve(),
        Path(args.negatives).resolve(),
        Path(args.neg_list).resolve(),
    )

    thresholds = [0.01, 0.03, 0.05, 0.10, 0.15, 0.25, 0.35]
    splits_to_run = ("val", "test") if args.split_eval == "both" else (args.split_eval,)
    report: dict = {"name": args.name, "weights": args.weights, "mode": args.mode, "splits": {}}

    for sp in splits_to_run:
        if sp == "val":
            pos_all, src_map, gts, neg = load_val_sets(v3, v2, nd)
        else:
            pos_all, src_map, gts, neg = load_test_sets(v3, nd, neg_list)
        paths = sorted({Path(p) for p in pos_all + list(neg)})
        preds_key = args.preds_name or args.name
        cache = out_dir / f"preds_{preds_key}_{sp}.json"
        if cache.exists():
            preds = json.loads(cache.read_text())["preds"]
            print(f"[cache hit] {cache}")
        else:
            print(f"[{args.name} | {args.mode} | {sp}] predicting on {len(paths)} images...", flush=True)
            if args.mode == "full_1280":
                preds = predict_full(args.weights, paths, 1280, args.device)
            elif args.mode == "road_roi_tiles":
                preds = predict_road_roi_tiles(
                    args.weights, paths, args.imgsz, args.device, y_min=args.y_min, y_max=args.y_max
                )
            else:
                preds = predict_road_roi_band(
                    args.weights, paths, args.imgsz, args.band_imgsz, args.device, y_min=args.y_min, y_max=args.y_max
                )
            cache.write_text(json.dumps({"weights": args.weights, "mode": args.mode, "preds": preds}))

        pos_nb = [p for p in pos_all if src_map[p] != "BharatPotHole"]
        sp_out = {}
        for view_name, pos_list in (("all_sources", pos_all), ("non_bharat", pos_nb)):
            for sz_name, mn in (("all_sizes", 0.0), ("ignore_below_0.0005", 0.0005)):
                key = f"{view_name}__{sz_name}"
                s1_cut = {p: [b for b in preds.get(p, []) if b[4] >= args.min_s1_conf] for p in set(pos_list) | set(neg)}
                r1 = score_sweep(pos_list, gts, neg, s1_cut, thresholds, mn, 2.0)
                print(f"\n================ {sp.upper()} | {args.name} | {key} ================")
                print_block(f"Stage-1 {args.mode} (>={args.min_s1_conf})", r1, thresholds)
                sp_out[key] = {"stage1": r1}

        if args.stage2_ckpt:
            s2_cache = out_dir / f"s2_{args.name}_{sp}.json"
            all_str_paths = [str(p) for p in paths]
            if s2_cache.exists():
                raw_s2 = json.loads(s2_cache.read_text())
            else:
                print(f"Scoring Stage-2 ({args.stage2_ckpt}) on {sp}...", flush=True)
                raw_s2 = score_predictions(preds, all_str_paths, Path(args.stage2_ckpt), args.min_s1_conf)
                s2_cache.write_text(json.dumps(raw_s2))
            fused = fuse_scores(raw_s2, args.alpha)
            for view_name, pos_list in (("all_sources", pos_all), ("non_bharat", pos_nb)):
                for sz_name, mn in (("all_sizes", 0.0), ("ignore_below_0.0005", 0.0005)):
                    key = f"{view_name}__{sz_name}"
                    r2 = score_sweep(pos_list, gts, neg, fused, thresholds, mn, 2.0)
                    print(f"\n  --- + Stage-2 (fused a={args.alpha:g}) | {sp} | {key} ---")
                    print_block("Stage-1 + Stage-2", r2, thresholds)
                    sp_out[key]["stage1_plus_stage2"] = r2

        report["splits"][sp] = sp_out

    out_json = out_dir / f"report_{args.name}.json"
    out_json.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n-> saved {out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
