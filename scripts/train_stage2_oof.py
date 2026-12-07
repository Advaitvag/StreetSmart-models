#!/usr/bin/env python3
"""Train the Stage-2 crop verifier on out-of-fold proposals, selected end to end.

Changes from ``train_stage2_verifier.py`` (same model/crops; it is imported):

* **Training data**: out-of-fold proposals (``harvest_oof_proposals.py``)
  instead of clean_v2's proposals on its own training images, plus boxes from
  the multi-class split v5_mc. Since 2026-12-06 (user decision: pothole, crack
  and road degradation are one class) its crack and erosion boxes
  (``--mc-positive-classes``, default 1,2,3,5,6) are positives and only road
  markings/manholes (4) stay negatives; earlier runs used all of them as
  negatives (``--mc-positive-classes ''``).
* **Selection**: the old crop val set held only true potholes and boxes on
  pothole-free frames (no false boxes on pothole images, the most common kind
  at test time), and its AUROC 0.98 did not predict the end-to-end gain. Here,
  after every epoch, the verifier scores ALL candidates of the real Stage-1
  model on the selection val set (``--stage1-val-preds``, boxes with
  conf >= ``--min-s1-conf``) and the epoch + fusion alpha
  (score = s1^alpha * s2^(1-alpha)) with the highest val pFROC (recall at
  1/2/4 false boxes per frame) is kept.
* **Report**: test once with the selected checkpoint, beside Stage 1 alone on
  the same candidates and the previous verifier (``--old-ckpt``) with its own
  val-selected alpha.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from budget_metrics import HEADER, budget_report, fmt_row  # noqa: E402
from eval_stage2_pipeline import InferenceCropDataset, fuse_scores  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402
from train_stage2_verifier import (  # noqa: E402
    DualCropVerifier,
    Stage2ProposalDataset,
    export_clean_state_dict,
    load_mc_hard_negatives,
)


def candidates(preds: dict, paths: list[str], min_conf: float) -> list[tuple[str, int, list[float]]]:
    return [(p, i, [float(v) for v in b[:5]]) for p in paths for i, b in enumerate(preds.get(p, []))
            if float(b[4]) >= min_conf]


@torch.no_grad()
def score(model: nn.Module, flat: list, crop: int, draw: bool, dev, bs: int = 64, workers: int = 4) -> dict:
    model.eval()
    dl = DataLoader(InferenceCropDataset(flat, crop_size=crop, draw_zoom_box=draw), batch_size=bs,
                    shuffle=False, num_workers=workers, pin_memory=True)
    s: list[float] = []
    for zoom, wide, geom in dl:
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            s.extend(model(zoom.to(dev), wide.to(dev), geom.to(dev)).float().sigmoid().cpu().tolist())
    out: dict[str, list] = {}
    for (p, _, b), s2 in zip(flat, s):
        out.setdefault(p, []).append(b[:5] + [float(s2)])
    return out


def load_model(path: Path, dev) -> tuple[nn.Module, int, bool]:
    ck = torch.load(path, map_location="cpu", weights_only=False)
    m = DualCropVerifier(ck["backbone"], pretrained=False, pool_patches=bool(ck.get("pool_patches", False)),
                         head_dim=int(ck.get("head_dim", 256))).to(dev).eval()
    m.load_state_dict(ck["model"])
    return m, int(ck.get("crop_size", 224)), bool(ck.get("draw_zoom_box", False))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proposals", default="runs/stage1_proposals_oof2/proposals_train.jsonl")
    ap.add_argument("--stage1-val-preds", required=True)
    ap.add_argument("--stage1-test-preds", required=True)
    ap.add_argument("--old-ckpt", default="runs/stage2_convnext_s_v2/weights/best.pt")
    ap.add_argument("--v5-split", default="datasets/clean_split_v5_mc_1280")
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--out", default="runs/stage2_oof_convnext_s")
    ap.add_argument("--backbone", default="convnext_small.fb_in22k_ft_in1k")
    ap.add_argument("--crop-size", type=int, default=224)
    ap.add_argument("--draw-zoom-box", action="store_true")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--backbone-lr-mult", type=float, default=0.3)
    ap.add_argument("--weight-decay", type=float, default=1e-2)
    ap.add_argument("--pos-weight", type=float, default=1.2)
    ap.add_argument("--max-mc-neg", type=int, default=8000, help="boxes taken from v5_mc (positive and negative)")
    ap.add_argument("--mc-positive-classes", default="1,2,3,5,6",
                    help="v5_mc classes used as positives (cracks, erosion); the others stay negatives")
    ap.add_argument("--max-s1-neg", type=int, default=40000)
    ap.add_argument("--min-s1-conf", type=float, default=0.005)
    ap.add_argument("--alphas", default="0.35,0.5,0.65,0.8")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    dev = torch.device("cuda")
    out = Path(args.out).resolve()
    (out / "weights").mkdir(parents=True, exist_ok=True)
    alphas = [float(a) for a in args.alphas.split(",")]

    props = [json.loads(ln) for ln in open(args.proposals)]
    pos = [r for r in props if r["label"] == 1]
    neg = [r for r in props if r["label"] == 0]
    if len(neg) > args.max_s1_neg:
        random.Random(args.seed).shuffle(neg)
        neg = neg[:args.max_s1_neg]
    mc = load_mc_hard_negatives(Path(args.v5_split).resolve(), max_items=args.max_mc_neg) if args.max_mc_neg else []
    mc_pos = {int(c) for c in args.mc_positive_classes.split(",") if c.strip()}
    for it in mc:
        if int(it["kind"][len("v5mc_cls"):]) in mc_pos:
            it["label"], it["kind"] = 1, it["kind"] + "_damage"
    train_items = pos + neg + mc
    kinds: dict[str, int] = {}
    for r in train_items:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print(f"train items {len(train_items)}: {kinds}", flush=True)

    v3, nd = Path(args.v3_split).resolve(), Path(args.negatives).resolve()
    vpos, vsrc, vgts, vneg = load_val_sets(v3, Path(args.v2_split).resolve(), nd)
    vneg = sorted(p for p, g in vneg.items() if not g.startswith("BharatPotHole"))
    tpos, tsrc, tgts, tneg_all = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
    tneg = sorted(p for p, g in tneg_all.items() if not g.startswith("BharatPotHole"))
    s1_val = json.loads(Path(args.stage1_val_preds).read_text())["preds"]
    s1_test = json.loads(Path(args.stage1_test_preds).read_text())["preds"]
    vflat = candidates(s1_val, sorted(set(vpos) | set(vneg)), args.min_s1_conf)
    tflat = candidates(s1_test, sorted(set(tpos) | set(tneg)), args.min_s1_conf)
    print(f"val candidates {len(vflat)}, test candidates {len(tflat)} (stage-1 conf >= {args.min_s1_conf})", flush=True)
    s1_val_cut = {p: [b for b in s1_val.get(p, []) if b[4] >= args.min_s1_conf] for p in s1_val}
    base_val = budget_report(s1_val_cut, vpos, vgts, vneg, 0.0, vsrc)
    print("stage-1 only on val candidates:\n" + HEADER + "\n" + fmt_row("stage1", base_val), flush=True)

    model = DualCropVerifier(args.backbone, pretrained=True).to(dev)
    bb = [p for n, p in model.named_parameters() if n.startswith("backbone.")]
    hd = [p for n, p in model.named_parameters() if not n.startswith("backbone.")]
    opt = torch.optim.AdamW([{"params": bb, "lr": args.lr * args.backbone_lr_mult}, {"params": hd, "lr": args.lr}],
                            weight_decay=args.weight_decay)
    ds = Stage2ProposalDataset(train_items, crop_size=args.crop_size, train=True, draw_zoom_box=args.draw_zoom_box)
    dl = DataLoader(ds, batch_size=args.batch, shuffle=True, num_workers=args.workers, pin_memory=True, drop_last=True)
    total = len(dl) * args.epochs
    warm = max(1, len(dl) // 2)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warm if s < warm else
        0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * min(1.0, (s - warm) / max(1, total - warm)))))
    crit = nn.BCEWithLogitsLoss(pos_weight=torch.tensor([args.pos_weight], device=dev))

    log = out / "results.csv"
    log.write_text("epoch,train_loss,best_alpha,val_pFROC,val_R@1,val_R@2,val_R@4,val_negflag@1,elapsed_s\n")
    best = {"pFROC": -1.0}
    for ep in range(1, args.epochs + 1):
        t0 = time.time()
        model.train()
        ls, n = 0.0, 0
        for step, (z, w, g, y) in enumerate(dl, 1):
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                loss = crit(model(z.to(dev), w.to(dev), g.to(dev)), y.to(dev) * 0.96 + 0.02)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
            sched.step()
            ls += float(loss.item())
            n += 1
            if step % 300 == 0:
                print(f"  ep {ep} step {step}/{len(dl)} loss={ls / n:.4f}", flush=True)
        raw = score(model, vflat, args.crop_size, args.draw_zoom_box, dev, workers=args.workers)
        res = {a: budget_report(fuse_scores(raw, a), vpos, vgts, vneg, 0.0, vsrc) for a in alphas}
        a_best = max(res, key=lambda a: res[a]["pFROC"])
        r = res[a_best]
        dt = time.time() - t0
        print(f"[ep {ep}] loss={ls / n:.4f} " + " ".join(f"a{a:g}:{res[a]['pFROC']:.4f}" for a in alphas)
              + f" | best a={a_best:g} pFROC={r['pFROC']:.4f} R@1={r['R@1']:.4f} (stage1 {base_val['pFROC']:.4f}) "
              f"negflag@1={r.get('negflag@1', 0):.3f} ({dt:.0f}s)", flush=True)
        with open(log, "a") as f:
            f.write(f"{ep},{ls / n:.5f},{a_best},{r['pFROC']:.5f},{r['R@1']:.5f},{r['R@2']:.5f},{r['R@4']:.5f},"
                    f"{r.get('negflag@1', 0):.4f},{dt:.0f}\n")
        ck = {"epoch": ep, "backbone": args.backbone, "crop_size": args.crop_size,
              "draw_zoom_box": args.draw_zoom_box, "pool_patches": False, "head_dim": 256,
              "model": export_clean_state_dict(model), "alpha": a_best, "val_pFROC": r["pFROC"]}
        torch.save(ck, out / "weights" / "last.pt")
        if r["pFROC"] > best["pFROC"]:
            best = {"pFROC": r["pFROC"], "epoch": ep, "alpha": a_best}
            torch.save(ck, out / "weights" / "best.pt")
            (out / "val_scored_best.json").write_text(json.dumps(raw))
            print(f"  -> best.pt (epoch {ep}, alpha {a_best:g})", flush=True)
    del model, opt
    torch.cuda.empty_cache()

    # ---- final report: new verifier (val-selected) vs old verifier vs stage 1 alone -----------
    report: dict = {"selected": best, "min_s1_conf": args.min_s1_conf, "stage1_val_preds": args.stage1_val_preds,
                    "val": {}, "test": {}}
    systems = {}
    newm, crop, draw = load_model(out / "weights" / "best.pt", dev)
    systems["new verifier (OOF)"] = (json.loads((out / "val_scored_best.json").read_text()),
                                     score(newm, tflat, crop, draw, dev, workers=args.workers), best["alpha"])
    del newm
    if args.old_ckpt and Path(args.old_ckpt).exists():
        oldm, crop, draw = load_model(Path(args.old_ckpt), dev)
        ov = score(oldm, vflat, crop, draw, dev, workers=args.workers)
        oa = max(alphas, key=lambda a: budget_report(fuse_scores(ov, a), vpos, vgts, vneg, 0.0)["pFROC"])
        systems[f"old verifier ({Path(args.old_ckpt).parent.parent.name})"] = (
            ov, score(oldm, tflat, crop, draw, dev, workers=args.workers), oa)
        del oldm
    s1_test_cut = {p: [b for b in s1_test.get(p, []) if b[4] >= args.min_s1_conf] for p in s1_test}

    print("\n======== VAL ========\n" + HEADER)
    report["val"]["stage1 only"] = base_val
    print(fmt_row("stage1 only", base_val))
    for name, (v, _, a) in systems.items():
        r = budget_report(fuse_scores(v, a), vpos, vgts, vneg, 0.0, vsrc)
        report["val"][f"{name} a={a:g}"] = r
        print(fmt_row(f"{name} a={a:g}", r))
    phone = lambda p: "signal-" in Path(p).name  # noqa: E731
    for sname, (pp, ma) in {"all": (tpos, 0.0), "without_phone_recordings": ([p for p in tpos if not phone(p)], 0.0),
                            "ignore_below_0.0005": (tpos, 0.0005)}.items():
        print(f"\n======== TEST | {sname} ========\n" + HEADER)
        report["test"][sname] = {"stage1 only": budget_report(s1_test_cut, pp, tgts, tneg, ma, tsrc)}
        print(fmt_row("stage1 only", report["test"][sname]["stage1 only"]))
        for name, (_, t, a) in systems.items():
            r = budget_report(fuse_scores(t, a), pp, tgts, tneg, ma, tsrc)
            report["test"][sname][f"{name} a={a:g}"] = r
            print(fmt_row(f"{name} a={a:g}", r))
    print("\nTest R@1 per source:")
    for k, r in report["test"]["all"].items():
        print(f"  {k:40s} " + " ".join(f"{s[:10]}={v:.2f}" for s, v in r["src_R@1"].items()))
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    (out / ".done").write_text("ok\n")
    print(f"-> {out / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
