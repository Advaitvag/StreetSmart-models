#!/usr/bin/env python3
"""Leave-one-source-out ablation: does a source help or hurt the others?

For each configuration, trains the same small proxy model from COCO weights on
the train split of ``--split`` minus the listed sources, then scores
``last.pt`` on the val images of EVERY source separately. A source "hurts" if
removing it raises (or does not lower) the scores on the other sources' val
images. Its own val score is reported too, but it is not the criterion: a
source whose labels are wrong is also a wrong yardstick.

Configurations (``--configs``, comma-separated):

    all                  every source
    -PData               every source except PData
    -PData+HRP4K         every source except PData and HRP4K

Needs ``sources.csv`` from ``build_clean_split.py``. Each run lives in
``runs/<--name>/<config>/`` and is skipped once its ``results.json`` exists;
an interrupted run resumes from ``last.pt``. The summary table goes to
``runs/<--name>/summary.csv``. Test images are never touched.

Example::

    .venv/bin/python scripts/ablate_sources.py --split datasets/clean_split_v2 \\
        --configs all,-Roboflow-YOLOv8,-PData,-BharatPotHole
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def lists(split: Path) -> dict[str, dict[str, list[str]]]:
    """{split: {source: [absolute image paths]}} from sources.csv."""
    out: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in csv.DictReader(open(split / "sources.csv")):
        out[r["split"]][r["source"]].append(str(split / r["split"] / "images" / r["image"]))
    return out


def write_yaml(path: Path, train: Path, val: Path) -> Path:
    path.write_text(f"path: {path.parent}\ntrain: {train}\nval: {val}\n"
                    "nc: 1\nnames:\n  0: pothole\n")
    return path


def run_config(cfg: str, files, args, root: Path) -> dict:
    from ultralytics import YOLO

    excluded = set() if cfg == "all" else set(cfg.lstrip("-").split("+"))
    unknown = excluded - set(files["train"])
    if unknown:
        raise SystemExit(f"unknown source(s) in {cfg!r}: {sorted(unknown)}")
    rundir = root / cfg
    rundir.mkdir(parents=True, exist_ok=True)
    done = rundir / "results.json"
    if done.exists():
        return json.loads(done.read_text())

    keep = [s for s in sorted(files["train"]) if s not in excluded]
    train = [p for s in keep for p in files["train"][s]]
    if args.extra_train:  # e.g. negatives from scripts/add_negatives.py (empty labels)
        extra = Path(args.extra_train).resolve() / "train" / "images"
        train += sorted(str(p) for p in extra.iterdir())
    (rundir / "train.txt").write_text("\n".join(train) + "\n")
    (rundir / "val.txt").write_text("\n".join(p for s in keep for p in files["val"][s]) + "\n")
    data = write_yaml(rundir / "data.yaml", rundir / "train.txt", rundir / "val.txt")

    if args.aug == "camera":  # contrast/gamma/blur/noise/JPEG/resolution loss, see camera_aug.py
        import camera_aug
        camera_aug.install()

    last = rundir / "train" / "weights" / "last.pt"
    csv_path = rundir / "train" / "results.csv"
    finished = csv_path.exists() and len(csv_path.read_text().strip().splitlines()) - 1 >= args.epochs
    if finished:
        pass  # training done, only the per-source scoring below is missing
    elif last.exists():
        YOLO(last).train(resume=True)
    else:
        YOLO(f"{args.model}.pt").train(
            data=str(data), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
            workers=args.workers, device=args.device, project=str(rundir), name="train",
            exist_ok=True, seed=args.seed, deterministic=True, patience=0, plots=False,
            cos_lr=True, close_mosaic=min(10, args.epochs // 3), mixup=args.mixup)

    per_source = {}
    for src in sorted(files["val"]):
        lst = rundir / f"val_{src}.txt"
        lst.write_text("\n".join(files["val"][src]) + "\n")
        y = write_yaml(rundir / f"val_{src}.yaml", lst, lst)
        # batch 32 at 1280 px ran out of GPU memory; 2x the train batch is
        # what Ultralytics uses for its own per-epoch val (32 at 640/16)
        b = YOLO(last).val(data=str(y), split="val", imgsz=args.imgsz, batch=args.batch * 2,
                           workers=args.workers,
                           conf=0.001, iou=0.7, device=args.device, plots=False,
                           project=str(rundir), name=f"val_{src}", exist_ok=True).box
        per_source[src] = {"images": len(files["val"][src]),
                           "mAP50": round(b.map50, 4), "mAP50-95": round(b.map, 4),
                           "precision": round(b.mp, 4), "recall": round(b.mr, 4)}
    res = {"config": cfg, "excluded": sorted(excluded),
           "train_images": len(train), "extra_train": args.extra_train,
           "model": args.model, "epochs": args.epochs, "imgsz": args.imgsz,
           "aug": args.aug, "seed": args.seed, "split": str(args.split),
           "weights": str(last), "val_per_source": per_source}
    done.write_text(json.dumps(res, indent=2) + "\n")
    return res


def main(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve()
    split = (repo / args.split).resolve() if not Path(args.split).is_absolute() else Path(args.split)
    root = repo / "runs" / args.name
    root.mkdir(parents=True, exist_ok=True)
    files = lists(split)
    ran = [run_config(c.strip(), files, args, root) for c in args.configs.split(",") if c.strip()]
    # summary covers every finished config under runs/<name>, not only this invocation's
    done = {r["config"]: r for r in (json.loads(p.read_text()) for p in sorted(root.glob("*/results.json")))}
    done.update({r["config"]: r for r in ran})
    results = sorted(done.values(), key=lambda r: (r["config"] != "all", r["config"]))

    sources = sorted(files["val"])
    base = next((r for r in results if r["config"] == "all"), None)
    with open(root / "summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "train_images", "source", "val_images", "mAP50", "mAP50-95",
                    "d_mAP50_vs_all", "d_mAP50-95_vs_all"])
        for r in results:
            for s in sources:
                m = r["val_per_source"][s]
                d50 = d95 = ""
                if base:
                    d50 = round(m["mAP50"] - base["val_per_source"][s]["mAP50"], 4)
                    d95 = round(m["mAP50-95"] - base["val_per_source"][s]["mAP50-95"], 4)
                w.writerow([r["config"], r["train_images"], s, m["images"], m["mAP50"],
                            m["mAP50-95"], d50, d95])

    print(f"\nval mAP50-95 per source ({args.model}, {args.epochs} epochs, {args.imgsz}px)")
    print(f"{'config':<34s}" + "".join(f"{s[:10]:>11s}" for s in sources) + f"{'others*':>9s}")
    for r in results:
        row = [r["val_per_source"][s]["mAP50-95"] for s in sources]
        others = [r["val_per_source"][s]["mAP50-95"] for s in sources if s not in r["excluded"]]
        print(f"{r['config']:<34s}" + "".join(f"{v:>11.3f}" for v in row)
              + f"{sum(others) / len(others):>9.3f}")
    print("* mean over the sources the config trained on")
    print(f"\nsummary -> {root / 'summary.csv'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--split", default="datasets/clean_split_v2")
    p.add_argument("--configs", default="all")
    p.add_argument("--name", default="ablate_sources")
    p.add_argument("--model", default="yolo26s")
    p.add_argument("--epochs", type=int, default=25)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--mixup", type=float, default=0.1)
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--device", default="0")
    p.add_argument("--aug", choices=["default", "camera"], default="default",
                   help="camera: add scripts/camera_aug.py to Ultralytics' default augmentation")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--extra-train", default=None,
                   help="dir whose train/images are added to every config's train set "
                        "(e.g. datasets/negatives_v2_1280)")
    return p


if __name__ == "__main__":
    raise SystemExit(main(build_parser().parse_args()))
