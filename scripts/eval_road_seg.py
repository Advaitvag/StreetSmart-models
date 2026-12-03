#!/usr/bin/env python3
"""Check whether Cityscapes road segmentation improves pothole detection accuracy.

Runs SegFormer-B0 (Cityscapes: class 0 = road) over the cached test +
pothole-free evaluation images of ``scripts/eval_false_alarms.py`` and compares
unfiltered vs road-masked predictions on AP50 (both COCO step AP and ap101),
recall/precision at conf 0.25 / 0.45, and false alarms on pothole-free frames.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoImageProcessor, SegformerForSemanticSegmentation

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import THRESHOLDS, false_alarms, match, pothole_scores, read_boxes  # noqa: E402


def step_ap(tp: np.ndarray, conf: np.ndarray, npos: int) -> float:
    """True step-function AP (no interpolation beyond max recall)."""
    if npos == 0 or len(tp) == 0:
        return 0.0 if npos else float("nan")
    o = np.argsort(-conf)
    tp = tp[o]
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    rec, prec = ctp / npos, ctp / np.maximum(ctp + cfp, 1e-12)
    mrec = np.concatenate([[0.0], rec])
    mpre = np.concatenate([[0.0], prec])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    idx = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[idx + 1] - mrec[idx]) * mpre[idx + 1]))


@torch.no_grad()
def compute_road_masks(paths: list[str], out_npz: Path, batch_size: int = 16, size: int = 512) -> dict[str, np.ndarray]:
    if out_npz.exists():
        data = np.load(out_npz)
        if len(data.files) == len(paths):
            print(f"Loaded cached road masks from {out_npz} ({len(paths)} images)")
            return {k: data[k] for k in data.files}

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    model_id = "nvidia/segformer-b0-finetuned-cityscapes-1024-1024"
    proc = AutoImageProcessor.from_pretrained(model_id)
    seg = SegformerForSemanticSegmentation.from_pretrained(model_id).cuda().eval()

    mean = torch.tensor(proc.image_mean, device="cuda").view(1, 3, 1, 1)
    std = torch.tensor(proc.image_std, device="cuda").view(1, 3, 1, 1)

    masks: dict[str, np.ndarray] = {}
    mask_h = mask_w = 128
    for i0 in range(0, len(paths), batch_size):
        chunk = paths[i0:i0 + batch_size]
        ims = []
        for p in chunk:
            im = cv2.imread(p, cv2.IMREAD_COLOR)
            if im is None:
                raise RuntimeError(f"cannot read {p}")
            im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
            im = cv2.resize(im, (size, size), interpolation=cv2.INTER_LINEAR)
            ims.append(im)
        x = torch.from_numpy(np.stack(ims)).permute(0, 3, 1, 2).to("cuda", dtype=torch.float32) / 255.0
        x = (x - mean) / std
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            logits = seg(pixel_values=x).logits  # (B, 19, H/4, W/4)
        pred = logits.argmax(dim=1)  # (B, 128, 128)
        road = (pred == 0).to(torch.uint8).cpu().numpy()
        for p, r in zip(chunk, road):
            masks[p] = r
        if (i0 // batch_size) % 25 == 0:
            print(f"  road seg: {min(i0 + batch_size, len(paths))}/{len(paths)}", flush=True)

    np.savez_compressed(out_npz, **masks)
    print(f"Saved {len(masks)} road masks ({mask_h}x{mask_w}) -> {out_npz}")
    return masks


def box_road_stats(box: list[float], road_mask: np.ndarray, road_dil: np.ndarray) -> tuple[float, float, bool]:
    """Return (road_frac, dilated_road_frac, bottom_center_on_dilated_road)."""
    h, w = road_mask.shape
    x1, y1, x2, y2 = box[:4]
    ix1 = max(0, min(w - 1, int(np.floor(x1 * w))))
    ix2 = max(ix1 + 1, min(w, int(np.ceil(x2 * w))))
    iy1 = max(0, min(h - 1, int(np.floor(y1 * h))))
    iy2 = max(iy1 + 1, min(h, int(np.ceil(y2 * h))))
    rf = float(road_mask[iy1:iy2, ix1:ix2].mean())
    df = float(road_dil[iy1:iy2, ix1:ix2].mean())
    bcx = max(0, min(w - 1, int(((x1 + x2) * 0.5) * w)))
    bcy = max(0, min(h - 1, int(y2 * h) - 1))
    on_bc = bool(road_dil[bcy, bcx])
    return rf, df, on_bc


def filter_preds(preds: dict[str, list], masks: dict[str, np.ndarray], mode: str) -> dict[str, list]:
    if mode == "baseline":
        return preds
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))  # ~2.7% of 128px mask
    dil_cache: dict[str, np.ndarray] = {}
    out: dict[str, list] = {}
    for p, boxes in preds.items():
        rm = masks.get(p)
        if rm is None:
            out[p] = boxes
            continue
        img_road_frac = float(rm.mean())
        # Skip filtering on close-ups / shots where SegFormer sees essentially no road (<3% of frame)
        if img_road_frac < 0.03:
            out[p] = boxes
            continue
        rd = dil_cache.get(p)
        if rd is None:
            rd = cv2.dilate(rm, ker)
            dil_cache[p] = rd
        kept = []
        for b in boxes:
            rf, df, on_bc = box_road_stats(b, rm, rd)
            if mode == "road_strict":
                if rf >= 0.25:
                    kept.append(b)
            elif mode == "road_dilated":
                if df >= 0.20 or on_bc:
                    kept.append(b)
            elif mode == "road_soft":
                # Keep boxes on road at full conf; penalize boxes completely off dilated road
                w_conf = 0.25 + 0.75 * df
                nb = [b[0], b[1], b[2], b[3], b[4] * w_conf]
                if nb[4] >= 0.001:
                    kept.append(nb)
        out[p] = kept
    return out


def main(a: argparse.Namespace) -> int:
    split = Path(a.split).resolve()
    src_rows = [r for r in csv.DictReader(open(split / "sources.csv")) if r["split"] == "test"]
    test = {str(split / "test" / "images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(split / "test" / "labels" / (Path(p).stem + ".txt")) for p in test}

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

    all_paths = sorted({p for p in list(test) + list(neg)})
    masks = compute_road_masks(all_paths, Path(a.mask_cache))

    no_phone = [p for p in test if not (test[p] == "BharatPotHole" and Path(p).name.startswith("signal-"))]
    sets = {"test_full": list(test), "test_no_phone": no_phone}

    summary = {}
    for spec in a.preds:
        name, path = spec.split("=", 1)
        preds = json.loads(Path(path).read_text())["preds"]
        print(f"\n=== {name} ===")
        print(f"{'mode':16s} {'AP50_full':>9s} {'AP50_noph':>9s} {'AP50_ign':>9s} "
              f"{'rec@0.25':>9s} {'prec@0.25':>9s} {'FA_noBh@0.25':>12s} {'FA_noBh@0.45':>12s}")
        summary[name] = {}
        for mode in ("baseline", "road_strict", "road_dilated", "road_soft"):
            fp = filter_preds(preds, masks, mode)
            s_full = pothole_scores(sets["test_full"], gts, test, fp, 0.0)["ALL"]
            s_noph = pothole_scores(sets["test_no_phone"], gts, test, fp, 0.0)["ALL"]
            s_ign = pothole_scores(sets["test_no_phone"], gts, test, fp, 0.0005)["ALL"]
            fa = false_alarms(neg, fp, 0.0)["ALL except Bharat"]
            fa_ign = false_alarms(neg, fp, 0.0005)["ALL except Bharat"]
            # also compute true step AP on test_full
            tps, confs, npos = [], [], 0
            for img in sets["test_full"]:
                pr = np.array(fp.get(img, []), dtype=float).reshape(-1, 5)
                if len(pr):
                    pr = pr[np.argsort(-pr[:, 4])]
                g = gts[img]
                tp, keep = match(pr, g, 0.0)
                npos += len(g)
                tps += tp[keep].tolist()
                confs += pr[keep, 4].tolist()
            sap = step_ap(np.array(tps), np.array(confs), npos)
            summary[name][mode] = {
                "AP50_full": s_full["AP50"],
                "stepAP50_full": round(sap, 4),
                "AP50_no_phone": s_noph["AP50"],
                "AP50_no_phone_ign0005": s_ign["AP50"],
                "conf0.25": s_full["conf0.25"],
                "FA_except_Bharat_all": fa,
                "FA_except_Bharat_ign0005": fa_ign,
            }
            print(f"{mode:16s} {s_full['AP50']:9.4f} {s_noph['AP50']:9.4f} {s_ign['AP50']:9.4f} "
                  f"{s_full['conf0.25']['recall']:9.4f} {s_full['conf0.25']['precision']:9.4f} "
                  f"{fa['conf0.25']['share_flagged']*100:11.1f}% {fa['conf0.45']['share_flagged']*100:11.1f}%  "
                  f"(stepAP={sap:.4f})")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preds", action="append", required=True, help="name=preds.json")
    p.add_argument("--split", default="datasets/clean_split_v3_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    p.add_argument("--mask-cache", default="runs/road_seg/road_masks_512.npz")
    p.add_argument("--out", default="runs/road_seg/road_seg_eval.json")
    raise SystemExit(main(p.parse_args()))
