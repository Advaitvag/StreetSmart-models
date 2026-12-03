#!/usr/bin/env python3
"""Train D-FINE-m on clean_split_v5_mc_1280 with partial-label multi-class masking.

Key design choices:
  * Starts from ``ustc-community/dfine-medium-obj2coco`` (Objects365 + COCO
    pretrained) at 640x640, pixel values scaled to [0, 1] RGB (no ImageNet
    mean/std, matching RTDetrImageProcessor for D-FINE).
  * Trains on all 7 distinct road-damage classes from RDD2022 + CuratedRGB
    instead of discarding or merging them, while masking VFL classification
    loss per image according to ``sources.csv`` ``annotated_classes`` so
    pothole-only datasets never penalize unannotated cracks/markings as
    background.
  * Evaluates every epoch on the leak-free validation set (class 0 = pothole
    AP50 + pothole-free val false alarms) and saves ``best.pt`` and ``last.pt``.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import random
import signal
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset
from transformers import DFineForObjectDetection
from transformers.loss.loss_d_fine import DFineLoss, _set_aux_loss, _set_aux_loss2
from transformers.loss.loss_for_object_detection import box_iou
from transformers.image_transforms import center_to_corners_format

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import ap101, false_alarms, match, pothole_scores, read_boxes  # noqa: E402
from eval_road_seg import step_ap  # noqa: E402

NAMES = [
    "pothole",
    "longitudinal_crack",
    "transverse_crack",
    "alligator_crack",
    "road_marking_other",
    "crack_generic",
    "surface_erosion",
]


class PartialLabelDFineLoss(DFineLoss):
    """DFineLoss that masks VFL classification loss to classes annotated per image."""

    def loss_labels_vfl(self, outputs, targets, indices, num_boxes, log=True):
        if "pred_boxes" not in outputs:
            raise KeyError("No predicted boxes found in outputs")
        if "logits" not in outputs:
            raise KeyError("No predicted logits found in outputs")
        idx = self._get_source_permutation_idx(indices)

        src_boxes = outputs["pred_boxes"][idx]
        target_boxes = torch.cat([_target["boxes"][i] for _target, (_, i) in zip(targets, indices)], dim=0)
        if len(target_boxes):
            ious, _ = box_iou(center_to_corners_format(src_boxes.detach()), center_to_corners_format(target_boxes))
            ious = torch.diag(ious)
        else:
            ious = torch.zeros(0, device=src_boxes.device, dtype=src_boxes.dtype)

        src_logits = outputs["logits"]
        dtype = src_logits.dtype
        target_classes_original = (
            torch.cat([_target["class_labels"][i] for _target, (_, i) in zip(targets, indices)])
            if len(target_boxes)
            else torch.zeros(0, dtype=torch.int64, device=src_logits.device)
        )
        target_classes = torch.full(
            src_logits.shape[:2], self.num_classes, dtype=torch.int64, device=src_logits.device
        )
        if len(target_boxes):
            target_classes[idx] = target_classes_original
        target = F.one_hot(target_classes, num_classes=self.num_classes + 1)[..., :-1]

        target_score_original = torch.zeros_like(target_classes, dtype=dtype)
        if len(target_boxes):
            target_score_original[idx] = ious.to(dtype)
        target_score = target_score_original.unsqueeze(-1) * target

        pred_score = F.sigmoid(src_logits.detach())
        weight = (self.alpha * pred_score.pow(self.gamma) * (1 - target) + target_score).to(dtype)

        class_mask = torch.stack([t["class_mask"] for t in targets]).unsqueeze(1).to(dtype)  # (B, 1, C)
        loss = F.binary_cross_entropy_with_logits(src_logits, target_score, weight=weight, reduction="none")
        loss = loss * class_mask
        loss = loss.mean(1).sum() * src_logits.shape[1] / num_boxes
        return {"loss_vfl": loss}


def compute_partial_dfine_loss(
    criterion: PartialLabelDFineLoss,
    logits,
    labels,
    pred_boxes,
    config,
    outputs_class=None,
    outputs_coord=None,
    enc_topk_logits=None,
    enc_topk_bboxes=None,
    denoising_meta_values=None,
    predicted_corners=None,
    initial_reference_points=None,
):
    outputs_loss = {"logits": logits, "pred_boxes": pred_boxes.clamp(min=0, max=1)}
    auxiliary_outputs = None
    if config.auxiliary_loss:
        if denoising_meta_values is not None:
            dn_out_coord, normal_out_coord = torch.split(
                outputs_coord.clamp(min=0, max=1), denoising_meta_values["dn_num_split"], dim=2
            )
            dn_out_class, normal_out_class = torch.split(outputs_class, denoising_meta_values["dn_num_split"], dim=2)
            dn_out_corners, out_corners = torch.split(predicted_corners, denoising_meta_values["dn_num_split"], dim=2)
            dn_out_refs, out_refs = torch.split(initial_reference_points, denoising_meta_values["dn_num_split"], dim=2)
        else:
            normal_out_coord = outputs_coord.clamp(min=0, max=1)
            normal_out_class = outputs_class
            out_corners = predicted_corners
            out_refs = initial_reference_points

        auxiliary_outputs = _set_aux_loss2(
            normal_out_class[:, :-1].transpose(0, 1),
            normal_out_coord[:, :-1].transpose(0, 1),
            out_corners[:, :-1].transpose(0, 1),
            out_refs[:, :-1].transpose(0, 1),
            out_corners[:, -1],
            normal_out_class[:, -1],
        )
        outputs_loss["auxiliary_outputs"] = auxiliary_outputs
        outputs_loss["auxiliary_outputs"].extend(
            _set_aux_loss([enc_topk_logits], [enc_topk_bboxes.clamp(min=0, max=1)])
        )
        if denoising_meta_values is not None:
            dn_auxiliary_outputs = _set_aux_loss2(
                dn_out_class.transpose(0, 1),
                dn_out_coord.transpose(0, 1),
                dn_out_corners.transpose(0, 1),
                dn_out_refs.transpose(0, 1),
                dn_out_corners[:, -1],
                dn_out_class[:, -1],
            )
            outputs_loss["dn_auxiliary_outputs"] = dn_auxiliary_outputs
            outputs_loss["denoising_meta_values"] = denoising_meta_values

    loss_dict = criterion(outputs_loss, labels)
    loss = sum(loss_dict.values())
    return loss, loss_dict


def load_split_items(split: Path, part: str) -> list[dict]:
    items = []
    for r in csv.DictReader(open(split / "sources.csv")):
        if r["split"] != part:
            continue
        img = split / part / "images" / r["image"]
        lbl = split / part / "labels" / f"{Path(r['image']).stem}.txt"
        ann = [int(x) for x in r["annotated_classes"].split(";") if x]
        items.append({"image": img, "label": lbl, "source": r["source"], "ann": ann})
    return items


class RoadDamageDataset(Dataset):
    def __init__(self, items: list[dict], imgsz: int = 640, train: bool = True, num_classes: int = 7) -> None:
        self.items = items
        self.imgsz = imgsz
        self.train = train
        self.num_classes = num_classes

    def __len__(self) -> int:
        return len(self.items)

    def _load_boxes(self, lbl_path: Path) -> tuple[np.ndarray, np.ndarray]:
        cls_list, box_list = [], []
        if lbl_path.exists():
            for ln in lbl_path.read_text().splitlines():
                v = ln.split()
                if len(v) >= 5:
                    c = int(float(v[0]))
                    cx, cy, w, h = map(float, v[1:5])
                    if w > 1e-4 and h > 1e-4:
                        cls_list.append(c)
                        box_list.append([cx, cy, w, h])
        if not box_list:
            return np.zeros((0,), dtype=np.int64), np.zeros((0, 4), dtype=np.float32)
        return np.array(cls_list, dtype=np.int64), np.array(box_list, dtype=np.float32)

    def __getitem__(self, idx: int):
        it = self.items[idx]
        im = cv2.imread(str(it["image"]), cv2.IMREAD_COLOR)
        if im is None:
            raise RuntimeError(f"cannot read {it['image']}")
        im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
        cls_ids, boxes = self._load_boxes(it["label"])

        if self.train:
            # Random horizontal flip
            if random.random() < 0.5:
                im = im[:, ::-1].copy()
                if len(boxes):
                    boxes[:, 0] = 1.0 - boxes[:, 0]

            # Gentle random zoom/crop (0.75..1.25) that avoids crushing tiny potholes
            if random.random() < 0.6:
                h, w = im.shape[:2]
                scale = random.uniform(0.75, 1.20)
                if scale > 1.0:
                    # Crop a window of size 1/scale
                    cw, ch = int(round(w / scale)), int(round(h / scale))
                    x0 = random.randint(0, max(0, w - cw))
                    y0 = random.randint(0, max(0, h - ch))
                    im = im[y0:y0 + ch, x0:x0 + cw]
                    if len(boxes):
                        bx0 = (boxes[:, 0] - boxes[:, 2] / 2) * w - x0
                        bx1 = (boxes[:, 0] + boxes[:, 2] / 2) * w - x0
                        by0 = (boxes[:, 1] - boxes[:, 3] / 2) * h - y0
                        by1 = (boxes[:, 1] + boxes[:, 3] / 2) * h - y0
                        bx0 = np.clip(bx0 / cw, 0.0, 1.0)
                        bx1 = np.clip(bx1 / cw, 0.0, 1.0)
                        by0 = np.clip(by0 / ch, 0.0, 1.0)
                        by1 = np.clip(by1 / ch, 0.0, 1.0)
                        keep = (bx1 - bx0 > 0.004) & (by1 - by0 > 0.004)
                        boxes = np.stack([(bx0 + bx1) / 2, (by0 + by1) / 2, bx1 - bx0, by1 - by0], axis=1)[keep]
                        cls_ids = cls_ids[keep]
                else:
                    # Slight zoom-out onto gray canvas
                    nw, nh = int(round(w * scale)), int(round(h * scale))
                    small = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)
                    canvas = np.full((h, w, 3), 114, dtype=np.uint8)
                    ox = random.randint(0, w - nw)
                    oy = random.randint(0, h - nh)
                    canvas[oy:oy + nh, ox:ox + nw] = small
                    im = canvas
                    if len(boxes):
                        boxes[:, 0] = (boxes[:, 0] * nw + ox) / w
                        boxes[:, 1] = (boxes[:, 1] * nh + oy) / h
                        boxes[:, 2] = boxes[:, 2] * (nw / w)
                        boxes[:, 3] = boxes[:, 3] * (nh / h)

            # Photometric brightness/contrast/saturation jitter
            if random.random() < 0.7:
                alpha = random.uniform(0.8, 1.2)
                beta = random.uniform(-18, 18)
                im = np.clip(im.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
            if random.random() < 0.5:
                hsv = cv2.cvtColor(im, cv2.COLOR_RGB2HSV).astype(np.float32)
                hsv[..., 1] = np.clip(hsv[..., 1] * random.uniform(0.75, 1.25), 0, 255)
                im = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)

        im = cv2.resize(im, (self.imgsz, self.imgsz), interpolation=cv2.INTER_LINEAR)
        tensor = torch.from_numpy(np.ascontiguousarray(im)).permute(2, 0, 1).float() / 255.0

        mask = torch.zeros(self.num_classes, dtype=torch.float32)
        mask[it["ann"]] = 1.0

        target = {
            "class_labels": torch.from_numpy(cls_ids.astype(np.int64)),
            "boxes": torch.from_numpy(boxes.astype(np.float32)),
            "class_mask": mask,
            "image_path": str(it["image"]),
        }
        return tensor, target


def collate_fn(batch):
    imgs = torch.stack([b[0] for b in batch])
    targets = [b[1] for b in batch]
    return imgs, targets


class ModelEMA:
    def __init__(self, model: nn.Module, decay: float = 0.9995) -> None:
        self.ema = copy.deepcopy(model).eval()
        for p in self.ema.parameters():
            p.requires_grad_(False)
        self.decay = decay
        self.updates = 0

    @torch.no_grad()
    def update(self, model: nn.Module) -> None:
        self.updates += 1
        d = self.decay * (1.0 - math.exp(-self.updates / 2000.0))
        msd = model.state_dict()
        for k, v in self.ema.state_dict().items():
            if v.dtype.is_floating_point:
                v.mul_(d).add_(msd[k].detach(), alpha=1.0 - d)


@torch.no_grad()
def predict_dfine(model: nn.Module, paths: list[Path], imgsz: int = 640, batch_size: int = 16,
                  conf_thresh: float = 0.001, class_id: int = 0) -> dict[str, list]:
    model.eval()
    res: dict[str, list] = {}
    for i0 in range(0, len(paths), batch_size):
        chunk = paths[i0:i0 + batch_size]
        ims = []
        for p in chunk:
            im = cv2.imread(str(p), cv2.IMREAD_COLOR)
            im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
            im = cv2.resize(im, (imgsz, imgsz), interpolation=cv2.INTER_LINEAR)
            ims.append(im)
        x = torch.from_numpy(np.stack(ims)).permute(0, 3, 1, 2).to("cuda", dtype=torch.float32) / 255.0
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            out = model(pixel_values=x)
        probs = out.logits.float().sigmoid()[:, :, class_id]  # (B, Q)
        boxes = out.pred_boxes.float()  # (B, Q, 4) normalized cxcywh
        x1 = (boxes[..., 0] - boxes[..., 2] / 2).clamp(0.0, 1.0)
        y1 = (boxes[..., 1] - boxes[..., 3] / 2).clamp(0.0, 1.0)
        x2 = (boxes[..., 0] + boxes[..., 2] / 2).clamp(0.0, 1.0)
        y2 = (boxes[..., 1] + boxes[..., 3] / 2).clamp(0.0, 1.0)
        xyxy = torch.stack([x1, y1, x2, y2], dim=-1).cpu().numpy()
        sc = probs.cpu().numpy()
        for p, bx, s in zip(chunk, xyxy, sc):
            keep = s >= conf_thresh
            order = np.argsort(-s[keep])
            bx_k = bx[keep][order]
            s_k = s[keep][order]
            res[str(p)] = [[float(b[0]), float(b[1]), float(b[2]), float(b[3]), float(c)]
                           for b, c in zip(bx_k, s_k)]
    return res


def eval_on_val(model: nn.Module, v2_split: Path, v3_split: Path, neg_dir: Path, imgsz: int) -> dict:
    v2val = {r["image"] for r in csv.DictReader(open(v2_split / "sources.csv")) if r["split"] == "val"}
    rows = [r for r in csv.DictReader(open(v3_split / "sources.csv")) if r["split"] == "val"]
    val = {str(v3_split / "val" / "images" / r["image"]): r["source"] for r in rows}
    gts = {p: read_boxes(v3_split / "val" / "labels" / (Path(p).stem + ".txt")) for p in val}
    common = [p for p in val if Path(p).name in v2val and len(gts[p])]
    neg = {p: f"{val[p]} empty" for p in val if len(gts[p]) == 0}
    for r in csv.DictReader(open(neg_dir / "negatives.csv")):
        if r["split"] == "val" and r["source"] != "BharatPotHole":
            neg[str(neg_dir / "val" / "images" / r["image"])] = f"{r['source']} {r['kind']}"
    paths = [Path(p) for p in sorted(set(common) | set(neg))]
    preds = predict_dfine(model, paths, imgsz=imgsz, batch_size=16, conf_thresh=0.001, class_id=0)
    pv = pothole_scores(common, gts, val, preds, 0.0)
    fa = false_alarms(neg, preds, 0.0)["ALL"]
    tps, confs, npos = [], [], 0
    for img in common:
        pr = np.array(preds.get(img, []), dtype=float).reshape(-1, 5)
        if len(pr):
            pr = pr[np.argsort(-pr[:, 4])]
        g = gts[img]
        tp, keep = match(pr, g, 0.0)
        npos += len(g)
        tps += tp[keep].tolist()
        confs += pr[keep, 4].tolist()
    sap = step_ap(np.array(tps), np.array(confs), npos)
    return {
        "AP50": pv["ALL"]["AP50"],
        "stepAP50": round(sap, 4),
        "recall_025": pv["ALL"]["conf0.25"]["recall"],
        "precision_025": pv["ALL"]["conf0.25"]["precision"],
        "fa_025": fa["conf0.25"]["share_flagged"],
        "fa_045": fa["conf0.45"]["share_flagged"],
        "per_source": {k: v["AP50"] for k, v in pv.items() if k != "ALL"},
    }


def main(a: argparse.Namespace) -> int:
    random.seed(a.seed)
    np.random.seed(a.seed)
    torch.manual_seed(a.seed)

    repo = Path(a.repo_root).resolve()
    split = (repo / a.split).resolve()
    out = (repo / a.out).resolve()
    (out / "weights").mkdir(parents=True, exist_ok=True)

    stop_flag = [False]
    def on_sig(signum, _frame):
        print(f"\nReceived signal {signum}; will checkpoint and exit cleanly after current step...", flush=True)
        stop_flag[0] = True
    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGTERM, on_sig)

    model = DFineForObjectDetection.from_pretrained(
        a.model_id,
        num_labels=len(NAMES),
        id2label={i: n for i, n in enumerate(NAMES)},
        label2id={n: i for i, n in enumerate(NAMES)},
        ignore_mismatched_sizes=True,
    ).cuda()
    criterion = PartialLabelDFineLoss(model.config).cuda()

    if a.eval_only:
        ckpt = torch.load(out / "weights" / "best.pt", map_location="cuda", weights_only=False)
        model.load_state_dict(ckpt["ema"])
        # Save predictions on eval_false_alarms test + negative set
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
        preds = predict_dfine(model, paths, imgsz=a.imgsz, batch_size=16, conf_thresh=0.001, class_id=0)
        pred_file = repo / a.pred_out
        pred_file.parent.mkdir(parents=True, exist_ok=True)
        pred_file.write_text(json.dumps({"weights": str(out / "weights" / "best.pt"), "imgsz": a.imgsz, "preds": preds}))
        print(f"Wrote predictions ({len(preds)} images) -> {pred_file}")
        return 0

    train_items = load_split_items(split, "train")
    ds = RoadDamageDataset(train_items, imgsz=a.imgsz, train=True, num_classes=len(NAMES))
    loader = DataLoader(ds, batch_size=a.batch, shuffle=True, num_workers=a.workers,
                        pin_memory=False, collate_fn=collate_fn, drop_last=True)

    backbone_params = [p for n, p in model.named_parameters() if "backbone" in n and p.requires_grad]
    other_params = [p for n, p in model.named_parameters() if "backbone" not in n and p.requires_grad]
    optimizer = torch.optim.AdamW(
        [{"params": backbone_params, "lr": a.lr_backbone},
         {"params": other_params, "lr": a.lr}],
        weight_decay=a.weight_decay,
    )

    total_opt_steps = max(1, (len(loader) // a.grad_accum) * a.epochs)
    warmup_steps = max(1, len(loader) // a.grad_accum)

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = (step - warmup_steps) / max(1, total_opt_steps - warmup_steps)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    ema = ModelEMA(model, decay=0.9995)

    start_epoch = 1
    best_score = -1.0
    opt_step = 0
    csv_path = out / "results.csv"
    last_ckpt = out / "weights" / "last.pt"

    if a.resume and last_ckpt.exists():
        ckpt = torch.load(last_ckpt, map_location="cuda", weights_only=False)
        model.load_state_dict(ckpt["model"])
        ema.ema.load_state_dict(ckpt["ema"])
        ema.updates = ckpt.get("ema_updates", 0)
        optimizer.load_state_dict(ckpt["optimizer"])
        scheduler.load_state_dict(ckpt["scheduler"])
        start_epoch = ckpt["epoch"] + 1
        best_score = ckpt.get("best_score", -1.0)
        opt_step = ckpt.get("opt_step", 0)
        print(f"Resumed from {last_ckpt} at epoch {start_epoch}, best_score={best_score:.4f}", flush=True)

    if not csv_path.exists():
        csv_path.write_text("epoch,train_loss,val_AP50,val_stepAP50,val_P025,val_R025,val_FA025,val_FA045,elapsed_s\n")

    print(f"Training {a.model_id} on {len(ds)} images ({len(loader)} batches/ep, bs={a.batch}x{a.grad_accum}), "
          f"{a.epochs} epochs, imgsz={a.imgsz}", flush=True)

    no_improve = 0
    for epoch in range(start_epoch, a.epochs + 1):
        t_ep = time.time()
        model.train()
        running_loss = 0.0
        n_steps = 0
        optimizer.zero_grad(set_to_none=True)

        for step, (imgs, targets) in enumerate(loader, 1):
            imgs = imgs.cuda(non_blocking=True)
            t_gpu = [{
                "class_labels": t["class_labels"].cuda(non_blocking=True),
                "boxes": t["boxes"].cuda(non_blocking=True),
                "class_mask": t["class_mask"].cuda(non_blocking=True),
            } for t in targets]

            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                outputs = model.model(pixel_values=imgs, labels=t_gpu)
                denoising_meta_values = outputs.denoising_meta_values
                outputs_class = outputs.intermediate_logits
                outputs_coord = outputs.intermediate_reference_points
                loss, _ = compute_partial_dfine_loss(
                    criterion,
                    outputs_class[:, -1],
                    t_gpu,
                    outputs_coord[:, -1],
                    model.config,
                    outputs_class,
                    outputs_coord,
                    enc_topk_logits=outputs.enc_topk_logits,
                    enc_topk_bboxes=outputs.enc_topk_bboxes,
                    denoising_meta_values=denoising_meta_values,
                    predicted_corners=outputs.intermediate_predicted_corners,
                    initial_reference_points=outputs.initial_reference_points,
                )
                loss_scaled = loss / a.grad_accum

            loss_scaled.backward()
            running_loss += float(loss.item())
            n_steps += 1

            if step % a.grad_accum == 0 or step == len(loader):
                nn.utils.clip_grad_norm_(model.parameters(), 0.1)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
                scheduler.step()
                ema.update(model)
                opt_step += 1

            if step % 250 == 0 or step == len(loader):
                print(f"  ep {epoch}/{a.epochs} step {step}/{len(loader)} loss={running_loss/n_steps:.4f} "
                      f"lr={optimizer.param_groups[1]['lr']:.2e}", flush=True)

            if stop_flag[0]:
                break

        if stop_flag[0]:
            torch.save({
                "epoch": epoch - 1,
                "model": model.state_dict(),
                "ema": ema.ema.state_dict(),
                "ema_updates": ema.updates,
                "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(),
                "best_score": best_score,
                "opt_step": opt_step,
            }, last_ckpt)
            print(f"Stopped mid-epoch; saved checkpoint -> {last_ckpt}", flush=True)
            return 130

        val_m = eval_on_val(ema.ema, repo / a.v2_split, repo / a.v3_split, repo / a.negatives, a.imgsz)
        dt = time.time() - t_ep
        avg_loss = running_loss / max(1, n_steps)
        print(
            f"[ep {epoch:2d}/{a.epochs}] loss={avg_loss:.4f} val_AP50={val_m['AP50']:.4f} "
            f"stepAP50={val_m['stepAP50']:.4f} P@0.25={val_m['precision_025']:.3f} "
            f"R@0.25={val_m['recall_025']:.3f} FA@0.25={val_m['fa_025']*100:.1f}% "
            f"FA@0.45={val_m['fa_045']*100:.1f}% ({dt:.0f}s)",
            flush=True,
        )
        print("  per-source val AP50:", " ".join(f"{k[:6]}={v:.3f}" for k, v in val_m["per_source"].items()), flush=True)

        with open(csv_path, "a") as f:
            f.write(
                f"{epoch},{avg_loss:.4f},{val_m['AP50']:.4f},{val_m['stepAP50']:.4f},"
                f"{val_m['precision_025']:.4f},{val_m['recall_025']:.4f},"
                f"{val_m['fa_025']:.4f},{val_m['fa_045']:.4f},{dt:.1f}\n"
            )

        state = {
            "epoch": epoch,
            "model": model.state_dict(),
            "ema": ema.ema.state_dict(),
            "ema_updates": ema.updates,
            "optimizer": optimizer.state_dict(),
            "scheduler": scheduler.state_dict(),
            "best_score": max(best_score, val_m["stepAP50"]),
            "opt_step": opt_step,
            "val": val_m,
        }
        torch.save(state, last_ckpt)

        if val_m["stepAP50"] > best_score:
            best_score = val_m["stepAP50"]
            torch.save(state, out / "weights" / "best.pt")
            no_improve = 0
            print(f"  -> new best stepAP50={best_score:.4f} saved to best.pt", flush=True)
        else:
            no_improve += 1
            if a.patience and no_improve >= a.patience:
                print(f"Early stopping after {a.patience} epochs without val stepAP50 improvement.", flush=True)
                break

    (out / ".done").write_text("ok\n")
    print(f"Training complete. Best val stepAP50={best_score:.4f} -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v5_mc_1280")
    p.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    p.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--out", default="runs/dfine_m_v5mc")
    p.add_argument("--model-id", default="ustc-community/dfine-medium-obj2coco")
    p.add_argument("--epochs", type=int, default=16)
    p.add_argument("--patience", type=int, default=6)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--grad-accum", type=int, default=2)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--lr-backbone", type=float, default=2e-5)
    p.add_argument("--weight-decay", type=float, default=1e-4)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--eval-only", action="store_true")
    p.add_argument("--pred-out", default="runs/eval_false_alarms/preds_dfine_m_v5mc.json")
    raise SystemExit(main(p.parse_args()))
