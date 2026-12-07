#!/usr/bin/env python3
"""Report-level TP:FP metric: the number the team ships on (decided 2026-12-05).

Target: at least 3 true reports per false report (TP:FP >= 3, precision >= 75%),
where a true positive is a *reported pothole*, not a box at IoU 0.5.

Counting rule (fixed before any result was read):

* A report is one output box (after the pipeline's merge step, which on the
  device stands in for merging boxes of the same object).
* Boxes are taken per image in score order. A box whose IoU with a labelled,
  not-yet-reported pothole is >= ``iou_thr`` (default 0.1: a loose box still
  points at the right pothole) reports it: **TP**. A box that only overlaps
  (>= ``iou_thr``) potholes already reported is a **duplicate**: counted as
  neither (GPS clustering would merge it into the existing report). Any other
  box is a **FP**, including every box on a pothole-free frame.
* Recall = reported potholes / labelled potholes.
* ``R@3:1`` = highest recall over score thresholds at which TP >= 3 * FP.
  Because this picks the threshold on the data it scores, it compares
  pipelines; the deployment number is recall and TP:FP on test **at the
  threshold chosen on val** (``at_threshold``).
* With ``contain`` set (the merged road-damage target, 2026-12-06), a box also
  hits a label when at least that share of the box lies inside it: crack
  labels are long, thin boxes, and a box on part of a labelled crack has a low
  IoU with it while still pointing at it.
* With ``min_area`` > 0, labelled potholes smaller than that fraction of the
  image are "ignore" (COCO style, as ``eval_false_alarms.match``): a box that
  only hits ignore potholes, or an unmatched box smaller than min_area, is dropped.

Pothole-free frames exclude BharatPotHole empty frames (they hide unlabelled
potholes), as in every false-alarm figure since 2026-11-28.

Also here: the merge step (greedy NMS + containment suppression), grouped
bootstrap for confidence intervals, and recording/sequence group keys.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from build_clean_split import UnionFind, family_keys
from eval_false_alarms import area, iou

TARGET_RATIO = 3.0
REPORT_IOU = 0.1


# ---------------------------------------------------------------- merge step
def merge_boxes(boxes: np.ndarray, nms_iou: float, contain: float | None) -> np.ndarray:
    """Greedy, score-ordered: drop a box whose IoU with a kept box is >= nms_iou,
    or (if ``contain``) whose intersection covers >= contain of the smaller box."""
    if len(boxes) < 2:
        return boxes
    b = boxes[np.argsort(-boxes[:, 4], kind="stable")]
    m = iou(b[:, :4], b[:, :4])
    sup = m >= nms_iou
    if contain is not None:
        a = area(b[:, :4])
        ix = np.maximum(0, np.minimum(b[:, None, 2], b[None, :, 2]) - np.maximum(b[:, None, 0], b[None, :, 0]))
        iy = np.maximum(0, np.minimum(b[:, None, 3], b[None, :, 3]) - np.maximum(b[:, None, 1], b[None, :, 1]))
        sup |= (ix * iy) / np.maximum(np.minimum(a[:, None], a[None, :]), 1e-12) >= contain
    dead = np.zeros(len(b), bool)
    keep = []
    for i in range(len(b)):
        if dead[i]:
            continue
        keep.append(i)
        dead[i + 1:] |= sup[i, i + 1:]
    return b[keep]


# ---------------------------------------------------------------- labelling
def report_labels(pred: np.ndarray, gt: np.ndarray, iou_thr: float = REPORT_IOU,
                  min_area: float = 0.0, contain: float | None = None) -> np.ndarray:
    """Per box (pred sorted by score, high first): 1 TP, 0 FP, 2 duplicate, -1 dropped."""
    lab = np.zeros(len(pred), int)
    if not len(pred):
        return lab
    if not len(gt):
        if min_area:
            lab[area(pred[:, :4]) < min_area] = -1
        return lab
    ign = area(gt) < min_area if min_area else np.zeros(len(gt), bool)
    m = iou(pred[:, :4], gt)
    hits = m >= iou_thr
    if contain is not None:
        p = pred[:, :4]
        ix = np.maximum(0, np.minimum(p[:, None, 2], gt[None, :, 2]) - np.maximum(p[:, None, 0], gt[None, :, 0]))
        iy = np.maximum(0, np.minimum(p[:, None, 3], gt[None, :, 3]) - np.maximum(p[:, None, 1], gt[None, :, 1]))
        hits |= (ix * iy) / np.maximum(area(p)[:, None], 1e-12) >= contain
    used = np.zeros(len(gt), bool)
    for i in range(len(pred)):
        hit = hits[i]
        free = np.where(hit & ~used & ~ign)[0]
        if len(free):
            used[free[np.argmax(m[i, free])]] = True
            lab[i] = 1
        elif (hit & ~ign).any():
            lab[i] = 2
        elif min_area and ((hit & ign).any() or area(pred[i:i + 1, :4])[0] < min_area):
            lab[i] = -1
    return lab


class Scored:
    """All boxes of one pipeline on one image set, labelled, globally sorted by score."""

    def __init__(self, preds: dict, pos: list[str], gts: dict, neg: list[str],
                 iou_thr: float = REPORT_IOU, min_area: float = 0.0, contain: float | None = None):
        self.images = list(pos) + list(neg)
        self.npos_img = np.zeros(len(self.images))
        sc, lb, im = [], [], []
        self.neg_idx = np.arange(len(pos), len(self.images))
        for k, p in enumerate(self.images):
            pr = np.array([b[:5] for b in preds.get(p, [])], float).reshape(-1, 5)
            if len(pr):
                pr = pr[np.argsort(-pr[:, 4], kind="stable")]
            g = gts.get(p, np.zeros((0, 4))) if k < len(pos) else np.zeros((0, 4))
            if len(g):
                self.npos_img[k] = (area(g) >= min_area).sum() if min_area else len(g)
            lab = report_labels(pr, g, iou_thr, min_area, contain)
            ok = lab >= 0
            sc.append(pr[ok, 4]), lb.append(lab[ok]), im.append(np.full(ok.sum(), k))
        s = np.concatenate(sc) if sc else np.zeros(0)
        o = np.argsort(-s, kind="stable")
        self.score = s[o]
        self.label = np.concatenate(lb)[o]
        self.img = np.concatenate(im)[o].astype(int)
        self.npos = float(self.npos_img.sum())
        # last index of each run of equal scores = valid threshold points
        self.cut = np.r_[np.where(np.diff(self.score) != 0)[0], len(self.score) - 1] if len(self.score) else np.zeros(0, int)

    def _curve(self, w_img: np.ndarray | None = None):
        w = np.ones(len(self.score)) if w_img is None else w_img[self.img]
        tp = np.cumsum((self.label == 1) * w)[self.cut]
        fp = np.cumsum((self.label == 0) * w)[self.cut]
        dup = np.cumsum((self.label == 2) * w)[self.cut]
        npos = self.npos if w_img is None else float((self.npos_img * w_img).sum())
        return tp, fp, dup, npos

    def at_ratio(self, ratio: float = TARGET_RATIO, w_img: np.ndarray | None = None) -> dict:
        if not len(self.cut):
            return {"recall": 0.0, "thr": None, "tp": 0, "fp": 0, "dup": 0}
        tp, fp, dup, npos = self._curve(w_img)
        ok = np.where((tp >= ratio * fp) & (tp > 0))[0]
        if not len(ok):
            return {"recall": 0.0, "thr": None, "tp": 0, "fp": 0, "dup": 0}
        i = ok[np.argmax(tp[ok])]
        return {"recall": float(tp[i] / max(npos, 1e-9)), "thr": float(self.score[self.cut[i]]),
                "tp": float(tp[i]), "fp": float(fp[i]), "dup": float(dup[i])}

    def at_threshold(self, thr: float, w_img: np.ndarray | None = None) -> dict:
        """Counts at a fixed threshold; with ``w_img`` the TP/FP/dup counts and
        recall are weighted per image (e.g. pothole-free frames upweighted)."""
        sel = self.score >= thr
        w = np.ones(len(self.score)) if w_img is None else w_img[self.img]
        lab, ws = self.label[sel], w[sel]
        tp, fp, dup = float(ws[lab == 1].sum()), float(ws[lab == 0].sum()), float(ws[lab == 2].sum())
        npos = self.npos if w_img is None else float((self.npos_img * w_img).sum())
        neg_hit = np.isin(self.neg_idx, self.img[sel]).mean() if len(self.neg_idx) else 0.0
        return {"thr": thr, "recall": tp / max(npos, 1e-9), "tp": tp, "fp": fp, "dup": dup,
                "ratio": tp / fp if fp else float("inf"), "precision": tp / max(tp + fp, 1e-9),
                "free_frames_flagged": float(neg_hit), "weighted": w_img is not None}

    def free_flag_by_group(self, thr: float, groups: dict[str, str]) -> dict[str, float]:
        """Share of pothole-free frames with any box >= thr, per group label."""
        hit = set(self.img[self.score >= thr].tolist())
        acc = defaultdict(lambda: [0, 0])
        for k in self.neg_idx:
            g = groups.get(self.images[k], "?")
            acc[g][0] += k in hit
            acc[g][1] += 1
        return {g: round(a / b, 3) for g, (a, b) in sorted(acc.items())}

    def recall_by_group(self, thr: float, groups: dict[str, str]) -> dict[str, float]:
        sel = self.score >= thr
        hit = np.bincount(self.img[sel][self.label[sel] == 1], minlength=len(self.images))
        out = defaultdict(lambda: [0.0, 0.0])
        for k, p in enumerate(self.images):
            if self.npos_img[k]:
                out[groups[p]][0] += hit[k]
                out[groups[p]][1] += self.npos_img[k]
        return {g: round(a / b, 3) for g, (a, b) in sorted(out.items())}


# ---------------------------------------------------------------- bootstrap
def bootstrap_weights(group_of_img: np.ndarray, n_boot: int, seed: int = 0):
    """Yield per-image weights for grouped resampling (groups drawn with replacement)."""
    rng = np.random.default_rng(seed)
    ng = int(group_of_img.max()) + 1
    for _ in range(n_boot):
        cnt = np.bincount(rng.integers(0, ng, ng), minlength=ng)
        yield cnt[group_of_img].astype(float)


def paired_ci(a: Scored, b: Scored, group_of_img: np.ndarray, n_boot: int = 2000,
              ratio: float = TARGET_RATIO, seed: int = 0, base_w: np.ndarray | None = None) -> dict:
    """95% percentile CI of R@ratio for a, b and a - b (same resamples; a and b
    must be built on the same image list). ``base_w``: fixed per-image weights
    (e.g. pothole-free frames upweighted) multiplied into every resample."""
    assert a.images == b.images
    ra, rb = [], []
    for w in bootstrap_weights(group_of_img, n_boot, seed):
        if base_w is not None:
            w = w * base_w
        ra.append(a.at_ratio(ratio, w)["recall"])
        rb.append(b.at_ratio(ratio, w)["recall"])
    ra, rb = np.array(ra), np.array(rb)
    q = lambda x: [float(np.percentile(x, 2.5)), float(np.percentile(x, 97.5))]  # noqa: E731
    return {"a": q(ra), "b": q(rb), "diff": q(ra - rb), "p_diff_le_0": float((ra - rb <= 0).mean())}


# ---------------------------------------------------------------- groups
SA_RE = re.compile(r"G(\d{3})(\d{4})")


def group_ids(images: list[str], sources: dict[str, str], neg_dir: Path,
              sa_gap: int = 300, hrp_block: int = 100, extra_neg_dirs: tuple[Path, ...] = ()) -> np.ndarray:
    """Recording/sequence groups (same keys as make_oof_folds, without the
    dHash/embedding near-dup pass): Bharat drives, PData sessions, RDD
    sequences, Roboflow copies, Stellenbosch GoPro runs, HRP4K frame blocks.
    Negatives from negatives_v2 are keyed by their upstream file."""
    upstream = {}
    for d in (neg_dir, *extra_neg_dirs):
        if (d / "negatives.csv").exists():
            for r in csv.DictReader(open(d / "negatives.csv")):
                upstream[r["image"]] = (r["upstream"], r["source"])
    paths, srcs = [], []
    for p in images:
        name = Path(p).name
        if name in upstream:
            paths.append(Path(upstream[name][0]))
            srcs.append(upstream[name][1])
        else:
            paths.append(Path(p))
            srcs.append(sources.get(p, "Stellenbosch" if "stellenbosch" in p else "?"))
    keys = family_keys(paths, srcs)
    sa = defaultdict(list)
    for i, (p, s) in enumerate(zip(paths, srcs)):
        if s == "Stellenbosch" and (m := SA_RE.search(p.stem)):
            sa[m.group(1)].append((int(m.group(2)), i))
        elif s == "HRP4K" and p.stem.isdigit():
            keys[i].append(f"hrp:{int(p.stem) // hrp_block}")
    for seq, members in sa.items():
        members.sort()
        run, prev = 0, None
        for fr, i in members:
            if prev is not None and fr - prev > sa_gap:
                run += 1
            keys[i].append(f"sa:{seq}:{run}")
            prev = fr
    uf = UnionFind(len(images))
    first: dict[str, int] = {}
    for i, ks in enumerate(keys):
        for k in ks:
            if k in first:
                uf.union(first[k], i)
            else:
                first[k] = i
    roots = {}
    return np.array([roots.setdefault(uf.find(i), len(roots)) for i in range(len(images))])
