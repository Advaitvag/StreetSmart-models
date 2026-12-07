#!/usr/bin/env python3
"""Crack and road-degradation boxes that the datasets already label.

Since 2026-12-06 (user decision) pothole, crack and road degradation are one
class in both stages. Only two sources label cracks/degradation:

* RDD2022 (``datasets/RDD_SPLIT``): D00 longitudinal, D10 transverse, D20
  alligator crack (raw classes 0, 1, 2). D40 (raw 4) is the pothole class, and
  raw 3 is markings/crosswalks/manholes, which stay non-damage.
* CuratedRGB: crack (raw 0) and surface erosion (raw 2); raw 1 is pothole.

The other sources label potholes only, so their cracks are unlabelled.

Boxes come from the upstream label files, looked up by image name, the same way
``build_multiclass_split.py`` built ``clean_split_v5_mc_1280`` (prefixes
``RDD_``, ``neg_RDD_``, ``evalneg_RDD_``, ``CuratedRGB_`` are stripped). This
works for every split, including test and the eval-only negatives, which
v5_mc does not cover.
"""

from __future__ import annotations

from pathlib import Path

RDD_DIR = "datasets/RDD_SPLIT"
CUR_DIR = "datasets/A Curated RGB Dataset for Real-Time Road Damage De/Data Y12 Final"
RDD_DAMAGE = {0: "longitudinal_crack", 1: "transverse_crack", 2: "alligator_crack"}
CUR_DAMAGE = {0: "crack_generic", 2: "surface_erosion"}
PREFIXES = ("evalneg_RDD_", "neg_RDD_", "RDD_", "CuratedRGB_")


class DamageLabels:
    def __init__(self, repo: str | Path = "."):
        repo = Path(repo)
        self.rdd = {p.stem: p for s in ("train", "val", "test") for p in (repo / RDD_DIR / s / "labels").glob("*.txt")}
        self.cur = {p.stem: p for s in ("train", "valid") for p in (repo / CUR_DIR / s / "labels").glob("*.txt")}
        if not self.rdd or not self.cur:
            raise SystemExit("upstream RDD / CuratedRGB labels not found (is the data SSD mounted?)")
        self._cache: dict[str, list[tuple[str, list[float]]]] = {}

    @staticmethod
    def _stem(name: str) -> str:
        st = Path(name).stem
        for pre in PREFIXES:
            if st.startswith(pre):
                return st[len(pre):]
        return st

    def boxes(self, name: str, source: str) -> list[tuple[str, list[float]]]:
        """[(class name, normalized xyxy)] for an image; [] for pothole-only sources."""
        if source.startswith("RDD"):
            table, cmap = self.rdd, RDD_DAMAGE
        elif source.startswith("CuratedRGB"):
            table, cmap = self.cur, CUR_DAMAGE
        else:
            return []
        key = f"{source[:3]}:{Path(name).name}"
        if key in self._cache:
            return self._cache[key]
        st = self._stem(name)
        if st not in table:
            raise KeyError(f"no upstream label for {name} ({source})")
        out = []
        for ln in table[st].read_text().splitlines():
            v = ln.split()
            if len(v) < 5 or int(float(v[0])) not in cmap:
                continue
            cx, cy, w, h = map(float, v[1:5])
            x0, x1 = max(cx - w / 2, 0.0), min(cx + w / 2, 1.0)
            y0, y1 = max(cy - h / 2, 0.0), min(cy + h / 2, 1.0)
            if x1 - x0 > 1e-4 and y1 - y0 > 1e-4:
                out.append((cmap[int(float(v[0]))], [x0, y0, x1, y1]))
        self._cache[key] = out
        return out
