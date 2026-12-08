#!/usr/bin/env python3
"""How well does the 5 fps tracker turn sightings into one record per pothole? (no labels)

Reference: the same cached detections tracked at the full 30 fps with plain IoU matching
(no road-plane motion, so the reference does not share the motion model under test), reset
at the cuts verified by eye. Between two 30 fps frames a pothole moves 6x less than between
two 5 fps samples, so IoU association is much easier there. A reference track seen on >= 3
sampled frames with a best score >= ``--start`` counts as one "pseudo-pothole". This is a
proxy: the reference can itself split or merge potholes, and nothing here says whether a
track is a real pothole.

Each 5 fps variant gets exactly the same detections on the sampled frames, so only the
association differs. Reported per variant:
  records          tracks with >= min_hits sightings (what the unit would save)
  split_rate       share of pseudo-potholes spread over >= 2 records (duplicates)
  records_per_pp   records per pseudo-pothole
  impure_records   records holding sightings of >= 2 pseudo-potholes (wrong merges)
  cross_cut        records with sightings on both sides of a verified cut

    .venv/bin/python device/tools/eval_tracking.py --video ".../Take a pothole tour of Greater Sudbury.mp4" \
        --cache runs/device/cache/sudbury_ms_budget_384x640.npz
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.cuts import CutDetector  # noqa: E402
from pipeline.motion import ChainedMotion, RoadMotion  # noqa: E402
from pipeline.tracker import Tracker  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# First frame of each new shot in the Sudbury video, checked by eye on frame strips
# (runs/device/cuts/): title card -> clips, 17 cuts between road clips, end fade.
SUDBURY_CUTS = [216, 365, 540, 855, 1412, 2614, 3086, 3737, 4175, 4601, 5163, 6188, 6829, 7346, 7759, 8476,
                9417, 10417, 12634]


def run_variant(dets_at, frames_sampled, Hs, cut_frames, *, start, floor, match, buffer, max_misses, min_hits,
                every, use_motion, reset_cuts):
    """Hs: frame -> homography from the previous processed frame (None = unknown)."""
    trk = Tracker(start=start, floor=floor, match=match, buffer=buffer, max_misses=max_misses,
                  min_hits=min_hits, keep_frames=False)
    assign = {}  # (frame, det idx) -> track id
    ended = []
    cut_set = sorted(cut_frames)
    prev = None
    for fi in frames_sampled:
        if reset_cuts and prev is not None and any(prev < c <= fi for c in cut_set):
            ended += trk.flush("cut")
        d = dets_at.get(fi, np.zeros((0, 6), np.float32))
        H = Hs.get(fi) if use_motion else None
        ended += trk.step(fi, fi / 30.0, d, H)
        for k, tid in trk.last_assign.items():
            assign[(fi, k)] = tid
        prev = fi
    ended += trk.flush("end")
    return assign, {t.id: t for t in ended}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--every", type=int, default=6)
    ap.add_argument("--start", type=float, default=0.25)
    ap.add_argument("--floor", type=float, default=0.005)
    ap.add_argument("--min-hits", type=int, default=2)
    ap.add_argument("--out", default="runs/device/tracking_eval.json")
    a = ap.parse_args()

    z = np.load(ROOT / a.cache)
    dets_at = {int(k[1:]): z[k][z[k][:, 4] >= a.floor] for k in z.files}
    n = max(dets_at) + 1
    sampled = [f for f in range(n) if f % a.every == 0]

    # one decode pass: motion at 30 fps (for a motion reference check), the 5 fps motion candidates,
    # and the online cut detector
    cap = cv2.VideoCapture(a.video)
    m30, cutdet = RoadMotion(), CutDetector()
    chain = ChainedMotion(stride=1, width=320)  # what run_video.py uses
    direct = RoadMotion(quality=0.001, ransac_px=4.0, win=31, top=0.4)  # best direct 5 fps estimate
    H30, Hc, Hd, online_cuts, motion_ms = {}, {}, {}, [], []
    cuts = set(SUDBURY_CUTS)
    for fi in range(n):
        ok, f = cap.read()
        if not ok:
            break
        if cutdet.update(f):
            online_cuts.append(fi)
        if fi in cuts:
            m30.reset(); chain.reset(); direct.reset()
        H30[fi] = m30.update(f)
        chain.step(f, fi)
        if fi % a.every == 0:
            Hc[fi] = chain.take()
            Hd[fi] = direct.update(f)
            motion_ms.append(sum(chain.ms[-a.every:]))
    common = dict(start=a.start, floor=a.floor, min_hits=a.min_hits)
    # reference at 30 fps: IoU + constant velocity, no homography; 0.2 s of misses allowed
    ref_assign, ref_tracks = run_variant(dets_at, list(range(n)), {}, cuts, match=0.2, buffer=0.3, max_misses=6,
                                         every=1, use_motion=False, reset_cuts=True, **common)
    ref_motion_assign, _ = run_variant(dets_at, list(range(n)), H30, cuts, match=0.2, buffer=0.3, max_misses=6,
                                       every=1, use_motion=True, reset_cuts=True, **common)
    # sanity: how often do the two 30 fps references agree on pairs of sampled detections?
    ref_of = {k: v for k, v in ref_assign.items() if k[0] % a.every == 0}
    pseudo = defaultdict(list)
    for k, tid in ref_of.items():
        pseudo[tid].append(k)
    pp = {tid: ks for tid, ks in pseudo.items()
          if len({f for f, _ in ks}) >= 3 and max(dets_at[f][i, 4] for f, i in ks) >= a.start}

    def pairs(assign, keys):
        by = defaultdict(set)
        for k in keys:
            if k in assign:
                by[assign[k]].add(k)
        return {(x, y) for s in by.values() for x in s for y in s if x < y}

    keys = [k for ks in pp.values() for k in ks]
    p_ref, p_mot = pairs(ref_assign, keys), pairs(ref_motion_assign, keys)
    ref_agreement = len(p_ref & p_mot) / max(1, len(p_ref | p_mot))

    cut_list = sorted(cuts)
    base = dict(use_motion=True, reset_cuts=True, match=0.2, buffer=0.3, max_misses=2, H="chain")
    variants = {
        "chained motion + cut reset (proposed)": base,
        "chained motion, no cut reset": dict(base, reset_cuts=False),
        "direct 5fps motion + cut reset": dict(base, H="direct"),
        "no motion (const. velocity) + cut reset": dict(base, use_motion=False),
        "no motion, no buffer (plain IoU) + cut reset": dict(base, use_motion=False, buffer=0.0),
        "chained, buffer 0": dict(base, buffer=0.0),
        "chained, buffer 0.6": dict(base, buffer=0.6),
        "chained, match 0.1": dict(base, match=0.1),
        "chained, match 0.3": dict(base, match=0.3),
        "chained, max_misses 1": dict(base, max_misses=1),
        "chained, max_misses 4": dict(base, max_misses=4),
    }
    results = {}
    for name, v in variants.items():
        v = dict(v)
        Hsrc = {"chain": Hc, "direct": Hd}[v.pop("H")]
        assign, tracks = run_variant(dets_at, sampled, Hsrc, cuts, every=a.every, **v, **common)
        recs = {tid for tid, t in tracks.items() if t.hits >= a.min_hits}
        per_pp = [len({assign[k] for k in ks if k in assign and assign[k] in recs}) for ks in pp.values()]
        pp_of = {k: tid for tid, ks in pp.items() for k in ks}
        impure = cross = 0
        for tid in recs:
            ks = [(s.frame, None) for s in tracks[tid].sightings]
            mine = [k for k, t in assign.items() if t == tid]
            refs = Counter(pp_of[k] for k in mine if k in pp_of)
            if len(refs) >= 2:
                impure += 1
            fr = [s.frame for s in tracks[tid].sightings]
            if any(min(fr) < c <= max(fr) for c in cut_list):
                cross += 1
        per_pp = np.array(per_pp)
        results[name] = {"records": len(recs), "pseudo_potholes": int(len(pp)),
                         "pp_with_no_record": int((per_pp == 0).sum()),
                         "split_rate": round(float((per_pp >= 2).mean()), 3),
                         "records_per_pp_when_recorded": round(float(per_pp[per_pp > 0].mean()), 3),
                         "impure_records": impure, "cross_cut_records": cross}
        print(f"{name:45s} {json.dumps(results[name])}")
    out = {"video": a.video, "cache": a.cache, "every": a.every, **common,
           "verified_cuts": cut_list, "online_cut_detector": online_cuts,
           "online_vs_verified": {"missed": sorted(set(cut_list) - set(online_cuts)),
                                  "extra": sorted(set(online_cuts) - set(cut_list))},
           "reference_tracks_pseudo_potholes": len(pp),
           "reference_pair_agreement_iou_vs_motion_at_30fps": round(ref_agreement, 3),
           "chained_motion_ms_per_processed_frame_this_pc": {"median": round(float(np.median(motion_ms)), 1),
                                                             "p95": round(float(np.percentile(motion_ms, 95)), 1)},
           "chained_steps_ok_share": round(chain.ok_steps / max(chain.steps, 1), 3),
           "variants": results}
    (ROOT / a.out).write_text(json.dumps(out, indent=2))
    print(json.dumps({k: out[k] for k in ("online_vs_verified", "reference_tracks_pseudo_potholes",
                                          "reference_pair_agreement_iou_vs_motion_at_30fps",
                                          "chained_motion_ms_per_processed_frame_this_pc", "chained_steps_ok_share")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
