#!/usr/bin/env python3
"""Locate-and-edit the pothole-score layer of a YOLO26 detector.

YOLO26's NMS-free (one2one) head scores every anchor at scale s as
``sigmoid(w_s . f + b_s)``, where f is the 256-channel input of the last 1x1
conv ``model.23.one2one_cv3.{s}.2`` (768 weights + 3 biases in total). This
script asks whether those 256 features already separate real potholes from the
model's false alarms on pothole-free road (manholes, markings, shadows,
cracks), and if so writes that separation into the score layer:

    w_s' = w_s + alpha * u_s,   b_s' = b_s + alpha * c_s

where (u_s, c_s) is a logistic-regression probe on f. Nothing else changes, so
the edited model has the same size and speed.

Steps (``all`` runs them in order):

* ``extract``: run the model once over the probe-fitting images and the val
  images, keep every detection with conf >= --min-conf together with its
  256-d feature, logit and scale, and label it: 1 = matches a labelled pothole
  (IoU >= 0.5), 0 = box on a pothole-free frame, -1 = unmatched box on a
  pothole image (may be an unlabelled pothole; not used). A few low-score
  background anchors per image are kept too (label 0, flagged bg).
* ``fit``: per scale, fit the probe on the fitting set, then report on val how
  well the model's own logit, the probe, and logit + alpha * probe separate
  real potholes from false alarms (AUC; false-alarm boxes kept at 90% of the
  potholes).
* ``write``: save edited checkpoints for each variant and alpha.

Fitting images (never val or test; the base model clean_v2 never trained on
the pothole-free ones): pothole images = clean_split_v2 train of
--pos-sources (the same cameras as the negatives, so the probe cannot learn
"camera" instead of "pothole"); pothole-free = negatives_v2 train (RDD, HRP4K;
no BharatPotHole: its empty frames hide real potholes), the Stellenbosch
train images with empty labels of clean_split_v3, and --sa-unused of the
unused Stellenbosch train negatives. Val = scripts/eval_val_selection.py's
sets (1,279 pothole images + 183 pothole-free frames).

Variants: ``P`` = probe on real potholes vs false alarms; ``PB`` = also
pushes background anchors down (weights: potholes 0.5, false alarms 0.35,
background 0.15), in case P raises some background anchors.

    .venv/bin/python scripts/head_edit.py all --weights runs/clean_v2-yolo26m/weights/best.pt \\
        --out runs/head_edit
"""

from __future__ import annotations

import argparse
import copy
import csv
import datetime
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import match, read_boxes  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
ALPHAS = (0.25, 0.5, 1.0, 2.0)
VARIANTS = {"P": {"bg": 0.0}, "PB": {"bg": 0.15}}


# ----------------------------------------------------------------------------- image lists
def fit_items(a) -> list[tuple[Path, Path | None, str]]:
    """(image, label file or None for pothole-free, source)."""
    items = []
    v2, v3, nd = REPO / a.v2_split, REPO / a.v3_split, REPO / a.negatives
    for r in csv.DictReader(open(v2 / "sources.csv")):
        if r["split"] == "train" and r["source"] in a.pos_sources:
            items.append((v2 / "train" / "images" / r["image"],
                          v2 / "train" / "labels" / (Path(r["image"]).stem + ".txt"), r["source"]))
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "train" and r["source"] != "BharatPotHole":
            items.append((nd / "train" / "images" / r["image"], None, r["source"]))
    for r in csv.DictReader(open(v3 / "sources.csv")):
        if r["split"] == "train" and r["source"] == "Stellenbosch":
            lab = v3 / "train" / "labels" / (Path(r["image"]).stem + ".txt")
            if lab.stat().st_size == 0:
                items.append((v3 / "train" / "images" / r["image"], None, "Stellenbosch"))
    sa = [Path(p) for s, p in (l.split("\t") for l in open(v3 / "stellenbosch_unused_negatives.txt").read().splitlines())
          if s == "train"]
    random.Random(0).shuffle(sa)
    items += [(p, None, "Stellenbosch") for p in sorted(sa[:a.sa_unused])]
    return items


def val_items(a) -> list[tuple[Path, Path | None, str]]:
    """Same sets as scripts/eval_val_selection.py."""
    v2, v3, nd = REPO / a.v2_split, REPO / a.v3_split, REPO / a.negatives
    v2val = {r["image"] for r in csv.DictReader(open(v2 / "sources.csv")) if r["split"] == "val"}
    items = []
    for r in csv.DictReader(open(v3 / "sources.csv")):
        if r["split"] != "val":
            continue
        lab = v3 / "val" / "labels" / (Path(r["image"]).stem + ".txt")
        img = v3 / "val" / "images" / r["image"]
        if lab.stat().st_size == 0:
            items.append((img, None, r["source"]))
        elif r["image"] in v2val:
            items.append((img, lab, r["source"]))
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "val" and r["source"] != "BharatPotHole":
            items.append((nd / "val" / "images" / r["image"], None, r["source"]))
    return items


# ----------------------------------------------------------------------------- extraction
def load_model(weights: str, device: str):
    from ultralytics.nn.tasks import torch_safe_load

    ckpt, _ = torch_safe_load(weights)
    model = (ckpt.get("ema") or ckpt["model"]).float()
    return ckpt, model


@torch.no_grad()
def extract(a, items, name: str) -> Path:
    from ultralytics.data.augment import LetterBox
    from ultralytics.utils.ops import scale_boxes

    dev = torch.device(f"cuda:{a.device}" if a.device != "cpu" else "cpu")
    _, model = load_model(a.weights, a.device)
    model = model.to(dev).half().eval()
    head = model.model[-1]
    feats = [None] * head.nl
    for s, seq in enumerate(head.one2one_cv3):
        seq[2].register_forward_pre_hook(lambda m, inp, s=s: feats.__setitem__(s, inp[0]))
    W = [seq[2].weight.view(-1).float() for seq in head.one2one_cv3]
    B = [seq[2].bias.float() for seq in head.one2one_cv3]
    lb = LetterBox((a.imgsz, a.imgsz), auto=False, stride=32)
    rng = np.random.default_rng(0)
    out = {k: [] for k in ("feat", "logit", "conf", "scale", "label", "bg", "img", "box")}
    sources = sorted({s for _, _, s in items})
    meta = {"images": [str(p) for p, _, _ in items], "source": [sources.index(s) for _, _, s in items],
            "sources": sources, "kind": ["pos" if l else "neg" for _, l, _ in items]}
    max_err = 0.0
    pool = ThreadPoolExecutor(4)
    for i0 in range(0, len(items), a.batch):
        chunk = items[i0:i0 + a.batch]
        ims = list(pool.map(lambda it: cv2.imread(str(it[0])), chunk))
        x = np.stack([lb(image=im) for im in ims])[..., ::-1].transpose(0, 3, 1, 2)
        x = torch.from_numpy(np.ascontiguousarray(x)).to(dev).half() / 255
        y, preds = model(x)
        logits = preds["one2one"]["scores"]  # (b, 1, A)
        sc, _, idx = head.get_topk_index(logits.sigmoid().permute(0, 2, 1), head.max_det)
        assert torch.allclose(sc[..., 0].float(), y[..., 4].float(), atol=1e-3), "top-k does not match the head output"
        fcat = torch.cat([f.flatten(2) for f in feats], 2)  # (b, 256, A)
        bounds = np.cumsum([0] + [f.shape[2] * f.shape[3] for f in feats])
        for j, (im, (img, lab, _)) in enumerate(zip(ims, chunk)):
            ii = idx[j, :, 0]
            keep = sc[j, :, 0] >= a.min_conf
            ii = ii[keep]
            f = fcat[j][:, ii].T.float()  # (n, 256)
            lg = logits[j, 0, ii].float()
            s = torch.as_tensor(np.searchsorted(bounds, ii.cpu().numpy(), side="right") - 1, device=dev)
            if len(ii):  # the feature really produces the logit
                rec = (f * torch.stack(W)[s]).sum(1) + torch.cat(B)[s]
                max_err = max(max_err, float((rec - lg).abs().max()))
            box = scale_boxes(x.shape[2:], y[j, :, :4][keep].float().clone(), im.shape).cpu().numpy()
            box /= np.array([im.shape[1], im.shape[0]] * 2)
            conf = sc[j, keep, 0].float().cpu().numpy()
            if lab is None:
                label = np.zeros(len(conf), np.int8)
            else:
                tp, _ = match(np.c_[box, conf], read_boxes(lab))
                label = np.where(tp > 0, 1, -1).astype(np.int8)
            # background anchors: a few random low-score anchors per image
            low = torch.nonzero(logits[j, 0].sigmoid() < 0.01)[:, 0].cpu().numpy()
            bgi = torch.as_tensor(rng.choice(low, size=min(a.bg_per_image, len(low)), replace=False), device=dev)
            n_bg = len(bgi)
            out["feat"].append(np.concatenate([f.cpu().numpy(), fcat[j][:, bgi].T.float().cpu().numpy()]).astype(np.float16))
            out["logit"].append(np.concatenate([lg.cpu().numpy(), logits[j, 0, bgi].float().cpu().numpy()]))
            out["conf"].append(np.concatenate([conf, np.zeros(n_bg, np.float32)]))
            out["scale"].append(np.concatenate([s.cpu().numpy(), np.searchsorted(bounds, bgi.cpu().numpy(), side="right") - 1]).astype(np.int8))
            out["label"].append(np.concatenate([label, np.zeros(n_bg, np.int8)]))
            out["bg"].append(np.concatenate([np.zeros(len(conf), bool), np.ones(n_bg, bool)]))
            out["img"].append(np.full(len(conf) + n_bg, i0 + j, np.int32))
            out["box"].append(np.concatenate([box, np.zeros((n_bg, 4))]).astype(np.float32))
        if (i0 // a.batch) % 50 == 0:
            print(f"  {name}: {i0 + len(chunk)}/{len(items)} images, feature->logit max error {max_err:.4f}", flush=True)
    arr = {k: np.concatenate(v) for k, v in out.items()}
    path = Path(a.out) / f"feats_{name}.npz"
    np.savez_compressed(path, **arr)
    (Path(a.out) / f"feats_{name}.json").write_text(json.dumps({**meta, "weights": a.weights, "min_conf": a.min_conf,
                                                               "feature_logit_max_error": max_err}))
    lab = arr["label"][~arr["bg"]]
    print(f"{name}: {len(items)} images -> {int((lab == 1).sum())} pothole boxes, {int((lab == 0).sum())} false-alarm "
          f"boxes, {int((lab == -1).sum())} unmatched (unused), {int(arr['bg'].sum())} background anchors; "
          f"feature->logit max error {max_err:.4f}", flush=True)
    return path


# ----------------------------------------------------------------------------- probe
def fit_probe(X: torch.Tensor, y: torch.Tensor, w: torch.Tensor, l2: float) -> tuple[torch.Tensor, float]:
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Z = (X - mu) / sd
    u = torch.zeros(X.shape[1], dtype=torch.float64, requires_grad=True)
    b = torch.zeros(1, dtype=torch.float64, requires_grad=True)
    opt = torch.optim.LBFGS([u, b], max_iter=1000, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        loss = (w * F.binary_cross_entropy_with_logits(Z @ u + b, y, reduction="none")).sum() / w.sum() \
            + l2 * (u ** 2).sum()
        loss.backward()
        return loss

    opt.step(closure)
    u_raw = (u / sd).detach()
    c_raw = float(b.detach() - (u.detach() * mu / sd).sum())
    return u_raw, c_raw


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    if not len(pos) or not len(neg):
        return float("nan")
    allv = np.concatenate([pos, neg])
    r = allv.argsort().argsort().astype(float) + 1
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def fa_at_recall(pos: np.ndarray, neg: np.ndarray, recall: float = 0.9) -> float:
    """Share of false-alarm boxes scoring at or above the score that keeps `recall` of the potholes."""
    t = np.quantile(pos, 1 - recall)
    return float((neg >= t).mean())


def fit(a) -> dict:
    d = np.load(Path(a.out) / "feats_fit.npz")
    v = np.load(Path(a.out) / "feats_val.npz")
    nl = int(d["scale"].max()) + 1
    probes, report = {}, {"fit_counts": {}, "val": {}}
    for var, cfg in VARIANTS.items():
        probes[var] = []
        for s in range(nl):
            m = d["scale"] == s
            tp, fa, bg = m & (d["label"] == 1) & ~d["bg"], m & (d["label"] == 0) & ~d["bg"], m & d["bg"]
            report["fit_counts"][s] = {"potholes": int(tp.sum()), "false_alarms": int(fa.sum()), "background": int(bg.sum())}
            if tp.sum() < a.min_boxes or fa.sum() < a.min_boxes:
                probes[var].append(None)
                continue
            sel = tp | fa | (bg if cfg["bg"] else np.zeros_like(bg))
            X = torch.tensor(d["feat"][sel], dtype=torch.float64)
            y = torch.tensor((d["label"][sel] == 1) & ~d["bg"][sel], dtype=torch.float64)
            is_tp, is_bg = d["label"][sel] == 1, d["bg"][sel]
            wts = np.where(is_tp, 0.5 / is_tp.sum(),
                           np.where(is_bg, cfg["bg"] / max(is_bg.sum(), 1), (0.5 - cfg["bg"]) / (~is_tp & ~is_bg).sum()))
            u, c = fit_probe(X, y, torch.tensor(wts), a.l2)
            probes[var].append((u, c))

    # held-out check on val: real potholes vs false alarms on pothole-free frames, all scales pooled
    vb = ~v["bg"]
    tp, fa = vb & (v["label"] == 1), vb & (v["label"] == 0)
    lg = v["logit"].astype(np.float64)
    report["val"]["counts"] = {"potholes": int(tp.sum()), "false_alarms": int(fa.sum())}
    report["val"]["model_logit"] = {"auc": auc(lg[tp], lg[fa]), "fa_kept_at_90pct_recall": fa_at_recall(lg[tp], lg[fa])}
    for var in VARIANTS:
        pr = np.zeros(len(lg))
        for s, p in enumerate(probes[var]):
            if p is None:
                continue
            m = v["scale"] == s
            pr[m] = v["feat"][m].astype(np.float64) @ p[0].numpy() + p[1]
        r = {"probe_alone": {"auc": auc(pr[tp], pr[fa]), "fa_kept_at_90pct_recall": fa_at_recall(pr[tp], pr[fa])}}
        for al in ALPHAS:
            z = lg + al * pr
            r[f"alpha_{al:g}"] = {"auc": auc(z[tp], z[fa]), "fa_kept_at_90pct_recall": fa_at_recall(z[tp], z[fa])}
        bgm = v["bg"]
        r["background_logit_change_at_alpha_1"] = {"mean": float(pr[bgm].mean()), "max": float(pr[bgm].max()),
                                                   "share_raised": float((pr[bgm] > 0).mean())}
        report["val"][var] = r
    torch.save({var: [(None if p is None else (p[0].float(), p[1])) for p in ps] for var, ps in probes.items()},
               Path(a.out) / "probes.pt")
    (Path(a.out) / "fit_report.json").write_text(json.dumps(report, indent=2) + "\n")

    print("\nfit set boxes per scale:", report["fit_counts"])
    print(f"val: {report['val']['counts']['potholes']} pothole boxes vs {report['val']['counts']['false_alarms']} "
          f"false-alarm boxes on pothole-free frames (conf >= {a.min_conf})")
    print(f"{'score':28s}{'AUC':>8s}{'false alarms kept at 90% recall':>34s}")
    ml = report["val"]["model_logit"]
    print(f"{'model logit (unedited)':28s}{ml['auc']:8.3f}{ml['fa_kept_at_90pct_recall'] * 100:33.1f}%")
    for var in VARIANTS:
        for k, r in report["val"][var].items():
            if k.startswith("background"):
                print(f"  {var} background anchors at alpha 1: mean change {r['mean']:+.2f}, max {r['max']:+.2f}, "
                      f"raised {r['share_raised'] * 100:.0f}%")
            else:
                print(f"{var + ' ' + k:28s}{r['auc']:8.3f}{r['fa_kept_at_90pct_recall'] * 100:33.1f}%")
    return report


# ----------------------------------------------------------------------------- write
def write(a) -> None:
    probes = torch.load(Path(a.out) / "probes.pt")
    for var, ps in probes.items():
        for al in ALPHAS:
            ckpt, model = load_model(a.weights, "cpu")
            head = model.model[-1]
            for s, p in enumerate(ps):
                if p is None:
                    continue
                conv = head.one2one_cv3[s][2]
                conv.weight.data += al * p[0].view_as(conv.weight)
                conv.bias.data += al * p[1]
            out = Path(a.out) / f"{var}_a{al:g}.pt"
            torch.save({"date": datetime.datetime.now().isoformat(), "version": ckpt.get("version"),
                        "license": ckpt.get("license"), "docs": ckpt.get("docs"), "epoch": -1,
                        "model": copy.deepcopy(model).half(), "ema": None, "optimizer": None,
                        "train_args": ckpt.get("train_args"), "train_metrics": None,
                        "edit": {"method": "score-layer edit w += alpha*u, b += alpha*c (scripts/head_edit.py)",
                                 "base": a.weights, "variant": var, "alpha": al,
                                 "layers": [f"model.23.one2one_cv3.{s}.2" for s, p in enumerate(ps) if p is not None]}},
                       out)
            print(f"wrote {out}")


def main(a) -> int:
    Path(a.out).mkdir(parents=True, exist_ok=True)
    if a.step in ("extract", "all"):
        fi, vi = fit_items(a), val_items(a)
        if a.limit:
            random.Random(0).shuffle(fi)
            fi, vi = fi[:a.limit], vi[:a.limit]
        print(f"fit images {len(fi)} ({sum(1 for _, l, _ in fi if l)} with potholes), val images {len(vi)}", flush=True)
        extract(a, fi, "fit")
        extract(a, vi, "val")
    if a.step in ("fit", "all"):
        fit(a)
    if a.step in ("write", "all"):
        write(a)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["extract", "fit", "write", "all"])
    p.add_argument("--weights", default="runs/clean_v2-yolo26m/weights/best.pt")
    p.add_argument("--out", default="runs/head_edit")
    p.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    p.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    p.add_argument("--negatives", default="datasets/negatives_v2_1280")
    p.add_argument("--pos-sources", nargs="+", default=["RDD", "HRP4K", "dataset-generic"])
    p.add_argument("--sa-unused", type=int, default=1500)
    p.add_argument("--min-conf", type=float, default=0.05)
    p.add_argument("--bg-per-image", type=int, default=8)
    p.add_argument("--min-boxes", type=int, default=50, help="skip a scale with fewer pothole or false-alarm boxes")
    p.add_argument("--l2", type=float, default=1e-3)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--device", default="0")
    p.add_argument("--limit", type=int, default=0, help="smoke test: first N images of each set")
    raise SystemExit(main(p.parse_args()))
