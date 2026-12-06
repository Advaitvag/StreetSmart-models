#!/usr/bin/env python3
"""Build a deterministic, image-disjoint, equal 3-way split manifest for fp_labeler.

Reads Stage-1 non-duplicate false positives (``neg_fp`` and ``clean_pos_fp``)
from ``runs/stage1_proposals_clean_v2_p02/proposals_train.jsonl``, groups them
by unique source image, and assigns each image deterministically to one of
Advait, Raihan, or Sahil so that:
  1. Zero source images are shared across annotators.
  2. Every annotator gets an exact equal share in Level 1 (>= 0.10),
     Level 2 (0.05 - 0.10), and Level 3 (0.02 - 0.05).

Before the split, duplicate proposals (the same object boxed twice in one image,
or at the same place in a near-identical frame) are removed with
``dedupe.find_duplicates``; only the highest-confidence box of each object is
shown. ``duplicates.json`` maps every removed proposal to the kept one, so its
label can be copied over when the labels are used.

Also initializes separate per-person JSON files in ``fp_labeler/annotations/``
if they do not already exist.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

from dedupe import find_duplicates

ANNOTATORS = ["Advait", "Raihan", "Sahil"]

LEVELS = [
    {
        "level": 1,
        "name": "Level 1 · Conf >= 0.10",
        "short": "Conf >= 0.10",
        "min_conf": 0.10,
        "max_conf": 1.01,
        "description": "Highest-confidence false positives. Complete 100% to unlock Level 2.",
    },
    {
        "level": 2,
        "name": "Level 2 · Conf 0.05 - 0.10",
        "short": "0.05 - 0.10",
        "min_conf": 0.05,
        "max_conf": 0.10,
        "description": "Medium-confidence false positives. Complete 100% to unlock Level 3.",
    },
    {
        "level": 3,
        "name": "Level 3 · Conf 0.02 - 0.05",
        "short": "0.02 - 0.05",
        "min_conf": 0.02,
        "max_conf": 0.05,
        "description": "Low-confidence tail proposals for complete hard-negative coverage.",
    },
]

# Display order is grouped by meaning (damage, road features, lighting, surface stains and
# debris, not road, unsure). "key" is the keyboard shortcut and follows the display order:
# 1-9, 0, then q w e r t y i o p a s d f (u = next unlabeled, b = box, z = zoom).
# Labels are stored by id, so changing a key or the order never changes saved labels.
LABELS = [
    {"id": "pothole", "key": "1", "name": "Pothole", "hint": "Real missed pothole / deep road cavity", "color": "#ef4444"},
    {"id": "degraded_road", "key": "2", "name": "Degraded Road", "hint": "Worn, raveled or broken-up surface, no distinct hole", "color": "#b91c1c"},
    {"id": "crack", "key": "3", "name": "Crack", "hint": "Unsealed road crack or alligator cracking", "color": "#f97316"},
    {"id": "repaired_crack", "key": "4", "name": "Repaired Crack", "hint": "Sealed / tar-filled crack (black seam)", "color": "#eab308"},
    {"id": "repair_patch", "key": "5", "name": "Repair Patch", "hint": "Asphalt patch / utility trench repair", "color": "#a855f7"},
    {"id": "manhole_cover", "key": "6", "name": "Manhole Cover", "hint": "Circular or square utility cover", "color": "#3b82f6"},
    {"id": "drain", "key": "7", "name": "Drain", "hint": "Storm drain, grate, or catch basin", "color": "#06b6d4"},
    {"id": "road_marking", "key": "8", "name": "Road Marking", "hint": "Painted lines, arrows, crosswalks, worn paint", "color": "#e5e7eb"},
    {"id": "raised_lane_marker", "key": "9", "name": "Raised Lane Marker", "hint": "Cat's eye reflector / botts' dots / stud", "color": "#ec4899"},
    {"id": "speed_bump", "key": "0", "name": "Speed Bump", "hint": "Raised hump or speed table across the road", "color": "#c084fc"},
    {"id": "bridge_joint", "key": "q", "name": "Bridge Joint", "hint": "Expansion joint on a bridge, or the bridge structure", "color": "#6366f1"},
    {"id": "road_partition", "key": "w", "name": "Road Partition", "hint": "Median, divider or barrier between lanes", "color": "#94a3b8"},
    {"id": "shadow", "key": "e", "name": "Shadow", "hint": "Tree, pole, or vehicle shadow / dark glare", "color": "#64748b"},
    {"id": "sun_spot", "key": "r", "name": "Sun Spot", "hint": "Bright patch of sunlight inside shade (light through leaves)", "color": "#fde047"},
    {"id": "wet_spot", "key": "t", "name": "Wet Spot", "hint": "Damp patch, stain or puddle on intact road (no hole)", "color": "#0ea5e9"},
    {"id": "dry_patch", "key": "y", "name": "Dry Patch", "hint": "Dry spot between wet areas", "color": "#fcd34d"},
    {"id": "tire_mark", "key": "i", "name": "Tire Mark", "hint": "Tire tracks or skid marks on the road", "color": "#78716c"},
    {"id": "dirt", "key": "o", "name": "Dirt", "hint": "Mud, sand, soil or gravel lying on the road", "color": "#92400e"},
    {"id": "trash", "key": "p", "name": "Trash", "hint": "Litter, bags, debris or objects on the road", "color": "#84cc16"},
    {"id": "clean_road", "key": "a", "name": "Clean Road", "hint": "Plain intact road surface, nothing notable", "color": "#22c55e"},
    {"id": "off_road", "key": "s", "name": "Off-Road", "hint": "Not road: curb, sidewalk, grass, snow, sky, trees, poles, streetlights, car hood/parts, windshield or hood reflections", "color": "#14b8a6"},
    {"id": "unclear", "key": "d", "name": "Unclear", "hint": "Can't tell what it is", "color": "#9ca3af"},
    {"id": "other", "key": "f", "name": "Other", "hint": "Anything else — type what it is", "color": "#f59e0b", "requires_text": True},
]


def get_level(conf: float) -> int:
    if conf >= 0.10:
        return 1
    if conf >= 0.05:
        return 2
    return 3


def main() -> int:
    labeler_dir = Path(__file__).resolve().parent
    repo_root = labeler_dir.parent
    proposals_path = repo_root / "runs/stage1_proposals_clean_v2_p02/proposals_train.jsonl"
    if not proposals_path.exists():
        raise FileNotFoundError(f"Missing proposals file: {proposals_path}")

    raw_rows = []
    missing_images = 0
    for line in proposals_path.open():
        r = json.loads(line)
        if r.get("kind") not in ("neg_fp", "clean_pos_fp"):
            continue
        img_abs = Path(r["image"])
        if not img_abs.exists():
            missing_images += 1
            continue
        rel_img = img_abs.relative_to(repo_root).as_posix()
        lv = get_level(float(r["stage1_conf"]))
        box = [round(float(v), 6) for v in r["box"]]
        key = f"{rel_img}|{box[0]:.6f},{box[1]:.6f},{box[2]:.6f},{box[3]:.6f}|{r['stage1_conf']}"
        item_id = "fp_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
        raw_rows.append(
            {
                "id": item_id,
                "image": rel_img,
                "source": str(r["source"]),
                "kind": str(r["kind"]),
                "level": lv,
                "stage1_conf": round(float(r["stage1_conf"]), 5),
                "area": round(float(r["area"]), 6),
                "box": box,
            }
        )

    if missing_images:
        print(f"Warning: skipped {missing_images} rows with missing images on disk.")

    raw_rows, dup_of, dedupe_stats = find_duplicates(raw_rows, repo_root)
    print(f"Duplicates removed: {dedupe_stats}")
    (labeler_dir / "duplicates.json").write_text(json.dumps(
        {"stats": dedupe_stats, "dup_of": dict(sorted(dup_of.items()))}, indent=1) + "\n")

    # Group by unique image so no image is ever shared between annotators.
    by_img: dict[str, list[dict]] = defaultdict(list)
    counts_by_img: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for row in raw_rows:
        by_img[row["image"]].append(row)
        counts_by_img[row["image"]][row["level"] - 1] += 1

    all_tot = [sum(v[i] for v in counts_by_img.values()) for i in range(3)]
    targets = [t / len(ANNOTATORS) for t in all_tot]

    sorted_imgs = sorted(
        counts_by_img.items(),
        key=lambda kv: (-kv[1][0], -kv[1][1], -kv[1][2], kv[0]),
    )

    totals = {p: [0, 0, 0] for p in ANNOTATORS}
    img_counts = {p: 0 for p in ANNOTATORS}
    img_owner: dict[str, str] = {}

    def loss(vec_counts: list[int]) -> float:
        return (
            (vec_counts[0] - targets[0]) ** 2 * 4.0
            + (vec_counts[1] - targets[1]) ** 2 * 2.0
            + (vec_counts[2] - targets[2]) ** 2 * 1.0
        )

    for rel_img, vec in sorted_imgs:
        best_p = min(
            ANNOTATORS,
            key=lambda p: (
                loss([totals[p][i] + vec[i] for i in range(3)]) - loss(totals[p]),
                totals[p][0] + vec[0],
                totals[p][1] + vec[1],
                totals[p][2] + vec[2],
                img_counts[p],
                p,
            ),
        )
        img_owner[rel_img] = best_p
        for i in range(3):
            totals[best_p][i] += vec[i]
        img_counts[best_p] += 1

    # Order each image's boxes consistently (highest conf first), and group sibling boxes together.
    def img_sort_key(rel_img: str) -> tuple[str, str]:
        return (hashlib.sha1(rel_img.encode("utf-8")).hexdigest()[:8], rel_img)

    ordered_items: list[dict] = []
    # Sort globally by (annotator, level, shuffled-but-deterministic image order, -stage1_conf)
    for row in raw_rows:
        row["annotator"] = img_owner[row["image"]]
    raw_rows.sort(
        key=lambda r: (
            ANNOTATORS.index(r["annotator"]),
            r["level"],
            img_sort_key(r["image"]),
            -r["stage1_conf"],
            r["id"],
        )
    )

    # Annotate per-(image, level) box index for crisp multi-box context badges ("Box 1 of 2").
    per_img_lvl: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for r in raw_rows:
        per_img_lvl[(r["image"], r["level"])].append(r)
    for group in per_img_lvl.values():
        n = len(group)
        for idx, r in enumerate(group, start=1):
            r["img_box_index"] = idx
            r["img_box_total"] = n

    manifest = {
        "version": 2,
        "source_proposals": "runs/stage1_proposals_clean_v2_p02/proposals_train.jsonl",
        "annotators": ANNOTATORS,
        "levels": LEVELS,
        "labels": LABELS,
        "summary": {
            "dedupe": dedupe_stats,
            "total_items": len(raw_rows),
            "unique_images": len(by_img),
            "per_annotator": {
                p: {
                    "level_1": totals[p][0],
                    "level_2": totals[p][1],
                    "level_3": totals[p][2],
                    "total": sum(totals[p]),
                    "unique_images": img_counts[p],
                }
                for p in ANNOTATORS
            },
        },
        "items": raw_rows,
    }

    out_manifest = labeler_dir / "manifest.json"
    out_manifest.write_text(json.dumps(manifest, separators=(",", ":")) + "\n")
    print(f"Wrote {out_manifest} ({out_manifest.stat().st_size / 1024:.1f} KB)")
    print(json.dumps(manifest["summary"], indent=2))

    # Initialize separate per-person annotation files if absent.
    ann_dir = labeler_dir / "annotations"
    ann_dir.mkdir(parents=True, exist_ok=True)
    for person in ANNOTATORS:
        ann_file = ann_dir / f"{person.lower()}.json"
        if not ann_file.exists():
            init_payload = {
                "annotator": person,
                "version": 1,
                "last_level": 1,
                "last_index_by_level": {"1": 0, "2": 0, "3": 0},
                "updated_at": None,
                "labels": {},
            }
            ann_file.write_text(json.dumps(init_payload, indent=2, sort_keys=True) + "\n")
            print(f"Initialized {ann_file}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
