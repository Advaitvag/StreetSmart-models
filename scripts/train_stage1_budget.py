#!/usr/bin/env python3
"""Multi-scale Stage-1 pothole detector selected by recall at a false-box budget.

What changed from ``train_stage1_recall.py`` and why (measured 2026-12-03,
runs/stage1_ms_budget-yolo26m/README.md):

* **Selection metric.** Ultralytics picks ``best.pt`` and early-stops on
  mAP50-95; ``train_stage1_recall.py`` used ``R@conf 0.15``, which a model can
  raise by shifting all scores up (that run found fewer potholes at equal false
  alarms). Here fitness = pFROC = mean recall (IoU 0.5) at 1, 2 and 4 false
  boxes per frame on the fixed selection set (``datasets/selection_val_v3``:
  pothole images + pothole-free frames), averaged over the validation sizes
  (default 1280 and 640) so the checkpoint is good at both scales.
* **Multi-scale.** Union of clean_v2 (640) and clean_v2_1280-yolo26s (1280)
  predictions raised val R@1 from 0.503 to 0.552: the two scales find different
  potholes. Images are loaded/augmented at ``--imgsz`` (1280) and each batch is
  downscaled to a random size in ``[--ms-min, imgsz]`` (downscale only, unlike
  Ultralytics' symmetric ``multi_scale`` which also upsamples).
* **Plain loss.** The asymmetric pos/neg weights only moved calibration, so the
  stock YOLO26 loss is used.

Saves standard Ultralytics checkpoints (``best.pt`` by pFROC, ``last.pt``) and
``budget_metrics.csv`` (per epoch, per validation size).

    systemd-run --user --unit=streetsmart-ms ... scripts/run_stage1_ms_chain.sh
"""

from __future__ import annotations

import argparse
import math
import random
import signal
import sys
from copy import copy
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from ultralytics.data import build_dataloader, build_yolo_dataset
from ultralytics.models.yolo.detect import DetectionTrainer, DetectionValidator
from ultralytics.utils.torch_utils import unwrap_model

sys.path.insert(0, str(Path(__file__).resolve().parent))
from budget_metrics import BUDGETS, budget_from_arrays  # noqa: E402


class BudgetValidator(DetectionValidator):
    """DetectionValidator whose fitness is pFROC (recall at 1/2/4 false boxes per frame)."""

    budget: dict = {}

    def get_stats(self) -> dict:
        st = self.metrics.stats
        if st["conf"]:
            tp = np.concatenate(st["tp"], 0)
            tp = tp[:, 0].astype(float) if tp.ndim == 2 and len(tp) else np.zeros(0)
            conf = np.concatenate(st["conf"], 0).astype(float)
            npos = int(sum(len(x) for x in st["target_cls"]))
        else:
            tp, conf, npos = np.zeros(0), np.zeros(0), 0
        # every prediction on a pothole-free frame is in tp/conf with tp=0, so no extra FP list
        self.budget = budget_from_arrays(tp, conf, npos, int(self.seen), budgets=BUDGETS)
        stats = super().get_stats()
        stats["fitness"] = self.budget.get("pFROC", 0.0)
        return stats


class BudgetTrainer(DetectionTrainer):
    def __init__(self, overrides=None, ms_min: int = 640, val_sizes: tuple[int, ...] = (1280, 640), **kw):
        self.ms_min = int(ms_min)
        self.val_sizes = tuple(int(s) for s in val_sizes)
        self._extra_val: dict[int, BudgetValidator] = {}
        self.last_budget: dict[int, dict] = {}
        super().__init__(overrides=overrides, **kw)

    # -- multi-scale: downscale-only random size per batch ------------------------------
    def preprocess_batch(self, batch: dict) -> dict:
        batch = super().preprocess_batch(batch)
        imgs = batch["img"]
        top = max(imgs.shape[2:])
        stride = int(self.stride) if not torch.is_tensor(self.stride) else int(self.stride.max())
        if self.ms_min < top:
            sz = random.randrange(self.ms_min, top + stride, stride) // stride * stride
            if sz < top:
                sf = sz / top
                ns = [math.ceil(x * sf / stride) * stride for x in imgs.shape[2:]]
                batch["img"] = nn.functional.interpolate(imgs, size=ns, mode="bilinear", align_corners=False)
        return batch

    # -- validation: pFROC at every size in val_sizes ---------------------------------
    def get_validator(self):
        self.loss_names = "box_loss", "cls_loss", "dfl_loss"
        return BudgetValidator(self.test_loader, save_dir=self.save_dir, args=copy(self.args), _callbacks=self.callbacks)

    def _validator_at(self, size: int) -> BudgetValidator:
        if size not in self._extra_val:
            a = copy(self.args)
            a.imgsz = size
            a.plots = False
            gs = max(int(unwrap_model(self.model).stride.max()), 32)
            bs = self.batch_size * 2
            ds = build_yolo_dataset(a, self.data["val"], bs, self.data, mode="val", rect=True, stride=gs)
            dl = build_dataloader(ds, bs, 2, shuffle=False, rank=-1)
            self._extra_val[size] = BudgetValidator(dl, save_dir=self.save_dir, args=a)
        return self._extra_val[size]

    def validate(self):
        metrics = self.validator(self)
        if metrics is None:
            return None, None
        metrics.pop("fitness", None)
        self.last_budget = {int(self.args.imgsz): dict(self.validator.budget)}
        for sz in self.val_sizes:
            if sz == int(self.args.imgsz):
                continue
            v = self._validator_at(sz)
            v(self)
            self.last_budget[sz] = dict(v.budget)
        sizes = [s for s in self.val_sizes if s in self.last_budget] or list(self.last_budget)
        fitness = float(np.mean([self.last_budget[s].get("pFROC", 0.0) for s in sizes]))
        # budget numbers go to budget_metrics.csv only: adding keys to `metrics` makes results.csv
        # ragged when validation runs on some epochs only (--no-val), and Ultralytics' plot_results
        # then crashes after training (oof2_fold0-yolo26m, 2026-12-03)
        self.fresh_budget = True
        if not self.best_fitness or self.best_fitness < fitness:
            self.best_fitness = fitness
        return metrics, fitness


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    run_dir = repo / "runs" / a.name
    last_pt = run_dir / "weights" / "last.pt"
    csv_log = run_dir / "budget_metrics.csv"

    stop_req: list[int] = []
    signal.signal(signal.SIGINT, lambda s, f: stop_req.append(s))
    signal.signal(signal.SIGTERM, lambda s, f: stop_req.append(s))

    def maybe_stop(_tr):
        if stop_req:
            raise KeyboardInterrupt(f"stop requested (signal {stop_req[0]})")

    if a.resume and last_pt.exists():
        # workers may change on resume (Ultralytics allows it): fewer loaders when memory is short
        overrides = {"model": str(last_pt), "resume": True, "workers": a.workers}
        print(f"Resuming from {last_pt} (workers {a.workers})", flush=True)
    else:
        model_arg = str((repo / a.model).resolve()) if (repo / a.model).exists() else a.model
        overrides = {
            "model": model_arg,
            "data": str((repo / a.data).resolve()),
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
            "warmup_epochs": a.warmup_epochs,
            "cos_lr": True,
            "mosaic": a.mosaic,
            "close_mosaic": a.close_mosaic,
            "mixup": a.mixup,
            "scale": a.scale,
            "multi_scale": 0.0,
            "plots": True,
            "val": not a.no_val,
            "save_period": a.save_period,
        }
    val_sizes = tuple(int(s) for s in a.val_sizes.split(","))
    trainer = BudgetTrainer(overrides=overrides, ms_min=a.ms_min, val_sizes=val_sizes)

    def on_fit_epoch_end(tr):
        if getattr(tr, "fresh_budget", False):
            rows, label = sorted(tr.last_budget.items()), str(tr.epoch + 1)
            tail = f" | fitness={tr.fitness:.4f} best={tr.best_fitness:.4f}"
            tr.fresh_budget = False
        elif getattr(tr.validator, "budget", None):
            # Ultralytics' final_eval validates best.pt at imgsz only and calls this callback
            # without going through BudgetTrainer.validate
            rows, label, tail = [(int(tr.args.imgsz), dict(tr.validator.budget))], "best.pt", ""
        else:
            return
        new = not csv_log.exists()
        csv_log.parent.mkdir(parents=True, exist_ok=True)
        with open(csv_log, "a") as f:
            if new:
                f.write("epoch,val_size,pFROC," + ",".join(f"R@{b:g}" for b in BUDGETS) + ",maxR,stepAP,maxF1\n")
            for s, b in rows:
                f.write(f"{label},{s},{b.get('pFROC', 0):.5f},"
                        + ",".join(f"{b.get(f'R@{x:g}', 0):.5f}" for x in BUDGETS)
                        + f",{b.get('maxR', 0):.5f},{b.get('stepAP', 0):.5f},{b.get('maxF1', 0):.5f}\n")
        print(f"[budget ep {label}] "
              + " | ".join(f"{s}px pFROC={b.get('pFROC', 0):.4f} R@1={b.get('R@1', 0):.4f} maxR={b.get('maxR', 0):.4f}"
                           for s, b in rows) + tail, flush=True)

    trainer.add_callback("on_fit_epoch_end", on_fit_epoch_end)
    trainer.add_callback("on_train_batch_end", maybe_stop)
    trainer.add_callback("on_model_save", maybe_stop)
    try:
        trainer.train()
    except KeyboardInterrupt as err:
        print(f"Stopped safely: {err}. Re-run with --resume to continue from {last_pt}", flush=True)
        return 130
    (run_dir / ".trained").write_text("ok\n")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--data", default="datasets/selection_val_v3/data_train_v3.yaml")
    p.add_argument("--model", default="runs/clean_v2-yolo26m/weights/best.pt")
    p.add_argument("--name", default="stage1_ms_budget-yolo26m")
    p.add_argument("--epochs", type=int, default=16)
    p.add_argument("--patience", type=int, default=5)
    p.add_argument("--batch", type=int, default=4)
    p.add_argument("--imgsz", type=int, default=1280)
    p.add_argument("--ms-min", type=int, default=640)
    p.add_argument("--val-sizes", default="1280,640")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="0")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--fraction", type=float, default=1.0)
    p.add_argument("--optimizer", default="MuSGD")
    p.add_argument("--lr0", type=float, default=0.003)
    p.add_argument("--warmup-epochs", type=float, default=1.0)
    p.add_argument("--mosaic", type=float, default=1.0)
    p.add_argument("--close-mosaic", type=int, default=3)
    p.add_argument("--mixup", type=float, default=0.1)
    p.add_argument("--scale", type=float, default=0.5)
    p.add_argument("--no-val", action="store_true", help="validate only after the last epoch (OOF fold models)")
    p.add_argument("--save-period", type=int, default=-1,
                   help="also keep weights/epoch<N>.pt every N epochs (N counts from 0), for selecting an epoch afterwards")
    p.add_argument("--resume", action="store_true")
    raise SystemExit(main(p.parse_args()))
