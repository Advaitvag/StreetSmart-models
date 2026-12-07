#!/usr/bin/env python3
"""Harvest out-of-fold Stage-1 proposals for Stage-2 training.

Model k (trained without fold k, ``scripts/make_oof_folds.py``) proposes boxes
only on fold k's images, so every proposal comes from images that model never
trained on, like at deployment. Labels follow ``harvest_stage1_proposals.py``:

* ``tp`` (1): IoU >= 0.5 with a GT pothole (GT < ``--min-area`` are ignore boxes);
* ``neg_fp`` (0): any box on a pothole-free frame: v3 train empties
  (Stellenbosch negatives, in the folds) and, outside the folds,
  ``negatives_v2_1280`` train and the unused Stellenbosch negatives
  (BharatPotHole empties are excluded: they hide unlabelled potholes);
* ``low_iou_dup`` (0): 0.08 <= max IoU < 0.30 with a GT (shifted/duplicate box);
* ``pos_unmatched`` (-1): max IoU < 0.05 on a pothole image. These used to be
  ``clean_pos_fp`` (0) on "thoroughly labelled" sources, but the team's
  fp_labeler labels (2026-12-06) found 68% of them are real potholes, so no
  source is assumed fully labelled any more. Trainers skip label -1;
* other unmatched boxes on pothole images are skipped.

Then the team's fp_labeler labels are applied (``fp_labels.relabel_proposals``):
boxes the team labelled become 1 (pothole), 0 (other labels, degraded road
included) or -1 (unclear / other), ``neg_fp`` on frames with a team pothole become -1, and
labelled boxes no proposal matches are added. ``--no-team-labels`` skips this.

Frames outside the folds are split between the K models by a hash of the name.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import iou, match, read_boxes  # noqa: E402
from fp_labels import relabel_file  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folds", default="datasets/oof2_v3/folds.csv")
    ap.add_argument("--weights", nargs="+", required=True, help="model k = trained without fold k, in fold order")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--out", default="runs/stage1_proposals_oof2/proposals_train.jsonl")
    ap.add_argument("--min-conf", type=float, default=0.01)
    ap.add_argument("--min-area", type=float, default=0.0005)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="0")
    ap.add_argument("--limit", type=int, default=0, help="images per model (smoke tests only)")
    ap.add_argument("--labeler-dir", default="fp_labeler", help="team labels applied after harvesting")
    ap.add_argument("--no-team-labels", action="store_true")
    args = ap.parse_args()
    k = len(args.weights)

    v3 = Path(args.v3_split).resolve()
    nd = Path(args.negatives).resolve()
    items: list[list[tuple[Path, Path | None, str]]] = [[] for _ in range(k)]
    for r in csv.DictReader(open(args.folds)):
        f = int(r["fold"])
        if f >= k:
            raise SystemExit(f"fold {f} but only {k} weights")
        img = (v3 / "train" / "images" / r["image"]).resolve()
        lab = v3 / "train" / "labels" / f"{Path(r['image']).stem}.txt"
        has = lab.exists() and lab.stat().st_size > 0
        if not has and r["source"] == "BharatPotHole":
            continue
        items[f].append((img, lab if has else None, r["source"]))

    def which(name: str) -> int:
        return int(hashlib.md5(name.encode()).hexdigest(), 16) % k

    extra = 0
    if (nd / "negatives.csv").exists():
        for r in csv.DictReader(open(nd / "negatives.csv")):
            if r["split"] == "train" and r["source"] != "BharatPotHole":
                items[which(r["image"])].append(((nd / "train" / "images" / r["image"]).resolve(), None,
                                                 f"{r['source']} {r['kind']}"))
                extra += 1
    nl = v3 / "stellenbosch_unused_negatives.txt"
    if nl.exists():
        for line in open(nl):
            s, p = line.rstrip("\n").split("\t")
            if s == "train":
                items[which(Path(p).name)].append((Path(p).resolve(), None, "Stellenbosch empty"))
                extra += 1
    print(f"images per model: {[len(x) for x in items]} (incl. {extra} pothole-free frames outside the folds)", flush=True)

    from ultralytics import YOLO

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    counts: Counter = Counter()
    with open(out, "w") as fh:
        for f, (w, its) in enumerate(zip(args.weights, items)):
            if args.limit:
                its = its[:args.limit // 2] + its[-(args.limit - args.limit // 2):]
            model = YOLO(w)
            for i in range(0, len(its), 32):
                chunk = its[i:i + 32]
                res = model.predict([str(x[0]) for x in chunk], imgsz=args.imgsz, conf=args.min_conf, iou=0.7,
                                    max_det=300, verbose=False, half=True, device=args.device, batch=16)
                for (img, lab, src), r in zip(chunk, res):
                    b = r.boxes
                    pr = np.array([[*xy, c] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())], float).reshape(-1, 5)
                    if not len(pr):
                        continue
                    pr = pr[np.argsort(-pr[:, 4])]
                    gt = read_boxes(lab) if lab is not None else np.zeros((0, 4))
                    tp, keep = match(pr, gt, args.min_area)
                    im = iou(pr[:, :4], gt) if len(gt) else np.zeros((len(pr), 0))
                    for j, (box, t, kp) in enumerate(zip(pr, tp, keep)):
                        a = float((box[2] - box[0]) * (box[3] - box[1]))
                        if not kp or a < args.min_area:
                            continue
                        if lab is None:
                            lbl, kind = 0, "neg_fp"
                        elif t > 0:
                            lbl, kind = 1, "tp"
                        else:
                            mx = float(im[j].max()) if im.shape[1] else 0.0
                            if 0.08 <= mx < 0.30:
                                lbl, kind = 0, "low_iou_dup"
                            elif mx < 0.05:
                                lbl, kind = -1, "pos_unmatched"
                            else:
                                counts["skipped_unmatched"] += 1
                                continue
                        counts[kind] += 1
                        fh.write(json.dumps({"image": str(img), "source": src, "fold": f,
                                             "box": [round(float(v), 6) for v in box[:4]],
                                             "stage1_conf": round(float(box[4]), 5), "area": round(a, 6),
                                             "label": lbl, "kind": kind}) + "\n")
                if (i // 32) % 50 == 0:
                    print(f"  model {f}: {min(i + 32, len(its))}/{len(its)} -> {dict(counts)}", flush=True)
            del model
    print(f"-> {out}: {dict(counts)}")
    if not args.no_team_labels:
        st = relabel_file(out, out, args.labeler_dir, ".")
        print(f"team labels applied: {json.dumps(st['rules'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
