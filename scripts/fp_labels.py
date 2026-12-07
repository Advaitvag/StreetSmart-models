#!/usr/bin/env python3
"""Team labels from fp_labeler, turned into training targets.

Every box on the fp_labeler site is a Stage-1 proposal (clean_v2, conf >= 0.02,
train-side images) that the old labels called a false positive: either a box on
a "pothole-free" frame (``neg_fp``) or an unmatched box on a pothole image of a
source we had assumed was fully labelled (``clean_pos_fp``). The team's labels
showed that assumption is wrong (2026-12-06: 68% of labelled ``clean_pos_fp``
boxes are potholes, 8-10% of ``neg_fp`` boxes).

Mapping (user decision, 2026-12-06): pothole, degraded road and crack are ONE
positive class ("road damage") in BOTH stages, together with the datasets' own
crack/erosion boxes (``damage_labels.py``; Stage-1 split: ``build_fp_split.py``).
Every other label (manhole, shadow, wet spot, off-road, ...) is negative;
unclear and other are left out. (Earlier the same day the verifier was
pothole-only; the team then chose to report degraded roads and cracks too.)

2026-12-07 (user): a second, pothole-only run for comparison. Every function
takes ``positive``: ``POTHOLE_ONLY`` makes pothole the only positive label in
both stages (crack and degraded road -> 0 like every other label), without the
dataset crack rule.

Labels are copied to the boxes that ``fp_labeler/dedupe.py`` hid from the site
(``fp_labeler/duplicates.json``): a same-image duplicate is another box on the
same object; a cross-frame duplicate sits at the same place in a near-identical
frame.

Proposal files (``harvest_*_proposals.py``) are relabelled by
``relabel_proposals``; see its docstring for the rules.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

STAGE1_POSITIVE = frozenset({"pothole", "degraded_road", "crack"})
VERIFIER_POSITIVE = STAGE1_POSITIVE
VERIFIER_IGNORE = frozenset({"unclear", "other"})
POTHOLE_ONLY = frozenset({"pothole"})


def verifier_target(label: str, positive: frozenset = VERIFIER_POSITIVE) -> int | None:
    """1 = a ``positive`` label (default pothole/degraded/crack), 0 = any other label,
    None = leave out of verifier training."""
    if label in positive:
        return 1
    if label in VERIFIER_IGNORE:
        return None
    return 0


def box_iou(a, b) -> np.ndarray:
    """IoU of normalized xyxy boxes a (N,4) x b (M,4)."""
    a = np.asarray(a, float).reshape(-1, 4)
    b = np.asarray(b, float).reshape(-1, 4)
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    iw = np.clip(np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0]), 0, None)
    ih = np.clip(np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1]), 0, None)
    inter = iw * ih
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(aa[:, None] + ab[None, :] - inter, 1e-12)


def inside_frac(a, b) -> np.ndarray:
    """Share of each box in a (N,4) that lies inside each box in b (M,4)."""
    a = np.asarray(a, float).reshape(-1, 4)
    b = np.asarray(b, float).reshape(-1, 4)
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    iw = np.clip(np.minimum(a[:, None, 2], b[None, :, 2]) - np.maximum(a[:, None, 0], b[None, :, 0]), 0, None)
    ih = np.clip(np.minimum(a[:, None, 3], b[None, :, 3]) - np.maximum(a[:, None, 1], b[None, :, 1]), 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    return iw * ih / np.maximum(aa[:, None], 1e-12)


def load_team_boxes(labeler_dir: str | Path = "fp_labeler", repo: str | Path = ".") -> list[dict]:
    """Every labelled box, plus the hidden duplicates of labelled boxes.

    Row keys: id, kept_id, via ('labelled' | 'same_image_dup' | 'cross_frame_dup'),
    image (absolute, symlinks resolved), name (file name), source, kind, box
    (normalized xyxy), stage1_conf, area, label, other_text, annotator, level.
    """
    ld, repo = Path(labeler_dir), Path(repo).resolve()
    if not ld.is_absolute():
        ld = repo / ld
    v1 = json.loads((ld / "backup" / "manifest_v1_with_duplicates.json").read_text())
    v2 = json.loads((ld / "manifest.json").read_text())
    items = {it["id"]: it for it in v1["items"]}
    items.update({it["id"]: it for it in v2["items"]})
    dup_of = json.loads((ld / "duplicates.json").read_text())["dup_of"]
    labels: dict[str, dict] = {}
    for f in sorted((ld / "annotations").glob("*.json")):
        a = json.loads(f.read_text())
        for k, v in a.get("labels", {}).items():
            if k in labels:
                raise ValueError(f"{k} labelled in two annotation files")
            labels[k] = {**v, "annotator": a.get("annotator", f.stem)}
    missing = [k for k in labels if k not in items]
    if missing:
        raise ValueError(f"{len(missing)} labelled ids not in the manifests, e.g. {missing[0]}")

    def row(item_id: str, kept_id: str, via: str) -> dict:
        it, lb = items[item_id], labels[kept_id]
        img = (repo / it["image"]).resolve()
        return {"id": item_id, "kept_id": kept_id, "via": via, "image": str(img), "name": img.name,
                "source": it["source"], "kind": it["kind"], "box": [float(v) for v in it["box"]],
                "stage1_conf": float(it["stage1_conf"]), "area": float(it["area"]), "label": lb["label"],
                "other_text": lb.get("other_text", ""), "annotator": lb["annotator"], "level": it.get("level")}

    out = [row(k, k, "labelled") for k in sorted(labels)]
    for d, k in sorted(dup_of.items()):
        if k in labels and d in items:
            via = "same_image_dup" if items[d]["image"] == items[k]["image"] else "cross_frame_dup"
            out.append(row(d, k, via))
    return out


def stage1_boxes(team: list[dict], positive: frozenset = STAGE1_POSITIVE) -> dict[str, list[dict]]:
    """Positive boxes for detector training, by image path: one per object
    (labelled boxes and cross-frame duplicates; same-image duplicates are the
    same object again)."""
    out: dict[str, list[dict]] = defaultdict(list)
    for t in team:
        if t["label"] in positive and t["via"] != "same_image_dup":
            out[t["image"]].append(t)
    return out


def relabel_proposals(rows: list[dict], team: list[dict], match_iou: float = 0.5,
                      add_unmatched: bool = True, damage=None,
                      positive: frozenset = VERIFIER_POSITIVE) -> tuple[list[dict], dict]:
    """Apply team labels (and dataset crack labels) to verifier training proposals.

    Rules, in order, for every row that is not a ``tp`` (label 1) row:

    1. IoU >= ``match_iou`` with a team box on the same image (any annotator,
       duplicates included) -> the team label decides (``verifier_target``):
       kind ``team_damage`` (1), ``team_<label>`` (0) or ``team_ignore_<label>`` (-1).
    2. With ``damage`` (``damage_labels.DamageLabels``): on a crack/erosion box
       the dataset labels (IoU >= 0.3, or at least half of the proposal inside
       it) -> 1, kind ``dataset_crack``; touching one (IoU >= 0.05, or at least
       a fifth inside) -> -1, kind ``near_dataset_crack``.
    3. Unmatched box on a pothole image that is not a shifted box of a labelled
       pothole (old kinds ``clean_pos_fp``, ``pos_fp``, ``pos_unmatched``) ->
       label -1, kind ``pos_unmatched``. The team found that most of these are
       real damage, so they are no longer negatives.
    4. Unmatched ``neg_fp`` on a frame where the team marked damage -> label -1,
       kind ``neg_fp_frame_has_damage`` (the frame is not damage-free).
    5. Everything else is unchanged (``low_iou_dup`` and the remaining
       ``neg_fp`` stay negatives).

    With ``add_unmatched``, team boxes (not same-image duplicates) that no row
    matches are added as new rows with their verifier target. Label -1 rows are
    kept in the file and skipped by the trainers (they read labels 0 and 1).
    Rows gain ``orig_kind`` (and ``team_label``/``team_id`` when matched).
    """
    by_name: dict[str, list[dict]] = defaultdict(list)
    for t in team:
        by_name[t["name"]].append(t)
    damage_frames = {t["name"] for t in team if verifier_target(t["label"], positive) == 1}
    st: Counter = Counter()
    matched_team: set[str] = set()
    out = []
    rows_by_name: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        r = dict(r)
        r.setdefault("orig_kind", r["kind"])
        name = Path(r["image"]).name
        if r["label"] == 1:
            st["tp unchanged (1)"] += 1
            rows_by_name[name].append(len(out))
            out.append(r)
            continue
        cands = by_name.get(name, [])
        best, bi = None, 0.0
        if cands:
            ious = box_iou([r["box"]], [t["box"] for t in cands])[0]
            j = int(np.argmax(ious))
            best, bi = cands[j], float(ious[j])
        cracks = [b for _, b in damage.boxes(name, r.get("source", ""))] if damage is not None else []
        ci = float(box_iou([r["box"]], cracks).max()) if cracks else 0.0
        cf = float(inside_frac([r["box"]], cracks).max()) if cracks else 0.0
        if best is not None and bi >= match_iou:
            tgt = verifier_target(best["label"], positive)
            r["team_label"], r["team_id"] = best["label"], best["id"]
            if tgt == 1:
                r["label"], r["kind"] = 1, "team_damage"
            elif tgt == 0:
                r["label"], r["kind"] = 0, f"team_{best['label']}"
            else:
                r["label"], r["kind"] = -1, f"team_ignore_{best['label']}"
            matched_team.add(best["id"])
            st[f"{r['orig_kind']} -> team {'damage (1)' if tgt == 1 else 'negative (0)' if tgt == 0 else 'ignore (-1)'}"] += 1
        elif ci >= 0.3 or cf >= 0.5:
            r["label"], r["kind"] = 1, "dataset_crack"
            st[f"{r['orig_kind']} -> dataset_crack (1)"] += 1
        elif ci >= 0.05 or cf >= 0.2:
            r["label"], r["kind"] = -1, "near_dataset_crack"
            st[f"{r['orig_kind']} -> near_dataset_crack (-1)"] += 1
        elif r["orig_kind"] in ("clean_pos_fp", "pos_fp", "pos_unmatched"):
            r["label"], r["kind"] = -1, "pos_unmatched"
            st[f"{r['orig_kind']} -> pos_unmatched (-1)"] += 1
        elif r["orig_kind"] == "neg_fp" and name in damage_frames:
            r["label"], r["kind"] = -1, "neg_fp_frame_has_damage"
            st["neg_fp -> neg_fp_frame_has_damage (-1)"] += 1
        else:
            st[f"{r['orig_kind']} unchanged ({r['label']})"] += 1
        rows_by_name[name].append(len(out))
        out.append(r)

    if add_unmatched:
        for t in team:
            if t["via"] == "same_image_dup" or t["id"] in matched_team:
                continue
            tgt = verifier_target(t["label"], positive)
            if tgt is None:
                continue
            idx = rows_by_name.get(t["name"], [])
            if idx and box_iou([t["box"]], [out[i]["box"] for i in idx]).max() >= match_iou:
                continue  # a row overlaps it but matched another team box better
            out.append({"image": t["image"], "source": t["source"], "fold": None,
                        "box": [round(v, 6) for v in t["box"]], "stage1_conf": t["stage1_conf"],
                        "area": t["area"], "label": tgt, "kind": "team_damage" if tgt == 1 else f"team_{t['label']}",
                        "orig_kind": "fp_labeler", "team_label": t["label"], "team_id": t["id"]})
            st[f"added from fp_labeler ({'team_damage' if tgt == 1 else 'team_negative'})"] += 1
    final = Counter(r["label"] for r in out)
    st_out = {"rules": dict(sorted(st.items())), "labels_after": {str(k): v for k, v in sorted(final.items())},
              "team_boxes": len(team), "team_labelled": sum(t["via"] == "labelled" for t in team)}
    return out, st_out


def relabel_file(src: str | Path, dst: str | Path, labeler_dir: str | Path = "fp_labeler",
                 repo: str | Path = ".", match_iou: float = 0.5, add_unmatched: bool = True,
                 dataset_cracks: bool = True, positive: frozenset = VERIFIER_POSITIVE) -> dict:
    rows = [json.loads(ln) for ln in open(src) if ln.strip()]
    damage = None
    if dataset_cracks:
        from damage_labels import DamageLabels
        damage = DamageLabels(repo)
    out, st = relabel_proposals(rows, load_team_boxes(labeler_dir, repo), match_iou, add_unmatched, damage, positive)
    tmp = Path(str(dst) + ".tmp")
    with open(tmp, "w") as fh:
        for r in out:
            fh.write(json.dumps(r) + "\n")
    tmp.replace(dst)
    return st
