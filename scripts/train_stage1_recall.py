#!/usr/bin/env python3
"""Train a recall-prioritized Stage-1 YOLO26 pothole detector.

Designed for a two-stage pipeline (recall-heavy Stage-1 detector on-device,
precision recovery via Stage-2 verifier / human review on server):

1. Asymmetric classification loss (``AsymmetricV8DetectionLoss`` / ``AsymmetricE2ELoss``):
   * Foreground pothole anchors receive ``--pos-weight`` (default 2.5) and
     optional small-box upweighting (``--small-box-boost``).
   * Background anchors receive only a minor penalty ``--neg-weight``
     (default 0.25, optionally focal-damped via ``--neg-gamma``), preventing
     collapse to 300 boxes/frame while prioritizing minimizing false negatives.
   * Attached in ``on_train_start`` after EMA deepcopy so saved ``.pt``
     checkpoints remain standard Ultralytics weights (exportable to ONNX).

2. Recall-first validation & checkpoint selection (``RecallDetectionValidator``):
   * Replaces Ultralytics' default ``mAP50-95`` fitness (which selects for tight
     IoU=0.75-0.95 boxes) with a recall-weighted fitness at IoU=0.50:
     ``0.60 * max(F_beta) + 0.25 * R@eval_conf + 0.15 * AP50`` (default
     ``--beta 2.5``, weighting recall 6.25x over precision).
   * Saves both Ultralytics' ``best.pt`` (using this fitness) and a summary
     ``stage1_metrics.csv`` per epoch.

3. Post-training prediction cache & threshold sweep:
   * Predicts (``conf=0.001, iou=0.7, max_det=300``) on the full
     ``eval_false_alarms.py`` test + pothole-free frames and writes
     ``runs/eval_false_alarms/preds_<name>.json``.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import signal
import sys
from copy import copy
from pathlib import Path

import numpy as np
import torch
from ultralytics.models.yolo.detect import DetectionTrainer, DetectionValidator
from ultralytics.utils.loss import E2ELoss, v8DetectionLoss

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import read_boxes  # noqa: E402


class AsymmetricV8DetectionLoss(v8DetectionLoss):
    """v8DetectionLoss with asymmetric FN/FP classification weights."""

    def __init__(
        self,
        model,
        tal_topk: int = 10,
        tal_topk2: int | None = None,
        pos_weight: float = 2.5,
        neg_weight: float = 0.25,
        neg_gamma: float = 0.0,
        small_box_boost: float = 1.5,
    ):
        super().__init__(model, tal_topk=tal_topk, tal_topk2=tal_topk2)
        self.pos_weight = float(pos_weight)
        self.neg_weight = float(neg_weight)
        self.neg_gamma = float(neg_gamma)
        self.small_box_boost = float(small_box_boost)

    def get_assigned_targets_and_loss(self, preds: dict[str, torch.Tensor], batch: dict) -> tuple:
        from ultralytics.utils.tal import make_anchors

        loss = torch.zeros(3, device=self.device)  # box, cls, dfl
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
        bce = self.bce(pred_scores, target_scores.to(dtype))

        fg = fg_mask.bool().unsqueeze(-1)
        pos_w = torch.full_like(pred_scores, self.pos_weight)
        if self.small_box_boost > 1.0 and fg_mask.any():
            img_area = (imgsz[0] * imgsz[1]).clamp(min=1.0)
            wh = (target_bboxes[..., 2:4] - target_bboxes[..., :2]).clamp(min=0.0)
            box_frac = (wh[..., 0] * wh[..., 1]) / img_area
            boost = (0.01 / box_frac.clamp(min=1e-5)).pow(0.25).clamp(1.0, self.small_box_boost)
            pos_w = pos_w * boost.unsqueeze(-1).to(dtype)

        neg_w = torch.full_like(pred_scores, self.neg_weight)
        if self.neg_gamma > 0.0:
            neg_w = neg_w * pred_scores.detach().sigmoid().pow(self.neg_gamma).to(dtype)

        cls_weights = torch.where(fg, pos_w, neg_w)
        loss[1] = (bce * cls_weights).sum() / target_scores_sum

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


class AsymmetricE2ELoss(E2ELoss):
    """E2ELoss (YOLO26 one2many + one2one) using AsymmetricV8DetectionLoss.

    Uses stronger recall asymmetry on ``one2many`` (which shapes shared backbone
    features) and gentler asymmetry on ``one2one`` (so the NMS-free head still
    suppresses overlapping duplicate boxes cleanly).
    """

    def __init__(
        self,
        model,
        pos_weight: float = 2.0,
        neg_weight: float = 0.5,
        o2o_pos_weight: float = 1.5,
        o2o_neg_weight: float = 0.75,
        neg_gamma: float = 0.0,
        small_box_boost: float = 1.5,
    ):
        super().__init__(model, loss_fn=v8DetectionLoss)
        self.one2many = AsymmetricV8DetectionLoss(
            model,
            tal_topk=10,
            pos_weight=pos_weight,
            neg_weight=neg_weight,
            neg_gamma=neg_gamma,
            small_box_boost=small_box_boost,
        )
        self.one2one = AsymmetricV8DetectionLoss(
            model,
            tal_topk=7,
            tal_topk2=1,
            pos_weight=o2o_pos_weight,
            neg_weight=o2o_neg_weight,
            neg_gamma=0.0,
            small_box_boost=small_box_boost,
        )


class RecallDetectionValidator(DetectionValidator):
    """DetectionValidator that replaces mAP50-95 fitness with recall-weighted F_beta fitness."""

    def __init__(self, *args, beta: float = 2.5, eval_conf: float = 0.10, **kwargs):
        super().__init__(*args, **kwargs)
        self.beta = float(beta)
        self.eval_conf = float(eval_conf)
        self.last_stage1_stats: dict[str, float] = {}

    def get_stats(self) -> dict[str, float]:
        stats = super().get_stats()
        box = self.metrics.box
        if len(getattr(box, "p_curve", [])) == 0 or len(getattr(box, "r_curve", [])) == 0:
            self.last_stage1_stats = {}
            return stats

        px = np.asarray(box.px, dtype=float)
        p_curve = np.asarray(box.p_curve[0], dtype=float)
        r_curve = np.asarray(box.r_curve[0], dtype=float)
        b2 = self.beta * self.beta
        f_beta_curve = (1.0 + b2) * p_curve * r_curve / np.maximum(b2 * p_curve + r_curve, 1e-16)

        best_idx = int(np.argmax(f_beta_curve))
        max_f_beta = float(f_beta_curve[best_idx])
        best_conf = float(px[best_idx])
        r_at_conf = float(np.interp(self.eval_conf, px, r_curve))
        p_at_conf = float(np.interp(self.eval_conf, px, p_curve))
        ap50 = float(box.ap50[0])
        ap50_95 = float(box.ap[0])

        recall_fitness = 0.50 * max_f_beta + 0.30 * ap50 + 0.20 * r_at_conf
        stats["fitness"] = recall_fitness
        self.last_stage1_stats = {
            "recall_fitness": recall_fitness,
            "max_f_beta": max_f_beta,
            "best_conf": best_conf,
            "r_at_conf": r_at_conf,
            "p_at_conf": p_at_conf,
            "ap50": ap50,
            "ap50_95": ap50_95,
        }
        return stats


class RecallDetectionTrainer(DetectionTrainer):
    """DetectionTrainer wired to RecallDetectionValidator."""

    def __init__(self, overrides=None, beta: float = 2.5, eval_conf: float = 0.10, **kwargs):
        self.beta = float(beta)
        self.eval_conf = float(eval_conf)
        super().__init__(overrides=overrides, **kwargs)

    def get_validator(self):
        self.loss_names = "box_loss", "cls_loss", "dfl_loss"
        return RecallDetectionValidator(
            self.test_loader,
            save_dir=self.save_dir,
            args=copy(self.args),
            _callbacks=self.callbacks,
            beta=self.beta,
            eval_conf=self.eval_conf,
        )


def predict_test_and_negatives(
    weights: Path, v3_dir: Path, neg_dir: Path, imgsz: int, device: str
) -> dict[str, list]:
    from ultralytics import YOLO

    src_rows = [r for r in csv.DictReader(open(v3_dir / "sources.csv")) if r["split"] == "test"]
    test = {str(v3_dir / "test" / "images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(v3_dir / "test" / "labels" / (Path(p).stem + ".txt")) for p in test}
    neg = {p: f"{test[p]} empty" for p in test if len(gts[p]) == 0}
    if (neg_dir / "negatives.csv").exists():
        for r in csv.DictReader(open(neg_dir / "negatives.csv")):
            if r["split"] == "test":
                neg[str(neg_dir / "test" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    neg_list = v3_dir / "stellenbosch_unused_negatives.txt"
    if neg_list.exists():
        for line in open(neg_list):
            s, p = line.rstrip("\n").split("\t")
            if s == "test":
                neg[str(Path(p).resolve())] = "Stellenbosch empty"

    paths = sorted({Path(p) for p in set(test) | set(neg)})
    model = YOLO(str(weights))
    preds: dict[str, list] = {}
    for i in range(0, len(paths), 32):
        chunk = [str(p) for p in paths[i : i + 32]]
        outs = model.predict(
            chunk,
            imgsz=imgsz,
            conf=0.001,
            iou=0.7,
            max_det=300,
            verbose=False,
            half=True,
            device=device,
            batch=16,
        )
        for p, r in zip(chunk, outs):
            b = r.boxes
            preds[p] = [[*map(float, xy), float(c)] for xy, c in zip(b.xyxyn.tolist(), b.conf.tolist())]
    return preds


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    split = (repo / a.split).resolve()
    run_dir = repo / "runs" / a.name
    best_pt = run_dir / "weights" / "best.pt"
    best_recall_pt = run_dir / "weights" / "best_recall.pt"
    last_pt = run_dir / "weights" / "last.pt"

    if not a.eval_only:
        stop_req: list[int] = []

        def _req_stop(signum, _frame):
            stop_req.append(signum)

        signal.signal(signal.SIGINT, _req_stop)
        signal.signal(signal.SIGTERM, _req_stop)

        def maybe_stop(_tr):
            if stop_req:
                raise KeyboardInterrupt(f"stop requested (signal {stop_req[0]})")

        if a.resume and last_pt.exists():
            overrides = {"model": str(last_pt), "resume": True}
        else:
            model_arg = a.model
            if (repo / model_arg).exists():
                model_arg = str((repo / model_arg).resolve())
            overrides = {
                "model": model_arg,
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
                "fraction": a.fraction,
                "optimizer": a.optimizer,
                "lr0": a.lr0,
                "momentum": a.momentum,
                "warmup_epochs": a.warmup_epochs,
                "cos_lr": True,
                "mosaic": a.mosaic,
                "close_mosaic": a.close_mosaic,
                "mixup": a.mixup,
                "scale": a.scale,
                "erasing": a.erasing,
            }

        trainer = RecallDetectionTrainer(
            overrides=overrides,
            beta=a.beta,
            eval_conf=a.eval_conf,
        )
        best_r_conf = [-1.0]
        csv_log = run_dir / "stage1_metrics.csv"

        def on_train_start(tr):
            m = tr.model
            if getattr(m, "end2end", False):
                m.criterion = AsymmetricE2ELoss(
                    m,
                    pos_weight=a.pos_weight,
                    neg_weight=a.neg_weight,
                    o2o_pos_weight=a.o2o_pos_weight,
                    o2o_neg_weight=a.o2o_neg_weight,
                    neg_gamma=a.neg_gamma,
                    small_box_boost=a.small_box_boost,
                )
            else:
                m.criterion = AsymmetricV8DetectionLoss(
                    m,
                    pos_weight=a.pos_weight,
                    neg_weight=a.neg_weight,
                    neg_gamma=a.neg_gamma,
                    small_box_boost=a.small_box_boost,
                )
            print(
                f"Attached {type(m.criterion).__name__} "
                f"(o2m={a.pos_weight}/{a.neg_weight}, o2o={a.o2o_pos_weight}/{a.o2o_neg_weight}, "
                f"neg_gamma={a.neg_gamma}, small_box_boost={a.small_box_boost}); "
                f"val fitness=0.50*maxF{a.beta:g}+0.30*AP50+0.20*R@{a.eval_conf:g}",
                flush=True,
            )

        def on_fit_epoch_end(tr):
            st = getattr(getattr(tr, "validator", None), "last_stage1_stats", None)
            if not st:
                return
            if not csv_log.exists():
                csv_log.parent.mkdir(parents=True, exist_ok=True)
                csv_log.write_text(
                    "epoch,recall_fitness,max_f_beta,best_conf,r_at_conf,p_at_conf,ap50,ap50_95\n"
                )
            with open(csv_log, "a") as f:
                f.write(
                    f"{tr.epoch + 1},{st['recall_fitness']:.5f},{st['max_f_beta']:.5f},"
                    f"{st['best_conf']:.4f},{st['r_at_conf']:.5f},{st['p_at_conf']:.5f},"
                    f"{st['ap50']:.5f},{st['ap50_95']:.5f}\n"
                )
            print(
                f"[stage1 val ep {tr.epoch + 1}] "
                f"R@{a.eval_conf:g}={st['r_at_conf']:.4f} P@{a.eval_conf:g}={st['p_at_conf']:.4f} "
                f"maxF{a.beta:g}={st['max_f_beta']:.4f} (conf={st['best_conf']:.2f}) "
                f"AP50={st['ap50']:.4f} fit={st['recall_fitness']:.4f}",
                flush=True,
            )
            # Track highest R@eval_conf subject to P@eval_conf >= 0.15 as an extra checkpoint
            if st["p_at_conf"] >= 0.15 and st["r_at_conf"] > best_r_conf[0] and tr.last.exists():
                best_r_conf[0] = st["r_at_conf"]
                shutil.copy2(tr.last, best_recall_pt)
                print(f"  -> saved {best_recall_pt.name} (R@{a.eval_conf:g}={best_r_conf[0]:.4f})", flush=True)

        trainer.add_callback("on_train_start", on_train_start)
        trainer.add_callback("on_fit_epoch_end", on_fit_epoch_end)
        trainer.add_callback("on_train_batch_end", maybe_stop)
        trainer.add_callback("on_model_save", maybe_stop)

        try:
            trainer.train()
        except KeyboardInterrupt as err:
            print(f"Stopped safely: {err}. Re-run with --resume to continue from {last_pt}", flush=True)
            return 130

        (run_dir / ".trained").write_text("ok\n")

    weights = best_pt if best_pt.exists() else best_recall_pt
    if not weights.exists():
        raise SystemExit(f"No trained weights found in {run_dir / 'weights'}")
    if a.skip_post_pred:
        (run_dir / ".done").write_text("ok\n")
        return 0

    preds = predict_test_and_negatives(weights, repo / a.v3_split, repo / a.negatives, a.imgsz, a.device)
    pred_out = repo / a.pred_out
    pred_out.parent.mkdir(parents=True, exist_ok=True)
    pred_out.write_text(json.dumps({"weights": str(weights), "imgsz": a.imgsz, "preds": preds}))
    print(f"Wrote predictions ({len(preds)} images) from {weights} -> {pred_out}", flush=True)
    (run_dir / ".done").write_text("ok\n")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v3neg_1280")
    p.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--model", default="runs/clean_v2-yolo26m/weights/best.pt")
    p.add_argument("--name", default="stage1_recall_v3neg-yolo26m")
    p.add_argument("--epochs", type=int, default=12)
    p.add_argument("--patience", type=int, default=5)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="0")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--fraction", type=float, default=1.0)
    p.add_argument("--optimizer", default="MuSGD")
    p.add_argument("--lr0", type=float, default=0.002)
    p.add_argument("--momentum", type=float, default=0.9)
    p.add_argument("--warmup-epochs", type=float, default=1.0)
    p.add_argument("--mosaic", type=float, default=0.5)
    p.add_argument("--close-mosaic", type=int, default=4)
    p.add_argument("--mixup", type=float, default=0.1)
    p.add_argument("--scale", type=float, default=0.5)
    p.add_argument("--erasing", type=float, default=0.2)
    p.add_argument("--pos-weight", type=float, default=2.0)
    p.add_argument("--neg-weight", type=float, default=0.5)
    p.add_argument("--o2o-pos-weight", type=float, default=1.5)
    p.add_argument("--o2o-neg-weight", type=float, default=0.75)
    p.add_argument("--neg-gamma", type=float, default=0.0)
    p.add_argument("--small-box-boost", type=float, default=1.25)
    p.add_argument("--beta", type=float, default=2.0)
    p.add_argument("--eval-conf", type=float, default=0.15)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--eval-only", action="store_true")
    p.add_argument("--skip-post-pred", action="store_true")
    p.add_argument("--pred-out", default="runs/eval_false_alarms/preds_stage1_recall_v3neg.json")
    raise SystemExit(main(p.parse_args()))
