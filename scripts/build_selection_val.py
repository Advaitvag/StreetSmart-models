#!/usr/bin/env python3
"""Build the fixed model-selection val set as its own folder for Ultralytics.

Same images as ``sweep_thresholds.load_val_sets`` / ``eval_val_selection.py``:
v3 val pothole images that were also val in v2 (so clean_v2-initialised models
never trained on them) plus non-Bharat pothole-free val frames (v3 val empties
and ``negatives_v2_1280`` val). BharatPotHole empty frames are left out because
they hide unlabelled potholes (runs/data_audit).

Nothing existing is written to: images are symlinks to the resolved originals,
labels are new copies (empty files for pothole-free frames), and Ultralytics
will put its labels.cache inside this new folder. Also writes
``data_train_v3.yaml`` (train = clean_split_v3_1280/train, val = this set) and
``selection.csv`` (image, source, kind, original path).

    .venv/bin/python scripts/build_selection_val.py
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sweep_thresholds import load_val_sets  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--v3-split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--v2-split", default="datasets/clean_split_v2_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--out", default="datasets/selection_val_v3")
    args = ap.parse_args()

    v3 = Path(args.v3_split).resolve()
    out = Path(args.out).absolute()
    if out.exists():
        raise SystemExit(f"{out} exists; delete it first to rebuild (it only holds links and label copies)")
    pos, src, gts, neg = load_val_sets(v3, Path(args.v2_split).resolve(), Path(args.negatives).resolve())
    negs = sorted(p for p, g in neg.items() if not g.startswith("BharatPotHole"))
    (out / "images").mkdir(parents=True)
    (out / "labels").mkdir()

    rows, names = [], set()
    for p, kind in [(p, "pothole") for p in sorted(pos)] + [(p, neg[p]) for p in negs]:
        sp = Path(p)
        name = sp.name
        if name in names:
            raise SystemExit(f"duplicate file name {name}")
        names.add(name)
        (out / "images" / name).symlink_to(sp.resolve())
        lab_dst = out / "labels" / f"{sp.stem}.txt"
        lab_src = sp.parent.parent / "labels" / f"{sp.stem}.txt"
        if kind == "pothole":
            shutil.copyfile(lab_src.resolve(), lab_dst)
        else:
            lab_dst.write_text("")
        rows.append({"image": name, "source": src.get(p, kind.split()[0]), "kind": kind, "original": p})

    with open(out / "selection.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["image", "source", "kind", "original"])
        w.writeheader()
        w.writerows(rows)
    (out / "data_train_v3.yaml").write_text(
        "# train = clean_split_v3_1280/train; val = fixed selection set (scripts/build_selection_val.py)\n"
        f"train: {v3 / 'train' / 'images'}\n"
        f"val: {out / 'images'}\n"
        f"test: {v3 / 'test' / 'images'}\n\n"
        "nc: 1\nnames:\n  0: pothole\n"
    )
    print(f"{out}: {len(pos)} pothole images + {len(negs)} pothole-free frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
