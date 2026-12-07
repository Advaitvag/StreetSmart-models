#!/usr/bin/env python3
"""Harvest Stage-1 YOLO candidate proposals for Stage-2 training & validation.

Runs a trained Stage-1 YOLO detector at ``--min-conf`` (default 0.05) across
train and val splits plus clean pothole-free frames, and writes JSONL manifests
ready for Stage-2 verifiers (ConvNeXt / I-JEPA / Visual Jev):

  * ``label = 1``: proposal matches a GT pothole box (IoU >= 0.5)
  * ``label = 0``: proposal on a verified pothole-free frame (RDD cracks/markings/
                   empty, HRP4K empty, Stellenbosch empty; BharatPotHole empty
                   frames excluded because they hide unlabelled potholes)
  * ``label = -1``: unmatched proposal on a pothole-positive frame (kept only
                    with ``--keep-unmatched``; omitted from clean binary SFT by
                    default because some are unlabelled potholes)

With ``--include-low-iou-neg``, shifted boxes (0.08 <= IoU < 0.30 with a GT) are
``low_iou_dup`` negatives. Unmatched boxes (IoU < 0.05) on pothole images are no
longer negatives on any source (they were ``clean_pos_fp`` on "thoroughly
labelled" sources until the team's fp_labeler labels, 2026-12-06, showed 68% of
them are potholes): they become ``pos_unmatched`` (-1). Afterwards the team's
labels are applied to the train file (``fp_labels.relabel_proposals``;
``--no-team-labels`` skips this).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import iou, match, read_boxes  # noqa: E402
from fp_labels import relabel_file  # noqa: E402


def collect_split_images(
    v4_dir: Path,
    v3_dir: Path,
    v2_dir: Path,
    neg_dir: Path,
    part: str,
) -> list[tuple[Path, Path | None, str]]:
    items: list[tuple[Path, Path | None, str]] = []
    seen: set[str] = set()

    if part == "train":
        for r in csv.DictReader(open(v4_dir / "sources.csv")):
            if r["split"] != "train":
                continue
            img = (v4_dir / "train" / "images" / r["image"]).resolve()
            lab = (v4_dir / "train" / "labels" / f"{Path(r['image']).stem}.txt").resolve()
            if lab.stat().st_size == 0:
                if r["source"] == "BharatPotHole":
                    continue  # skip Bharat empty frames (unlabelled potholes)
                items.append((img, None, r["source"]))
            else:
                items.append((img, lab, r["source"]))
            seen.add(img.name)

        neg_list = v3_dir / "stellenbosch_unused_negatives.txt"
        if neg_list.exists():
            for line in open(neg_list):
                s, p = line.rstrip("\n").split("\t")
                if s == "train":
                    img = Path(p).resolve()
                    if img.name not in seen:
                        items.append((img, None, "Stellenbosch"))
                        seen.add(img.name)
    else:
        # Use clean_split_v3 val images that match eval_val_selection.py (clean labels)
        v2val = {r["image"] for r in csv.DictReader(open(v2_dir / "sources.csv")) if r["split"] == "val"}
        for r in csv.DictReader(open(v3_dir / "sources.csv")):
            if r["split"] != "val":
                continue
            img = (v3_dir / "val" / "images" / r["image"]).resolve()
            lab = (v3_dir / "val" / "labels" / f"{Path(r['image']).stem}.txt").resolve()
            if lab.stat().st_size == 0:
                if r["source"] != "BharatPotHole":
                    items.append((img, None, r["source"]))
                    seen.add(img.name)
            elif r["image"] in v2val:
                items.append((img, lab, r["source"]))
                seen.add(img.name)

        if (neg_dir / "negatives.csv").exists():
            for r in csv.DictReader(open(neg_dir / "negatives.csv")):
                if r["split"] == "val" and r["source"] != "BharatPotHole":
                    img = (neg_dir / "val" / "images" / r["image"]).resolve()
                    if img.name not in seen:
                        items.append((img, None, f"{r['source']} {r['kind']}"))
                        seen.add(img.name)
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--v4-split", default="datasets/clean_split_v4_1280")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--out-dir", default="runs/stage1_proposals")
    ap.add_argument("--min-conf", type=float, default=0.05)
    ap.add_argument("--min-area", type=float, default=0.0005)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="0")
    ap.add_argument("--keep-unmatched", action="store_true")
    ap.add_argument(
        "--include-low-iou-neg",
        action="store_true",
        help="In train split, label shifted/duplicate boxes (0.08 <= max_iou < 0.30) and "
             "unmatched boxes (max_iou < 0.05) on clean sources as label=0 hard negatives.",
    )
    ap.add_argument("--labeler-dir", default="fp_labeler", help="team labels applied to the train file")
    ap.add_argument("--no-team-labels", action="store_true")
    args = ap.parse_args()

    from ultralytics import YOLO

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    model = YOLO(args.weights)

    v4, v3, v2, nd = (
        Path(args.v4_split).resolve(),
        Path(args.v3_split).resolve(),
        Path(args.v2_split).resolve(),
        Path(args.negatives).resolve(),
    )

    for part in ("train", "val"):
        items = collect_split_images(v4, v3, v2, nd, part)
        counts: Counter = Counter()
        out_path = out_dir / f"proposals_{part}.jsonl"
        with open(out_path, "w") as f:
            for i in range(0, len(items), 32):
                chunk = items[i : i + 32]
                outs = model.predict(
                    [str(x[0]) for x in chunk],
                    imgsz=args.imgsz,
                    conf=args.min_conf,
                    iou=0.7,
                    max_det=300,
                    verbose=False,
                    half=True,
                    device=args.device,
                    batch=16,
                )
                for (img, lab, src), r in zip(chunk, outs):
                    b = r.boxes
                    preds = np.array(
                        [[*map(float, xy), float(c)] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())],
                        dtype=float,
                    ).reshape(-1, 5)
                    if not len(preds):
                        continue
                    preds = preds[np.argsort(-preds[:, 4])]
                    if lab is None:
                        for box in preds:
                            area_f = float((box[2] - box[0]) * (box[3] - box[1]))
                            if area_f < args.min_area:
                                continue
                            rec = {
                                "image": str(img),
                                "source": src,
                                "box": [round(float(v), 6) for v in box[:4]],
                                "stage1_conf": round(float(box[4]), 5),
                                "area": round(area_f, 6),
                                "label": 0,
                                "kind": "neg_fp",
                            }
                            f.write(json.dumps(rec) + "\n")
                            counts["neg_fp"] += 1
                    else:
                        gt = read_boxes(lab)
                        tp, keep = match(preds, gt, args.min_area)
                        iou_mat = iou(preds[:, :4], gt) if (part == "train" and args.include_low_iou_neg and len(gt)) else None
                        for idx_b, (box, is_tp, kp) in enumerate(zip(preds, tp, keep)):
                            if not kp:
                                continue
                            area_f = float((box[2] - box[0]) * (box[3] - box[1]))
                            if is_tp > 0:
                                lbl, kind = 1, "tp"
                            elif part == "train" and args.include_low_iou_neg:
                                max_iou = float(iou_mat[idx_b].max()) if iou_mat is not None else 0.0
                                if 0.08 <= max_iou < 0.30:
                                    lbl, kind = 0, "low_iou_dup"
                                elif max_iou < 0.05:
                                    lbl, kind = -1, "pos_unmatched"
                                elif args.keep_unmatched:
                                    lbl, kind = -1, "pos_fp"
                                else:
                                    counts["skipped_unmatched"] += 1
                                    continue
                            elif args.keep_unmatched:
                                lbl, kind = -1, "pos_fp"
                            else:
                                counts["skipped_unmatched"] += 1
                                continue
                            rec = {
                                "image": str(img),
                                "source": src,
                                "box": [round(float(v), 6) for v in box[:4]],
                                "stage1_conf": round(float(box[4]), 5),
                                "area": round(area_f, 6),
                                "label": lbl,
                                "kind": kind,
                            }
                            f.write(json.dumps(rec) + "\n")
                            counts[kind] += 1
                if (i // 32) % 50 == 0 or i + 32 >= len(items):
                    print(f"  [{part}] {min(i + 32, len(items))}/{len(items)} images -> {dict(counts)}", flush=True)
        print(f"[{part}] {len(items)} images -> {dict(counts)} -> {out_path}")
        if part == "train" and not args.no_team_labels:
            st = relabel_file(out_path, out_path, args.labeler_dir, ".")
            print(f"team labels applied: {json.dumps(st['rules'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
