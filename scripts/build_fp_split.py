#!/usr/bin/env python3
"""Stage-1 training split with pothole, crack and road degradation as ONE class.

User decisions (2026-12-06): for Stage-1 training, potholes, cracks and road
degradation are one label, and that covers every crack/degradation box we have,
not only the team's. So this copies ``--base`` (clean_split_v3_1280, what
``stage1_ms_budget-yolo26m`` trained on) and, in **train only**, adds as class 0:

1. the datasets' own crack and erosion boxes, from the multi-class split
   ``--mc`` (clean_split_v5_mc_1280, built from the same images):
   longitudinal (1), transverse (2) and alligator (3) cracks, crack_generic (5),
   surface_erosion (6). road_marking_other (4) stays background;
2. the team's fp_labeler boxes labelled pothole, degraded road or crack
   (``fp_labels.STAGE1_POSITIVE``), copied to cross-frame duplicates. A team box
   is skipped when it overlaps (IoU >= 0.3, or at least half of it inside) a
   pothole box or an earlier team box: that object is already labelled. A team
   crack/degraded box is also skipped on a dataset crack box. A team pothole
   inside a dataset crack box is kept: the report metric needs a box on the
   pothole itself (IoU >= 0.1), which a large crack box usually is not.

Pothole-only variant (user, 2026-12-07): ``--positive pothole --no-dataset-cracks
--out datasets/clean_split_v3fppot_1280`` adds only the team's pothole boxes
(crack and degraded-road boxes stay background, as in ``--base``).

Train-side frames that are not in ``--base`` train (pothole-free frames from
``negatives_v2_1280`` train and the unused Stellenbosch train negatives) are
added when the team found a positive box in them; they also get their
``--mc`` crack boxes. Frames with no positive box are not added.

val and test are links to ``--base`` and unchanged (so are the selection val
set and every test number). Images and unchanged label files are relative
symlinks; changed label files are new files in the new folder. Nothing in
``--base`` is written. Undo = delete the output folder.

Writes ``sources.csv`` (with per-image counts), ``changes.csv`` (every added
box and where it came from), ``CHANGES.md``, ``data.yaml`` (val = this split's
val) and ``data_train.yaml`` (val = ``--selection-val``, as
``stage1_ms_budget-yolo26m`` used).

    .venv/bin/python scripts/build_fp_split.py
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fp_labels import box_iou, inside_frac, load_team_boxes, stage1_boxes  # noqa: E402

MC_POSITIVE = {1: "longitudinal_crack", 2: "transverse_crack", 3: "alligator_crack",
               5: "crack_generic", 6: "surface_erosion"}


def read_yolo(path: Path) -> list[list[float]]:
    if not path.exists():
        return []
    out = []
    for ln in path.read_text().splitlines():
        v = ln.split()
        if len(v) >= 5:
            out.append([float(x) for x in v[:5]])
    return out


def xywh_to_xyxy(b) -> list[float]:
    cx, cy, w, h = b
    return [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]


def xyxy_to_xywh(b) -> list[float]:
    x1, y1, x2, y2 = (min(max(v, 0.0), 1.0) for v in b)
    return [(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1]


def link(dst: Path, target: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(os.path.relpath(target, dst.parent), dst)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="datasets/clean_split_v3_1280")
    ap.add_argument("--mc", default="datasets/clean_split_v5_mc_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--selection-val", default="datasets/selection_val_v3")
    ap.add_argument("--labeler-dir", default="fp_labeler")
    ap.add_argument("--out", default="datasets/clean_split_v3fp_1280")
    ap.add_argument("--positive", default="pothole,degraded_road,crack", help="team labels added as class 0")
    ap.add_argument("--no-dataset-cracks", action="store_true", help="don't add the --mc crack/erosion boxes")
    ap.add_argument("--dup-iou", type=float, default=0.3)
    ap.add_argument("--dup-inside", type=float, default=0.5)
    a = ap.parse_args()

    base, mc, nd = Path(a.base).absolute(), Path(a.mc).absolute(), Path(a.negatives).absolute()
    out = Path(a.out).absolute()
    if out.exists():
        raise SystemExit(f"{out} exists; delete it first to rebuild")

    rows = list(csv.DictReader(open(base / "sources.csv")))
    by_split = {sp: {r["image"]: r["source"] for r in rows if r["split"] == sp} for sp in ("train", "val", "test")}
    held_out = set(by_split["val"]) | set(by_split["test"])

    # crack / erosion boxes by image name (multi-class split, train part)
    mc_names = {r["image"] for r in csv.DictReader(open(mc / "sources.csv")) if r["split"] == "train"}

    def mc_boxes(name: str) -> list[tuple[str, list[float]]]:
        if a.no_dataset_cracks or name not in mc_names:
            return []
        return [(MC_POSITIVE[int(c)], xywh_to_xyxy(b)) for c, *b in read_yolo(mc / "train" / "labels" / f"{Path(name).stem}.txt")
                if int(c) in MC_POSITIVE]

    team = load_team_boxes(a.labeler_dir, ".")
    t_by_name: dict[str, list[dict]] = {}
    for img, ts in stage1_boxes(team, frozenset(x.strip() for x in a.positive.split(",") if x.strip())).items():
        t_by_name.setdefault(Path(img).name, []).extend(ts)

    # train-side frames outside base train that may be added
    extra_src: dict[str, tuple[Path, str]] = {}
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "train" and r["source"] != "BharatPotHole":
            extra_src[r["image"]] = ((nd / "train" / "images" / r["image"]).resolve(), f"{r['source']}")
    nl = base / "stellenbosch_unused_negatives.txt"
    for line in open(nl):
        s, p = line.rstrip("\n").split("\t")
        if s == "train":
            extra_src[Path(p).name] = (Path(p).resolve(), "Stellenbosch")

    changes: list[dict] = []
    src_rows: list[dict] = []
    st: Counter = Counter()

    def build_labels(split_img: str, base_boxes: list[list[float]]) -> tuple[list[list[float]], Counter]:
        """base_boxes: yolo rows [cls, cx, cy, w, h] (all class 0)."""
        c: Counter = Counter()
        # boxes a team box may duplicate: potholes and earlier team boxes for every team label;
        # dataset cracks only for team crack/degraded boxes (a pothole inside a crack box keeps its own box)
        holes = [xywh_to_xyxy(b[1:]) for b in base_boxes]
        cracks: list[list[float]] = []
        lines = [[0.0, *b[1:]] for b in base_boxes]
        for cname, xyxy in mc_boxes(split_img):
            cracks.append(xyxy)
            lines.append([0.0, *xyxy_to_xywh(xyxy)])
            changes.append({"image": split_img, "origin": f"dataset:{cname}", "label": cname, "annotator": "",
                            "team_id": "", "box_xywh": " ".join(f"{v:.6f}" for v in xyxy_to_xywh(xyxy))})
            c["dataset_crack"] += 1
        for t in sorted(t_by_name.get(split_img, []), key=lambda t: -t["stage1_conf"]):
            cmp = holes + (cracks if t["label"] != "pothole" else [])
            if cmp:
                arr = np.array(cmp)
                if box_iou([t["box"]], arr).max() >= a.dup_iou or inside_frac([t["box"]], arr).max() >= a.dup_inside:
                    c["team_skipped_overlap"] += 1
                    continue
            holes.append(t["box"])
            lines.append([0.0, *xyxy_to_xywh(t["box"])])
            changes.append({"image": split_img, "origin": f"team:{t['via']}", "label": t["label"],
                            "annotator": t["annotator"], "team_id": t["id"],
                            "box_xywh": " ".join(f"{v:.6f}" for v in xyxy_to_xywh(t["box"]))})
            c[f"team_{t['label']}"] += 1
        return lines, c

    for sp in ("train", "val", "test"):
        for name, source in sorted(by_split[sp].items()):
            img_link = base / sp / "images" / name
            lab = base / sp / "labels" / f"{Path(name).stem}.txt"
            link(out / sp / "images" / name, img_link)
            kind = "base"
            if sp == "train":
                base_boxes = read_yolo(lab)
                lines, c = build_labels(name, base_boxes)
                st.update(c)
                if len(lines) != len(base_boxes):
                    dst = out / sp / "labels" / f"{Path(name).stem}.txt"
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text("".join(f"{int(l[0])} {l[1]:.6f} {l[2]:.6f} {l[3]:.6f} {l[4]:.6f}\n" for l in lines))
                    kind = "base+" + "+".join(sorted({"cracks" if k == "dataset_crack" else "team" for k in c
                                                      if not k.endswith("overlap")}))
                    st["train_images_changed"] += 1
                else:
                    link(out / sp / "labels" / f"{Path(name).stem}.txt", lab)
                src_rows.append({"split": sp, "image": name, "source": source, "kind": kind,
                                 "n_base": len(base_boxes), "n_added": len(lines) - len(base_boxes)})
            else:
                link(out / sp / "labels" / f"{Path(name).stem}.txt", lab)
                src_rows.append({"split": sp, "image": name, "source": source, "kind": kind, "n_base": "", "n_added": ""})

    # add train-side frames outside base train that got a positive team box
    base_train = set(by_split["train"])
    for name in sorted(t_by_name):
        if name in base_train:
            continue
        if name in held_out:
            raise SystemExit(f"team box on a held-out image {name}")
        if name not in extra_src:
            st["team_image_not_train_side_skipped"] += 1
            continue
        path, source = extra_src[name]
        lines, c = build_labels(name, [])
        st.update(c)
        if not lines:
            continue
        link(out / "train" / "images" / name, path)
        (out / "train" / "labels" / f"{Path(name).stem}.txt").write_text(
            "".join(f"0 {l[1]:.6f} {l[2]:.6f} {l[3]:.6f} {l[4]:.6f}\n" for l in lines))
        src_rows.append({"split": "train", "image": name, "source": source, "kind": "added_frame",
                         "n_base": 0, "n_added": len(lines)})
        st["train_frames_added"] += 1

    with open(out / "sources.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source", "kind", "n_base", "n_added"])
        w.writeheader()
        w.writerows(src_rows)
    with open(out / "changes.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["image", "origin", "label", "annotator", "team_id", "box_xywh"])
        w.writeheader()
        w.writerows(changes)
    sel = Path(a.selection_val).absolute()
    head = ("nc: 1\nnames:\n  0: pothole\n" if a.positive.strip() == "pothole" and a.no_dataset_cracks else
            "nc: 1\nnames:\n  0: road_damage  # pothole, crack or degraded road (one class, 2026-12-06)\n")
    (out / "data.yaml").write_text(f"train: {out}/train/images\nval: {out}/val/images\ntest: {out}/test/images\n\n{head}")
    (out / "data_train.yaml").write_text(
        f"# train = this split; val = fixed selection set (pothole labels only) as stage1_ms_budget used\n"
        f"train: {out}/train/images\nval: {sel}/images\ntest: {out}/test/images\n\n{head}")

    n_train = sum(r["split"] == "train" for r in src_rows)
    mode = ("One class: pothole only; team crack/degraded-road boxes stay background (pothole-only run, user 2026-12-07)."
            if a.positive.strip() == "pothole" and a.no_dataset_cracks else
            f"One class: team labels {a.positive}" + ("" if a.no_dataset_cracks else " + dataset crack/erosion boxes")
            + " (user decision 2026-12-06).")
    md = f"""# {out.name} ({datetime.now():%Y-%m-%d %H:%M})

Built by `scripts/build_fp_split.py` from `{a.base}` (val/test unchanged, links only).
{mode}

Train: {n_train} images ({len(by_split['train'])} base + {st['train_frames_added']} added frames),
{st['train_images_changed']} base label files changed.

| Added as class 0 | boxes |
|---|---|
""" + "".join(f"| {k} | {v} |\n" for k, v in sorted(st.items()) if k.startswith(("dataset_", "team_")) and "skip" not in k) + f"""
Team boxes skipped (already overlapping a labelled box): {st['team_skipped_overlap']}.
Team boxes on images that are not train-side: {st['team_image_not_train_side_skipped']} (none expected).

Every added box is in `changes.csv` (origin `dataset:<class>` from `{a.mc}`, or
`team:<via>` from fp_labeler with annotator and item id). `sources.csv` has the
per-image counts. Undo: delete this folder; `{a.base}` was not written.
"""
    (out / "CHANGES.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
