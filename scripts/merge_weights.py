#!/usr/bin/env python3
"""Merge YOLO checkpoints of the same architecture in weight space.

    theta = sum_i c_i * theta_i        (coefficients must sum to 1)

One linear combination covers the usual weight-space methods, as long as the
checkpoints share a starting point (here: every fine-tune starts from
runs/clean_v2-yolo26m/weights/best.pt):

* WiSE-FT (Wortsman et al. 2022): (1 - a) * base + a * finetuned, 0 < a < 1;
* model soup (Wortsman et al. 2022): uniform average of several fine-tunes;
* task arithmetic (Ilharco et al. 2023): base + l * (finetuned - base), which is
  the same combination with coefficients (1 - l, l); l > 1 extrapolates.

Every floating tensor is combined, including BatchNorm running mean/var
(clamped at 1e-8 only when a coefficient is negative; a few real variances
in the head are below 1e-5); integer counters
(num_batches_tracked) come from the first checkpoint. Each checkpoint
contributes its EMA weights (the weights Ultralytics evaluates and saves). The
result is a normal stripped Ultralytics checkpoint (FP16, no optimizer) that
YOLO() loads, with the recipe stored under the "merge" key. Inputs are only
read, never changed.

    .venv/bin/python scripts/merge_weights.py \\
        --model runs/clean_v2-yolo26m/weights/best.pt=0.5 \\
        --model runs/ft_v4-yolo26m/weights/best.pt=0.5 \\
        --out runs/merge_v4/wise_v4_a50.pt
"""

from __future__ import annotations

import argparse
import copy
import datetime
import sys
from pathlib import Path

import torch
from ultralytics.nn.tasks import torch_safe_load


def load(path: str) -> tuple[dict, torch.nn.Module]:
    ckpt, _ = torch_safe_load(path)
    model = ckpt.get("ema") or ckpt["model"]
    return ckpt, model.float()


def main(a: argparse.Namespace) -> int:
    specs = []
    for s in a.model:
        path, _, coef = s.rpartition("=")
        if not path:
            raise SystemExit(f"--model needs path=coefficient, got {s!r}")
        specs.append((path, float(coef)))
    total = sum(c for _, c in specs)
    if abs(total - 1) > 1e-6:
        raise SystemExit(f"coefficients sum to {total}, not 1")
    out = Path(a.out)
    if out.exists() and not a.overwrite:
        raise SystemExit(f"{out} exists (pass --overwrite to replace it)")

    base_ckpt, base_model = load(specs[0][0])
    base_sd = base_model.state_dict()
    merged = {k: torch.zeros_like(v) if v.is_floating_point() else v.clone() for k, v in base_sd.items()}
    for path, coef in specs:
        _, m = load(path)
        sd = m.state_dict()
        if sd.keys() != base_sd.keys() or any(sd[k].shape != base_sd[k].shape for k in sd):
            raise SystemExit(f"{path}: different architecture from {specs[0][0]}")
        for k, v in sd.items():
            if v.is_floating_point():
                merged[k] += coef * v
    if any(c < 0 for _, c in specs):  # extrapolation can push a variance below zero
        for k in merged:
            if k.endswith("running_var"):
                merged[k].clamp_(min=1e-8)

    model = copy.deepcopy(base_model)
    model.load_state_dict(merged)
    ckpt = {
        "date": datetime.datetime.now().isoformat(),
        "version": base_ckpt.get("version"),
        "license": base_ckpt.get("license"),
        "docs": base_ckpt.get("docs"),
        "epoch": -1,
        "model": model.half(),
        "ema": None,
        "optimizer": None,
        "train_args": base_ckpt.get("train_args"),
        "train_metrics": None,
        "merge": {"method": "linear combination of EMA weights",
                  "ingredients": [{"weights": p, "coefficient": c} for p, c in specs],
                  "command": " ".join(sys.argv)},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save(ckpt, out)
    print(f"{out}  <- " + " + ".join(f"{c:g} * {p}" for p, c in specs))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", action="append", required=True, help="weights.pt=coefficient (repeatable)")
    p.add_argument("--out", required=True)
    p.add_argument("--overwrite", action="store_true")
    raise SystemExit(main(p.parse_args()))
