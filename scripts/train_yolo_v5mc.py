#!/usr/bin/env python3
"""Train YOLO26m on clean_split_v5_mc_1280 with partial-label multi-class masking.

Head-to-head comparison with ``scripts/train_dfine.py`` on the exact same
7-class split (``datasets/clean_split_v5_mc_1280``):
  * Uses ``sources.csv`` ``annotated_classes`` to mask BCE classification loss
    per image so pothole-only datasets never penalize unannotated cracks or
    markings as background.
  * Disables mosaic/mixup so every training tensor maps 1-to-1 to a single
    image's ``annotated_classes`` mask (and avoids 4x shrinking of small potholes).
  * Tracks class-0 (``pothole``) val AP50/fitness to save ``best_pothole.pt``
    (in addition to Ultralytics' all-class ``best.pt``) so model selection is
    driven strictly by pothole performance.
  * After training, predicts class 0 on the ``eval_false_alarms.py`` test +
    pothole-free sets for apples-to-apples comparison against ``clean_v2``,
    ``soup3``, and ``dfine_m_v5mc``.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

import torch
from ultralytics.models.yolo.detect import DetectionTrainer
from ultralytics.utils.loss import E2ELoss, v8DetectionLoss

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import read_boxes  # noqa: E402


def load_class_masks(sources_csv: Path, num_classes: int = 7) -> dict[str, torch.Tensor]:
    """Map image filename -> (nc,) float mask of annotated classes."""
    masks: dict[str, torch.Tensor] = {}
    for r in csv.DictReader(open(sources_csv)):
        if r["split"] != "train":
            continue
        m = torch.zeros(num_classes, dtype=torch.float32)
        ann = [int(x) for x in r["annotated_classes"].split(";") if x]
        m[ann] = 1.0
        masks[r["image"]] = m
    return masks


class PartialV8DetectionLoss(v8DetectionLoss):
    """v8DetectionLoss that masks BCE cls loss to classes annotated per image."""

    def __init__(self, model, tal_topk: int = 10, tal_topk2: int | None = None,
                 class_masks: dict[str, torch.Tensor] | None = None):
        super().__init__(model, tal_topk=tal_topk, tal_topk2=tal_topk2)
        self.class_masks = class_masks or {}
        self.default_mask = torch.ones(self.nc, dtype=torch.float32)

    def _batch_mask(self, batch: dict, batch_size: int, dtype: torch.dtype) -> torch.Tensor:
        im_files = batch.get("im_file")
        if not im_files or len(im_files) != batch_size:
            return torch.ones((batch_size, 1, self.nc), device=self.device, dtype=dtype)
        rows = [self.class_masks.get(Path(p).name, self.default_mask) for p in im_files]
        return torch.stack(rows).unsqueeze(1).to(device=self.device, dtype=dtype)

    def get_assigned_targets_and_loss(self, preds: dict[str, torch.Tensor], batch: dict) -> tuple:
        from ultralytics.utils.tal import make_anchors

        loss = torch.zeros(3, device=self.device)
        pred_distri, pred_scores = (
            preds["boxes"].permute(0, 2, 1).contiguous(),
            preds["scores"].permute(0, 2, 1).contiguous(),
        )
        anchor_points, stride_tensor = make_anchors(preds["feats"], self.stride, 0.5)

        dtype = pred_scores.dtype
        batch_size = pred_scores.shape[0]
        imgsz = torch.tensor(preds["feats"][0].shape[2:], device=self.device, dtype=dtype) * self.stride[0]

        targets = torch.cat((batch["batch_idx"].view(-1, 1), batch["cls"].view(-1, 1), batch["bboxes"]), 1)
        targets = self.preprocess(targets.to(self.device), batch_size, scale_tensor=imgsz[[1, 0, 1, 0]])
        gt_labels, gt_bboxes = targets.split((1, 4), 2)
        mask_gt = gt_bboxes.sum(2, keepdim=True).gt_(0.0)

        pred_bboxes = self.bbox_decode(anchor_points, pred_distri)

        _, target_bboxes, target_scores, fg_mask, target_gt_idx = self.assigner(
            pred_scores.detach().sigmoid(),
            (pred_bboxes.detach() * stride_tensor).type(gt_bboxes.dtype),
            anchor_points * stride_tensor,
            gt_labels,
            gt_bboxes,
            mask_gt,
        )

        target_scores_sum = max(target_scores.sum(), 1)
        cls_mask = self._batch_mask(batch, batch_size, dtype)  # (B, 1, nc)
        bce = self.bce(pred_scores, target_scores.to(dtype)) * cls_mask
        loss[1] = bce.sum() / target_scores_sum

        if fg_mask.sum():
            loss[0], loss[2] = self.bbox_loss(
                pred_distri,
                pred_bboxes,
                anchor_points,
                target_bboxes / stride_tensor,
                target_scores,
                target_scores_sum,
                fg_mask,
                imgsz,
                stride_tensor,
            )

        loss[0] *= self.hyp.box
        loss[1] *= self.hyp.cls
        loss[2] *= self.hyp.dfl
        return (
            (fg_mask, target_gt_idx, target_bboxes, anchor_points, stride_tensor),
            loss,
            loss.detach(),
        )


class PartialE2ELoss(E2ELoss):
    def __init__(self, model, class_masks: dict[str, torch.Tensor]):
        super().__init__(model, loss_fn=lambda m, **kw: PartialV8DetectionLoss(m, class_masks=class_masks, **kw))


def predict_pothole_yolo(weights: Path, paths: list[Path], imgsz: int, device: str) -> dict[str, list]:
    from ultralytics import YOLO

    m = YOLO(str(weights))
    res = {}
    for i in range(0, len(paths), 32):
        chunk = [str(p) for p in paths[i:i + 32]]
        for p, r in zip(chunk, m.predict(chunk, imgsz=imgsz, conf=0.001, iou=0.7, max_det=300,
                                         classes=[0], verbose=False, half=True, device=device, batch=16)):
            b = r.boxes
            res[p] = [[*map(float, xy), float(c)] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())]
    return res


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    split = (repo / a.split).resolve()
    run_dir = repo / "runs" / a.name
    best_pothole = run_dir / "weights" / "best_pothole.pt"
    best_default = run_dir / "weights" / "best.pt"

    if not a.eval_only:
        class_masks = load_class_masks(split / "sources.csv", num_classes=7)

        last_pt = run_dir / "weights" / "last.pt"
        if a.resume and last_pt.exists():
            overrides = {"model": str(last_pt), "resume": True}
        else:
            overrides = {
                "model": a.model,
                "data": str(split / "data.yaml"),
                "epochs": a.epochs,
                "patience": a.patience,
                "imgsz": a.imgsz,
                "batch": a.batch,
                "workers": a.workers,
                "device": a.device,
                "project": str(repo / "runs"),
                "name": a.name,
                "exist_ok": True,
                "seed": a.seed,
                "cos_lr": True,
                "mosaic": 0.0,
                "mixup": 0.0,
                "scale": 0.35,
                "erasing": 0.1,
            }

        trainer = DetectionTrainer(overrides=overrides)
        best_pothole_fit = [-1.0]

        def on_train_start(tr):
            # Attach custom criterion AFTER self.ema is deepcopied so saved
            # checkpoints stay 100% pure Ultralytics weights.
            m = tr.model
            if getattr(m, "end2end", False):
                m.criterion = PartialE2ELoss(m, class_masks)
            else:
                m.criterion = PartialV8DetectionLoss(m, class_masks=class_masks)
            print(f"Attached partial-label criterion ({type(m.criterion).__name__}) for {len(class_masks)} train images", flush=True)

        def on_fit_epoch_end(tr):
            m = getattr(getattr(tr, "validator", None), "metrics", None)
            if m is None or not hasattr(m, "box"):
                return
            try:
                p, r, ap50, ap50_95 = m.box.class_result(0)
            except Exception:
                return
            fit = 0.1 * ap50 + 0.9 * ap50_95
            print(f"[pothole val ep {tr.epoch + 1}] P={p:.4f} R={r:.4f} mAP50={ap50:.4f} mAP50-95={ap50_95:.4f}", flush=True)
            if fit > best_pothole_fit[0] and tr.last.exists():
                best_pothole_fit[0] = fit
                shutil.copy2(tr.last, best_pothole)
                print(f"  -> saved {best_pothole.name} (pothole fit={fit:.4f})", flush=True)

        trainer.add_callback("on_train_start", on_train_start)
        trainer.add_callback("on_fit_epoch_end", on_fit_epoch_end)
        trainer.train()
        (run_dir / ".trained").write_text("ok\n")

    weights = best_pothole if best_pothole.exists() else best_default
    v3 = repo / a.v3_split
    nd = repo / a.negatives
    src_rows = [r for r in csv.DictReader(open(v3 / "sources.csv")) if r["split"] == "test"]
    test = {str(v3 / "test" / "images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(v3 / "test" / "labels" / (Path(p).stem + ".txt")) for p in test}
    neg = {p: f"{test[p]} empty" for p in test if len(gts[p]) == 0}
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "test":
            neg[str(nd / "test" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    for line in open(v3 / "stellenbosch_unused_negatives.txt"):
        s, p = line.rstrip("\n").split("\t")
        if s == "test":
            neg[str(Path(p).resolve())] = "Stellenbosch empty"

    paths = [Path(p) for p in sorted(set(test) | set(neg))]
    preds = predict_pothole_yolo(weights, paths, imgsz=a.imgsz, device=a.device)
    pred_out = repo / a.pred_out
    pred_out.parent.mkdir(parents=True, exist_ok=True)
    pred_out.write_text(json.dumps({"weights": str(weights), "imgsz": a.imgsz, "preds": preds}))
    print(f"Wrote YOLO predictions ({len(preds)} images) from {weights} -> {pred_out}")
    (run_dir / ".done").write_text("ok\n")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v5_mc_1280")
    p.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--model", default="yolo26m.pt")
    p.add_argument("--name", default="yolo26m_v5mc")
    p.add_argument("--epochs", type=int, default=60)
    p.add_argument("--patience", type=int, default=15)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="0")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--eval-only", action="store_true")
    p.add_argument("--pred-out", default="runs/eval_false_alarms/preds_yolo26m_v5mc.json")
    raise SystemExit(main(p.parse_args()))
