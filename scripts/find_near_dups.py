#!/usr/bin/env python3
"""Find near-duplicate images in a pothole pool with CNN embeddings.

``build_clean_split.py`` already groups exact copies, Roboflow copies, drive
sequences and dHash near-duplicates. dHash compares a 16x17 grey thumbnail, so
it misses copies that were cropped, zoomed, rotated or recoloured (Roboflow
augmentation, re-uploads of the same photo in two sources). This script embeds
every pool image with an ImageNet ResNet-50 (torchvision weights; mirror-
invariant: f(x) + f(flip(x))) and writes every pair whose cosine similarity is
>= ``--threshold`` to a JSON file that ``build_clean_split.py --extra-dups``
unions into its groups, so such copies can no longer straddle train/val/test.

Threshold 0.92 was set on combined_v2 (2026-11-27) by looking at pairs per
similarity band (``--sheet``). Road photos are similar overall (median best
match 0.945), so the cut is high: below ~0.90 different roads in one city
start to pair up; from 0.92 up the pairs are the same road segment or the
same photo (HRP4K drive frames, CuratedRGB re-uploads of the Chitholian
photos, consecutive Bharat/GoPro frames). See
StreetSmart_docs/Code/Dataset_Builder.md.

Example::

    .venv/bin/python scripts/find_near_dups.py --pool datasets/combined_v2
    .venv/bin/python scripts/build_clean_split.py --pool datasets/combined_v2 \\
        --extra-dups datasets/combined_v2/near_dups.json --out datasets/clean_split_v2
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
import torchvision
from PIL import Image, ImageDraw
from torch.utils.data import DataLoader, Dataset

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
MEAN = torch.tensor([0.485, 0.456, 0.406])[:, None, None]
STD = torch.tensor([0.229, 0.224, 0.225])[:, None, None]


class Images(Dataset):
    def __init__(self, paths: list[Path], size: int = 224) -> None:
        self.paths, self.size = paths, size

    def __len__(self) -> int:
        return len(self.paths)

    def __getitem__(self, i: int) -> torch.Tensor:
        with Image.open(self.paths[i]) as im:
            im.draft("RGB", (2 * self.size, 2 * self.size))
            im = im.convert("RGB").resize((self.size, self.size), Image.BILINEAR)
            x = torch.from_numpy(np.asarray(im).copy()).permute(2, 0, 1).float() / 255
        return (x - MEAN) / STD


@torch.no_grad()
def embed(paths: list[Path], batch: int, workers: int, device: str) -> torch.Tensor:
    net = torchvision.models.resnet50(
        weights=torchvision.models.ResNet50_Weights.IMAGENET1K_V2)
    net.fc = torch.nn.Identity()
    net = net.to(device).eval()
    half = device.startswith("cuda")
    if half:
        net = net.half()
    out = []
    for x in DataLoader(Images(paths), batch_size=batch, num_workers=workers):
        x = x.to(device)
        x = x.half() if half else x
        f = net(x) + net(torch.flip(x, dims=[3]))
        out.append(torch.nn.functional.normalize(f.float(), dim=1).cpu())
    return torch.cat(out)


def pairs_above(f: torch.Tensor, threshold: float, device: str,
                chunk: int = 2048) -> tuple[list[tuple[int, int, float]], torch.Tensor]:
    """All (i, j, sim) with i < j and sim >= threshold, plus each image's best match."""
    g = f.to(device)
    best = torch.full((len(f),), -1.0)
    found: list[tuple[int, int, float]] = []
    for s in range(0, len(f), chunk):
        sim = g[s:s + chunk] @ g.T
        rows = torch.arange(sim.shape[0], device=device)
        sim[rows, rows + s] = -1  # self
        best[s:s + chunk] = sim.max(1).values.cpu()
        ii, jj = torch.nonzero(sim >= threshold, as_tuple=True)
        for i, j in zip((ii + s).tolist(), jj.tolist()):
            if i < j:
                found.append((i, j, round(float(sim[i - s, j]), 4)))
    return found, best


def sheet(paths: list[Path], pairs: list[tuple[int, int, float]], out: Path,
          bands: list[tuple[float, float]], per_band: int = 6, seed: int = 0) -> None:
    """Side-by-side samples of pairs in each similarity band, for choosing a threshold."""
    rng = random.Random(seed)
    tw, th = 256, 192
    rows = []
    for lo, hi in bands:
        band = [p for p in pairs if lo <= p[2] < hi]
        rows += [(lo, hi, p) for p in rng.sample(band, min(per_band, len(band)))]
    img = Image.new("RGB", (2 * tw * 3, ((len(rows) + 2) // 3) * th), "black")
    for k, (lo, hi, (i, j, s)) in enumerate(rows):
        x0, y0 = (k % 3) * 2 * tw, (k // 3) * th
        for n, idx in enumerate((i, j)):
            with Image.open(paths[idx]) as im:
                t = im.convert("RGB")
                t.thumbnail((tw - 4, th - 4))
            img.paste(t, (x0 + n * tw, y0))
        ImageDraw.Draw(img).text((x0 + 4, y0 + 4), f"{s:.3f}  {paths[i].name[:28]}",
                                 fill=(255, 255, 0))
    img.save(out, quality=85)


def main(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve()
    rel = lambda p: Path(p) if Path(p).is_absolute() else repo / p  # noqa: E731
    pool = rel(args.pool)
    paths = sorted(p for s in ("train", "val") for p in (pool / s / "images").glob("*")
                   if p.suffix.lower() in IMAGE_EXTS)
    if not paths:
        print(f"error: no images under {pool}/{{train,val}}/images")
        return 1
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"embedding {len(paths)} images on {device} ...")
    f = embed(paths, args.batch, args.workers, device)

    floor = min(args.threshold, args.sheet_floor) if args.sheet else args.threshold
    found, best = pairs_above(f, floor, device)
    keep = [p for p in found if p[2] >= args.threshold]
    q = np.quantile(best.numpy(), [0.5, 0.9, 0.99])
    print(f"best-match cosine: median {q[0]:.3f}, p90 {q[1]:.3f}, p99 {q[2]:.3f}")
    for lo in (0.80, 0.85, 0.90, 0.93, 0.95, 0.97):
        print(f"  pairs >= {lo:.2f}: {sum(p[2] >= lo for p in found)}")
    if args.sheet:
        bands = [(0.80, 0.85), (0.85, 0.90), (0.90, 0.93), (0.93, 0.95), (0.95, 1.01)]
        sheet(paths, found, rel(args.sheet), [b for b in bands if b[1] > floor])
        print(f"wrote {args.sheet}")

    out = rel(args.out) if args.out else pool / "near_dups.json"
    relp = lambda p: str(p.relative_to(repo)) if p.is_relative_to(repo) else str(p)  # noqa: E731
    out.write_text(json.dumps({
        "model": "torchvision resnet50 IMAGENET1K_V2, avgpool, f(x)+f(flip x), cosine",
        "threshold": args.threshold,
        "images": len(paths),
        "pairs": [[relp(paths[i]), relp(paths[j]), s] for i, j, s in keep],
    }, indent=0) + "\n")
    print(f"{len(keep)} pairs >= {args.threshold} -> {out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--pool", default="datasets/combined_v2",
                   help="Dataset whose train/ + val/ images are compared.")
    p.add_argument("--out", default=None, help="Default: <pool>/near_dups.json")
    p.add_argument("--threshold", type=float, default=0.92,
                   help="Cosine similarity at or above which a pair is a near-duplicate.")
    p.add_argument("--sheet", default=None,
                   help="Also write a JPEG of sample pairs per similarity band.")
    p.add_argument("--sheet-floor", type=float, default=0.80)
    p.add_argument("--batch", type=int, default=128)
    p.add_argument("--workers", type=int, default=16)
    return p


if __name__ == "__main__":
    raise SystemExit(main(build_parser().parse_args()))
