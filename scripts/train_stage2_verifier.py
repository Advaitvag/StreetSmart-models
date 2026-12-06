#!/usr/bin/env python3
"""Train a fast Stage-2 dual-crop pothole verifier on Stage-1 proposals.

Combines:
  1. Stage-1 candidate proposals from ``proposals_train.jsonl`` (``tp``=1, ``neg_fp``=0)
  2. Explicit non-pothole road-damage / marking boxes from ``clean_split_v5_mc_1280``
     (classes 1..6: cracks, alligator cracks, road markings/manholes, erosion)
     verified not to overlap any pothole box (IoU < 0.05).

Each candidate is encoded with two streams through a shared ``timm`` backbone:
  * **Zoom crop** (clean RGB, padded around candidate box) -> local rim/texture
  * **Wide context crop** (full frame resized, candidate box outlined in red) -> road context
plus a small 4D box-geometry embedding ``[cx, cy, log(w), log(h)]``.

No ``stage1_conf`` is fed into the Stage-2 network during training so Stage 2
learns purely visual discrimination; score fusion with Stage 1 is tuned cleanly
afterward on ``val`` in ``scripts/eval_stage2_pipeline.py``.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import random
import time
from pathlib import Path

import cv2
import numpy as np
import timm
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset


IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


def box_iou_1_to_n(box: np.ndarray, others: np.ndarray) -> float:
    if len(others) == 0:
        return 0.0
    ix1 = np.maximum(box[0], others[:, 0])
    iy1 = np.maximum(box[1], others[:, 1])
    ix2 = np.minimum(box[2], others[:, 2])
    iy2 = np.minimum(box[3], others[:, 3])
    inter = np.maximum(0.0, ix2 - ix1) * np.maximum(0.0, iy2 - iy1)
    ab = max(1e-12, (box[2] - box[0]) * (box[3] - box[1]))
    ao = np.maximum(1e-12, (others[:, 2] - others[:, 0]) * (others[:, 3] - others[:, 1]))
    return float((inter / (ab + ao - inter + 1e-12)).max())


def load_mc_hard_negatives(v5_split: Path, min_area: float = 0.0005, max_items: int = 8000) -> list[dict]:
    """Load non-pothole road-damage / marking boxes from v5_mc train."""
    items: list[dict] = []
    sources_csv = v5_split / "sources.csv"
    if not sources_csv.exists():
        return items
    for r in csv.DictReader(open(sources_csv)):
        if r["split"] != "train":
            continue
        img = (v5_split / "train" / "images" / r["image"]).resolve()
        lbl = v5_split / "train" / "labels" / f"{Path(r['image']).stem}.txt"
        if not lbl.exists():
            continue
        pos_boxes, neg_boxes = [], []
        for ln in lbl.read_text().splitlines():
            v = ln.split()
            if len(v) < 5:
                continue
            cls_id = int(float(v[0]))
            cx, cy, w, h = map(float, v[1:5])
            xyxy = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
            if cls_id == 0:
                pos_boxes.append(xyxy)
            elif w * h >= min_area:
                neg_boxes.append((cls_id, xyxy))
        if not neg_boxes:
            continue
        pos_arr = np.array(pos_boxes, dtype=float).reshape(-1, 4)
        for cls_id, xyxy in neg_boxes:
            b = np.array(xyxy, dtype=float)
            if box_iou_1_to_n(b, pos_arr) < 0.05:
                items.append({
                    "image": str(img),
                    "source": r["source"],
                    "box": [float(np.clip(x, 0.0, 1.0)) for x in xyxy],
                    "label": 0,
                    "kind": f"v5mc_cls{cls_id}",
                })
    if len(items) > max_items:
        random.Random(0).shuffle(items)
        items = items[:max_items]
    return items


def make_dual_crops(
    im_rgb: np.ndarray,
    box: list[float],
    crop_size: int = 224,
    jitter: float = 0.0,
    draw_zoom_box: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (zoom_rgb, wide_rgb, geom_vec) for normalized xyxy box."""
    h, w = im_rgb.shape[:2]
    x1, y1, x2, y2 = [float(np.clip(v, 0.0, 1.0)) for v in box[:4]]
    bw, bh = max(x2 - x1, 0.005), max(y2 - y1, 0.005)
    if jitter > 0.0:
        cx = (x1 + x2) * 0.5 + random.uniform(-jitter, jitter) * bw
        cy = (y1 + y2) * 0.5 + random.uniform(-jitter, jitter) * bh
        jw = bw * random.uniform(1.0 - jitter, 1.0 + jitter)
        jh = bh * random.uniform(1.0 - jitter, 1.0 + jitter)
        x1, y1 = float(np.clip(cx - jw * 0.5, 0.0, 0.99)), float(np.clip(cy - jh * 0.5, 0.0, 0.99))
        x2, y2 = float(np.clip(cx + jw * 0.5, x1 + 0.005, 1.0)), float(np.clip(cy + jh * 0.5, y1 + 0.005, 1.0))
        bw, bh = x2 - x1, y2 - y1

    px1, py1 = max(0, min(w - 2, int(round(x1 * w)))), max(0, min(h - 2, int(round(y1 * h))))
    px2, py2 = max(px1 + 1, min(w - 1, int(round(x2 * w)))), max(py1 + 1, min(h - 1, int(round(y2 * h))))

    pbw, pbh = max(px2 - px1, 12), max(py2 - py1, 12)
    pad = max(int(0.65 * max(pbw, pbh)), 24)
    cx1, cy1 = max(0, px1 - pad), max(0, py1 - pad)
    cx2, cy2 = min(w, px2 + pad), min(h, py2 + pad)
    crop = im_rgb[cy1:cy2, cx1:cx2]
    if draw_zoom_box:
        crop = crop.copy()
        ch, cw = crop.shape[:2]
        # Draw 1px box just OUTSIDE the candidate box so interior pixels remain untouched
        bx1 = max(0, (px1 - cx1) - 1)
        by1 = max(0, (py1 - cy1) - 1)
        bx2 = min(cw - 1, (px2 - cx1) + 1)
        by2 = min(ch - 1, (py2 - cy1) + 1)
        cv2.rectangle(crop, (bx1, by1), (bx2, by2), (255, 0, 0), max(1, min(ch, cw) // 160))
    zoom = cv2.resize(crop, (crop_size, crop_size), interpolation=cv2.INTER_AREA)

    # Wide frame with candidate box outlined in red so context stream knows location
    wide = cv2.resize(im_rgb, (crop_size, crop_size), interpolation=cv2.INTER_AREA)
    rx1, ry1 = int(round(x1 * (crop_size - 1))), int(round(y1 * (crop_size - 1)))
    rx2, ry2 = max(rx1 + 1, int(round(x2 * (crop_size - 1)))), max(ry1 + 1, int(round(y2 * (crop_size - 1))))
    cv2.rectangle(wide, (rx1, ry1), (rx2, ry2), (255, 0, 0), 2)

    geom = np.array(
        [
            (x1 + x2) * 0.5,
            (y1 + y2) * 0.5,
            math.log(max(bw, 1e-4)),
            math.log(max(bh, 1e-4)),
        ],
        dtype=np.float32,
    )
    return zoom, wide, geom


class Stage2ProposalDataset(Dataset):
    def __init__(self, items: list[dict], crop_size: int = 224, train: bool = True, draw_zoom_box: bool = False):
        self.items = items
        self.crop_size = crop_size
        self.train = train
        self.draw_zoom_box = draw_zoom_box
        self._mean = np.array(IMAGENET_MEAN, dtype=np.float32).reshape(1, 1, 3)
        self._std = np.array(IMAGENET_STD, dtype=np.float32).reshape(1, 1, 3)

    def __len__(self) -> int:
        return len(self.items)

    def _norm(self, img: np.ndarray) -> torch.Tensor:
        x = (img.astype(np.float32) / 255.0 - self._mean) / self._std
        return torch.from_numpy(np.ascontiguousarray(x.transpose(2, 0, 1)))

    def __getitem__(self, idx: int):
        it = self.items[idx]
        im = cv2.imread(it["image"], cv2.IMREAD_COLOR)
        if im is None:
            raise RuntimeError(f"cannot read {it['image']}")
        im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
        box = list(it["box"])

        if self.train and random.random() < 0.5:
            im = im[:, ::-1].copy()
            box = [1.0 - box[2], box[1], 1.0 - box[0], box[3]]

        zoom, wide, geom = make_dual_crops(
            im,
            box,
            crop_size=self.crop_size,
            jitter=0.05 if self.train else 0.0,
            draw_zoom_box=self.draw_zoom_box,
        )

        if self.train and random.random() < 0.5:
            gain = random.uniform(0.82, 1.18)
            bias = random.uniform(-12.0, 12.0)
            zoom = np.clip(zoom.astype(np.float32) * gain + bias, 0, 255).astype(np.uint8)
            wide = np.clip(wide.astype(np.float32) * gain + bias, 0, 255).astype(np.uint8)

        return (
            self._norm(zoom),
            self._norm(wide),
            torch.from_numpy(geom),
            torch.tensor(float(it["label"]), dtype=torch.float32),
        )


class DualCropVerifier(nn.Module):
    def __init__(
        self,
        backbone_name: str = "convnext_small.fb_in22k_ft_in1k",
        pretrained: bool = True,
        pool_patches: bool = False,
        head_dim: int = 256,
        freeze_below: int = 0,
    ):
        super().__init__()
        self.backbone = timm.create_model(backbone_name, pretrained=pretrained, num_classes=0)
        self.pool_patches = pool_patches
        self.freeze_below = freeze_below
        dim = self.backbone.num_features
        stream_dim = dim * 2 if pool_patches else dim
        self.geom_net = nn.Sequential(
            nn.Linear(4, 32),
            nn.GELU(),
        )
        self.head = nn.Sequential(
            nn.LayerNorm(stream_dim * 2 + 32),
            nn.Dropout(0.35 if pool_patches else 0.3),
            nn.Linear(stream_dim * 2 + 32, head_dim),
            nn.GELU(),
            nn.Dropout(0.25 if pool_patches else 0.2),
            nn.Linear(head_dim, 1),
        )

    def _encode_stream(self, x: torch.Tensor) -> torch.Tensor:
        base = self.backbone.base_model.model if hasattr(self.backbone, "base_model") else self.backbone
        if not self.pool_patches and self.freeze_below <= 0:
            return self.backbone(x)

        if self.freeze_below > 0 and hasattr(base, "blocks"):
            with torch.no_grad():
                x = base.patch_embed(x)
                x, rot = base._pos_embed(x)
                x = base.norm_pre(x)
                for i in range(self.freeze_below):
                    r = rot[i] if getattr(base, "rope_mixed", False) and rot is not None else rot
                    x = base.blocks[i](x, rope=r)
            x = x.detach()
            for i in range(self.freeze_below, len(base.blocks)):
                r = rot[i] if getattr(base, "rope_mixed", False) and rot is not None else rot
                x = base.blocks[i](x, rope=r)
            feats = base.norm(x)
        else:
            feats = base.forward_features(x)

        if self.pool_patches:
            n_pre = int(getattr(base, "num_prefix_tokens", 1))
            cls_tok = feats[:, 0]
            patch_mean = feats[:, n_pre:].mean(dim=1)
            return torch.cat([cls_tok, patch_mean], dim=-1)
        return base.forward_head(feats)

    def forward(self, zoom: torch.Tensor, wide: torch.Tensor, geom: torch.Tensor) -> torch.Tensor:
        fz = self._encode_stream(zoom)
        fw = self._encode_stream(wide)
        fg = self.geom_net(geom)
        return self.head(torch.cat([fz, fw, fg], dim=-1)).squeeze(-1)


def roc_auc_and_ap(y_true: np.ndarray, y_score: np.ndarray) -> tuple[float, float]:
    order = np.argsort(-y_score)
    yt = y_true[order]
    npos = int((yt == 1).sum())
    nneg = int((yt == 0).sum())
    if npos == 0 or nneg == 0:
        return float("nan"), float("nan")
    tp = np.cumsum(yt == 1)
    fp = np.cumsum(yt == 0)
    tpr = tp / npos
    fpr = fp / nneg
    auroc = float(np.trapezoid(np.concatenate([[0.0], tpr, [1.0]]), np.concatenate([[0.0], fpr, [1.0]])))
    prec = tp / np.maximum(tp + fp, 1e-12)
    mrec = np.concatenate([[0.0], tpr, [1.0]])
    mpre = np.flip(np.maximum.accumulate(np.flip(np.concatenate([[1.0], prec, [0.0]]))))
    ap = float(np.trapezoid(np.interp(np.linspace(0, 1, 101), mrec, mpre), np.linspace(0, 1, 101)))
    return auroc, ap


@torch.no_grad()
def evaluate_proposals(model: nn.Module, loader: DataLoader, device: torch.device) -> dict[str, float]:
    model.eval()
    probs, labels = [], []
    for zoom, wide, geom, y in loader:
        zoom, wide, geom = zoom.to(device, non_blocking=True), wide.to(device, non_blocking=True), geom.to(device, non_blocking=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            logits = model(zoom, wide, geom)
        probs.append(logits.float().sigmoid().cpu().numpy())
        labels.append(y.numpy())
    p = np.concatenate(probs)
    y = np.concatenate(labels)
    auroc, ap = roc_auc_and_ap(y, p)
    pos_m = y == 1
    neg_m = y == 0
    return {
        "auroc": round(auroc, 4),
        "ap": round(ap, 4),
        "tp_keep_05": round(float((p[pos_m] >= 0.5).mean()), 4),
        "neg_rej_05": round(float((p[neg_m] < 0.5).mean()), 4),
        "tp_keep_03": round(float((p[pos_m] >= 0.3).mean()), 4),
        "neg_rej_03": round(float((p[neg_m] < 0.3).mean()), 4),
    }


def export_clean_state_dict(model: DualCropVerifier) -> dict[str, torch.Tensor]:
    """Return a plain DualCropVerifier state_dict (merging LoRA deltas if present)."""
    if not hasattr(model.backbone, "merge_and_unload"):
        return {k: v.detach().cpu() for k, v in model.state_dict().items()}
    merged_bb = copy.deepcopy(model.backbone).cpu().merge_and_unload()
    out: dict[str, torch.Tensor] = {}
    for k, v in merged_bb.state_dict().items():
        out[f"backbone.{k}"] = v.detach().cpu()
    for k, v in model.geom_net.state_dict().items():
        out[f"geom_net.{k}"] = v.detach().cpu()
    for k, v in model.head.state_dict().items():
        out[f"head.{k}"] = v.detach().cpu()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proposals-dir", default="runs/stage1_proposals_stage1_recall_v3neg-yolo26m")
    ap.add_argument("--v5-split", default="datasets/clean_split_v5_mc_1280")
    ap.add_argument("--out", default="runs/stage2_convnext_s")
    ap.add_argument("--backbone", default="convnext_small.fb_in22k_ft_in1k")
    ap.add_argument("--crop-size", type=int, default=224)
    ap.add_argument("--pool-patches", action="store_true", help="Concat CLS + mean(patch tokens) for ViT backbones")
    ap.add_argument("--head-dim", type=int, default=256)
    ap.add_argument("--freeze-below", type=int, default=0, help="Run blocks < N under no_grad to save VRAM/time")
    ap.add_argument("--lora-rank", type=int, default=0, help="Apply PEFT LoRA to ViT blocks >= freeze-below")
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--lora-dropout", type=float, default=0.05)
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--grad-accum", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--backbone-lr-mult", type=float, default=0.3)
    ap.add_argument("--weight-decay", type=float, default=1e-2)
    ap.add_argument("--pos-weight", type=float, default=1.2)
    ap.add_argument("--max-mc-neg", type=int, default=8000)
    ap.add_argument("--draw-zoom-box", action="store_true")
    ap.add_argument("--eval-mid-epoch", action="store_true", help="Also run val at 50%% of each epoch")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    pdir = Path(args.proposals_dir).resolve()
    out = Path(args.out).resolve()
    (out / "weights").mkdir(parents=True, exist_ok=True)

    train_props = [json.loads(ln) for ln in open(pdir / "proposals_train.jsonl")]
    train_props = [r for r in train_props if r["label"] in (0, 1)]
    val_props = [json.loads(ln) for ln in open(pdir / "proposals_val.jsonl")]
    val_props = [r for r in val_props if r["label"] in (0, 1)]

    mc_negs = load_mc_hard_negatives(Path(args.v5_split).resolve(), max_items=args.max_mc_neg) if args.max_mc_neg > 0 else []
    train_items = train_props + mc_negs
    n_pos = sum(1 for r in train_items if r["label"] == 1)
    n_neg = sum(1 for r in train_items if r["label"] == 0)
    print(f"Train items: {len(train_items)} (pos={n_pos}, neg={n_neg} [stage1_neg={sum(1 for r in train_props if r['label']==0)}, v5mc={len(mc_negs)}])")
    print(f"Val items:   {len(val_props)} (pos={sum(1 for r in val_props if r['label']==1)}, neg={sum(1 for r in val_props if r['label']==0)})")

    train_ds = Stage2ProposalDataset(train_items, crop_size=args.crop_size, train=True, draw_zoom_box=args.draw_zoom_box)
    val_ds = Stage2ProposalDataset(val_props, crop_size=args.crop_size, train=False, draw_zoom_box=args.draw_zoom_box)
    train_loader = DataLoader(train_ds, batch_size=args.batch, shuffle=True, num_workers=args.workers, pin_memory=True, drop_last=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch * 2, shuffle=False, num_workers=args.workers, pin_memory=True)

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = DualCropVerifier(
        args.backbone,
        pretrained=True,
        pool_patches=args.pool_patches,
        head_dim=args.head_dim,
        freeze_below=args.freeze_below,
    )
    if args.lora_rank > 0:
        from peft import LoraConfig, get_peft_model

        n_blocks = len(model.backbone.blocks)
        targets = [
            f"blocks.{i}.{suf}"
            for i in range(args.freeze_below, n_blocks)
            for suf in ("attn.qkv", "attn.proj", "mlp.fc1", "mlp.fc2")
        ]
        lora_cfg = LoraConfig(
            r=args.lora_rank,
            lora_alpha=args.lora_alpha,
            lora_dropout=args.lora_dropout,
            target_modules=targets,
            bias="none",
        )
        model.backbone = get_peft_model(model.backbone, lora_cfg)
        base = model.backbone.base_model.model
        for p in base.norm.parameters():
            p.requires_grad = True
    elif args.freeze_below > 0 and hasattr(model.backbone, "blocks"):
        for p in model.backbone.parameters():
            p.requires_grad = False
        for i in range(args.freeze_below, len(model.backbone.blocks)):
            for p in model.backbone.blocks[i].parameters():
                p.requires_grad = True
        for p in model.backbone.norm.parameters():
            p.requires_grad = True

    model = model.to(dev)
    bb_trainable = sum(p.numel() for n, p in model.named_parameters() if n.startswith("backbone.") and p.requires_grad)
    head_trainable = sum(p.numel() for n, p in model.named_parameters() if not n.startswith("backbone.") and p.requires_grad)
    total_params = sum(p.numel() for p in model.parameters())
    print(
        f"Model {args.backbone}: total={total_params:,} trainable_bb={bb_trainable:,} "
        f"trainable_head={head_trainable:,} (pool_patches={args.pool_patches}, freeze_below={args.freeze_below}, lora_r={args.lora_rank})",
        flush=True,
    )

    bb_params = [p for n, p in model.named_parameters() if n.startswith("backbone.") and p.requires_grad]
    head_params = [p for n, p in model.named_parameters() if not n.startswith("backbone.") and p.requires_grad]
    optimizer = torch.optim.AdamW(
        [
            {"params": bb_params, "lr": args.lr * args.backbone_lr_mult},
            {"params": head_params, "lr": args.lr},
        ],
        weight_decay=args.weight_decay,
    )
    accum = max(1, args.grad_accum)
    steps_per_ep = max(1, len(train_loader) // accum)
    total_steps = max(1, steps_per_ep * args.epochs)
    warmup = max(1, steps_per_ep // 2)

    def lr_fn(step: int) -> float:
        if step < warmup:
            return float(step + 1) / float(warmup)
        prog = (step - warmup) / max(1, total_steps - warmup)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_fn)
    pos_w = torch.tensor([args.pos_weight], device=dev)
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_w)

    csv_path = out / "results.csv"
    csv_path.write_text("epoch,train_loss,val_auroc,val_ap,tp_keep_05,neg_rej_05,tp_keep_03,neg_rej_03,elapsed_s\n")

    best_score = -1.0

    def run_val_and_save(tag_ep: float, avg_loss: float, dt: float) -> None:
        nonlocal best_score
        val_m = evaluate_proposals(model, val_loader, dev)
        score = 0.5 * val_m["auroc"] + 0.5 * val_m["ap"]
        print(
            f"[ep {tag_ep:.2f}/{args.epochs}] loss={avg_loss:.4f} AUROC={val_m['auroc']:.4f} AP={val_m['ap']:.4f} "
            f"TP@0.5={val_m['tp_keep_05']:.3f} negRej@0.5={val_m['neg_rej_05']:.3f} "
            f"TP@0.3={val_m['tp_keep_03']:.3f} negRej@0.3={val_m['neg_rej_03']:.3f} ({dt:.1f}s)",
            flush=True,
        )
        with open(csv_path, "a") as f:
            f.write(
                f"{tag_ep:.2f},{avg_loss:.5f},{val_m['auroc']},{val_m['ap']},"
                f"{val_m['tp_keep_05']},{val_m['neg_rej_05']},{val_m['tp_keep_03']},{val_m['neg_rej_03']},{dt:.1f}\n"
            )
        ckpt = {
            "epoch": tag_ep,
            "backbone": args.backbone,
            "crop_size": args.crop_size,
            "draw_zoom_box": args.draw_zoom_box,
            "pool_patches": args.pool_patches,
            "head_dim": args.head_dim,
            "model": export_clean_state_dict(model),
            "val": val_m,
        }
        torch.save(ckpt, out / "weights" / "last.pt")
        if score > best_score:
            best_score = score
            torch.save(ckpt, out / "weights" / "best.pt")
            print(f"  -> saved best.pt (score={best_score:.4f})", flush=True)
        model.train()

    mid_step = len(train_loader) // 2
    for epoch in range(1, args.epochs + 1):
        t0 = time.time()
        model.train()
        loss_sum, steps = 0.0, 0
        optimizer.zero_grad(set_to_none=True)
        for step, (zoom, wide, geom, y) in enumerate(train_loader, 1):
            zoom = zoom.to(dev, non_blocking=True)
            wide = wide.to(dev, non_blocking=True)
            geom = geom.to(dev, non_blocking=True)
            y = y.to(dev, non_blocking=True)
            # Light label smoothing (0.02)
            y_smooth = y * 0.96 + 0.02

            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                logits = model(zoom, wide, geom)
                loss = criterion(logits, y_smooth)
            (loss / accum).backward()

            if step % accum == 0 or step == len(train_loader):
                nn.utils.clip_grad_norm_(model.parameters(), 2.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)

            loss_sum += float(loss.item())
            steps += 1
            if step % 200 == 0 or step == len(train_loader):
                print(f"  ep {epoch}/{args.epochs} step {step}/{len(train_loader)} loss={loss_sum/steps:.4f}", flush=True)
            if args.eval_mid_epoch and step == mid_step:
                run_val_and_save(epoch - 0.5, loss_sum / max(1, steps), time.time() - t0)

        run_val_and_save(float(epoch), loss_sum / max(1, steps), time.time() - t0)

    (out / ".done").write_text("ok\n")
    print(f"Done. Best score={best_score:.4f} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
