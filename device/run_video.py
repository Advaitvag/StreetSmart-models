#!/usr/bin/env python3
"""Run the whole on-device pipeline on a video file: the same loop the board runs on the camera.

    # PC (ONNX Runtime), Sudbury test video
    .venv/bin/python device/run_video.py --video ".../Take a pothole tour of Greater Sudbury.mp4" \
        --out runs/device/sudbury --annotate
    # board (RKNN Lite): same command with the .rknn files (--detector/--roadseg/--face/--vehicle)

Per camera frame: the cut/gap detector and one road-motion step (cheap, CPU). Every
``--every``-th frame (6 = 5 fps from 30 fps): pothole boxes -> tracker (boxes moved with the
chained road homography). When a track ends with >= ``--min-hits`` sightings, on its best
frame: road mask -> road share of the best box, then faces and vehicles are found and blurred,
and the record + blurred crop + blurred frame are saved. The road mask runs once per record,
not per frame: the record only uses the best sighting's road share, so the value is the same
with ~4.8x fewer calls on Sudbury (``--road-every-frame`` restores the per-frame mask, for
the annotated video's road overlay and ``road_share_mean``).

Video files have no GPS, so the moving gate and map placement are skipped here (records
carry ``gps: null``) and the motion model is estimated from the images.

Writes <out>/records/*.json|jpg, <out>/tracks.jsonl (every ended track, also the dropped
ones), <out>/summary.json (counts and per-stage timings), and with --annotate
<out>/annotated.mp4 (5 fps, 1280x720).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline.backends import Model  # noqa: E402
from pipeline.cuts import CutDetector  # noqa: E402
from pipeline.detector import Detector  # noqa: E402
from pipeline.motion import ChainedMotion  # noqa: E402
from pipeline.privacy import Privacy, YuNet  # noqa: E402
from pipeline.records import build_record, save_record  # noqa: E402
from pipeline.roadseg import RoadSeg, road_share  # noqa: E402
from pipeline.tracker import Tracker  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
M = "runs/device/models/"
# road-motion settings (tools/eval_motion.py on Sudbury picks these; see Device_ML_Pipeline.md)
MOTION_KW: dict = {"width": 320}  # chained every camera frame: 28.7% next-sample hit vs 10.4% for no motion


def color(i: int) -> tuple[int, int, int]:
    r = np.random.default_rng(i)
    return tuple(int(v) for v in r.integers(64, 256, 3))


def pct(v: list[float]) -> dict:
    if not v:
        return {}
    return {"median": round(float(np.median(v)), 1), "p95": round(float(np.percentile(v, 95)), 1), "n": len(v)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start-s", type=float, default=0.0)
    ap.add_argument("--end-s", type=float, default=None)
    ap.add_argument("--every", type=int, default=6, help="process every Nth camera frame (6 = 5 fps at 30 fps)")
    ap.add_argument("--detector", default=M + "detector_ms_budget_384x640.onnx")
    ap.add_argument("--roadseg", default=M + "roadseg_segformer_b0_288x512.onnx", help="'none' to skip")
    ap.add_argument("--face", default=M + "face_yunet_1088x1920.onnx", help="'none' to skip")
    ap.add_argument("--vehicle", default=M + "vehicle_yolo26s_coco_384x640.onnx",
                    help="vehicles to blur (hides their plates); 'none' to skip")
    ap.add_argument("--plate", default="none",
                    help="optional plate model on top of the vehicle blur, e.g. " + M + "plate_yolo11s_1088x1920.onnx")
    ap.add_argument("--vehicle-floor", type=float, default=None, help="default: the model's .json (0.1)")
    ap.add_argument("--face-floor", type=float, default=None)
    ap.add_argument("--plate-floor", type=float, default=None)
    ap.add_argument("--face-max-px", type=float, default=300.0,
                    help="face boxes taller than this are not blurred (lens-dependent, ~0.4 x focal length in px; "
                         "0 = blur every face box)")
    ap.add_argument("--cores", type=int, nargs=3, default=[0, 1, 2], metavar=("DET", "SEG", "PRIV"),
                    help="NPU core per model on the board (ignored for ONNX)")
    ap.add_argument("--floor", type=float, default=0.005, help="lowest detector score kept")
    ap.add_argument("--start", type=float, default=0.25, help="score needed to open a track")
    ap.add_argument("--match", type=float, default=0.2, help="buffered IoU needed to join a track")
    ap.add_argument("--buffer", type=float, default=0.3)
    ap.add_argument("--max-misses", type=int, default=2)
    ap.add_argument("--min-hits", type=int, default=2)
    ap.add_argument("--hood-y", type=float, default=1.0, help="hood line as a fraction of frame height (1 = none)")
    ap.add_argument("--road-every-frame", action="store_true",
                    help="road mask on every processed frame (old default; for the annotated overlay and "
                         "road_share_mean) instead of once per record on its best frame")
    ap.add_argument("--no-motion", action="store_true")
    ap.add_argument("--motion-every", type=int, default=1,
                    help="follow the road every Nth camera frame between processed frames (must divide --every)")
    ap.add_argument("--no-cuts", action="store_true")
    ap.add_argument("--max-gap", type=float, default=1.0, help="seconds without a processed frame that end all tracks")
    ap.add_argument("--annotate", action="store_true")
    ap.add_argument("--blur-video", action="store_true", help="also blur faces/vehicles in every annotated frame")
    ap.add_argument("--det-cache", default=None, help="npz from tools/cache_detections.py: skip the detector")
    a = ap.parse_args()

    out = (ROOT / a.out) if not Path(a.out).is_absolute() else Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rec_dir = out / "records"
    det_model = Model(ROOT / a.detector, core=a.cores[0])
    det = Detector(det_model, floor=a.floor)
    cache = None
    if a.det_cache:
        z = np.load(ROOT / a.det_cache)
        cache = {int(k[1:]): z[k] for k in z.files if k.startswith("f")}
    seg = RoadSeg(Model(ROOT / a.roadseg, core=a.cores[1])) if a.roadseg != "none" else None
    face = YuNet(Model(ROOT / a.face, core=a.cores[2]), floor=a.face_floor) if a.face != "none" else None
    plate = Detector(Model(ROOT / a.plate, core=a.cores[2]), floor=a.plate_floor) if a.plate != "none" else None
    vehicle = Detector(Model(ROOT / a.vehicle, core=a.cores[2]), floor=a.vehicle_floor) if a.vehicle != "none" else None
    priv = Privacy(face, plate, vehicle, face_max_px=a.face_max_px or None) if (face or plate or vehicle) else None

    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    first = int(round(a.start_s * fps))
    last = int(round(a.end_s * fps)) if a.end_s else int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    trk = Tracker(start=a.start, floor=a.floor, match=a.match, buffer=a.buffer, max_misses=a.max_misses,
                  min_hits=a.min_hits, frame_hw=(H, W), bottom=a.hood_y * H)
    cuts = CutDetector()
    assert a.every % a.motion_every == 0, "--motion-every must divide --every"
    motion = ChainedMotion(stride=a.motion_every, **MOTION_KW)
    vw = None
    if a.annotate:
        vw = cv2.VideoWriter(str(out / "annotated.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), fps / a.every, (1280, 720))
    model_version = Path(a.detector).stem
    times: dict[str, list[float]] = {k: [] for k in ("read", "cut", "seg", "det_pre", "det_npu", "det_post",
                                                     "share", "motion", "track", "priv_face", "priv_vehicle", "priv_plate", "save")}
    stats = {"processed": 0, "resets_cut": 0, "resets_gap": 0, "motion_ok": 0, "tracks_ended": 0, "records": 0,
             "dropped_short": 0, "boxes_ge_start": 0, "boxes_kept": 0}
    tracks_f = open(out / "tracks.jsonl", "w")
    cut_pending, last_t, reset_frames = False, None, []

    def road_mask(frame):
        m = seg(frame)
        if a.hood_y < 1.0:
            m[int(a.hood_y * m.shape[0]):] = 0
        times["seg"].append(seg.model.last_ms)
        return m

    def finish(tracks) -> None:
        for tr in tracks:
            stats["tracks_ended"] += 1
            rec = build_record(tr, model_version=model_version, fps=fps, video=Path(a.video).name)
            keep = tr.hits >= a.min_hits
            tracks_f.write(json.dumps(dict(rec, kept=keep)) + "\n")
            if not keep:
                stats["dropped_short"] += 1
                continue
            img = None
            if seg is not None and not a.road_every_frame and tr.best_frame is not None:
                # once per record, on the unblurred best frame: same value as the per-frame mask gave
                # the exact best box: the record's copy is rounded to 0.1 px, which can shift a mask column
                rs = road_share(road_mask(tr.best_frame), tr.sightings[tr.best].box[None].astype(np.float32), (H, W))
                rec["road_share_best"] = round(float(rs[0]), 3)
            if tr.best_frame is not None:
                try:
                    if priv:
                        d = priv.detect(tr.best_frame)
                        for k in ("face", "vehicle", "plate"):
                            if getattr(priv, k) is not None:
                                times[f"priv_{k}"].append(priv.timing[f"{k}_ms"])
                        img = priv.apply(tr.best_frame, d)
                        # boxes (x1 y1 x2 y2 score, frame pixels) kept so the blur can be audited
                        rec["blurred"] = {k: [[round(float(x), 1) for x in b[:4]] + [round(float(b[4]), 3)]
                                              for b in d[k]] for k in ("faces", "vehicles", "plates", "faces_ignored")}
                    else:
                        img = tr.best_frame
                        rec["blurred"] = None
                except Exception as e:  # blur failed: save the record without images (REQ-04)
                    rec["blur_error"] = repr(e)
                    img = None
            t0 = time.perf_counter()
            save_record(rec_dir, rec, img)
            times["save"].append((time.perf_counter() - t0) * 1e3)
            stats["records"] += 1

    fi = first
    while fi < last:
        t0 = time.perf_counter()
        ok, frame = cap.read()
        if not ok:
            break
        t1 = time.perf_counter()
        if not a.no_cuts and cuts.update(frame):
            cut_pending = True
            motion.reset()  # never chain a homography across a cut
        t2 = time.perf_counter()
        if not a.no_motion:
            n_before = len(motion.ms)
            motion.step(frame, fi)
            if len(motion.ms) > n_before:
                times["motion"].append(motion.ms[-1])
        if fi % a.every:
            fi += 1
            continue
        times["read"].append((t1 - t0) * 1e3); times["cut"].append((t2 - t1) * 1e3)
        t = fi / fps
        reset = None
        if cut_pending:
            reset = "cut"
        elif last_t is not None and t - last_t > a.max_gap:
            reset = "gap"
        if reset:
            finish(trk.flush(reset))
            if reset == "gap":
                motion.reset()
                if not a.no_motion:
                    motion.step(frame, fi)  # re-seed with this frame
            stats["resets_cut" if reset == "cut" else "resets_gap"] += 1
            reset_frames.append(fi)
        cut_pending, last_t = False, t
        mask = road_mask(frame) if (seg is not None and a.road_every_frame) else None
        if cache is not None:
            dets = cache.get(fi, np.zeros((0, 6), np.float32))
            dets = dets[dets[:, 4] >= a.floor]
        else:
            dets = det(frame)
            times["det_pre"].append(det.timing["pre_ms"]); times["det_npu"].append(det.timing["npu_ms"])
            times["det_post"].append(det.timing["post_ms"])
        t3 = time.perf_counter()
        share = road_share(mask, dets[:, :4], (H, W)) if mask is not None else None
        times["share"].append((time.perf_counter() - t3) * 1e3)
        Hm = None
        if not a.no_motion:
            Hm = motion.take()
            stats["motion_ok"] += int(Hm is not None)
        t4 = time.perf_counter()
        ended = trk.step(fi, t, dets, Hm, frame, share)
        times["track"].append((time.perf_counter() - t4) * 1e3)
        finish(ended)
        stats["processed"] += 1
        stats["boxes_kept"] += len(dets)
        stats["boxes_ge_start"] += int((dets[:, 4] >= a.start).sum()) if len(dets) else 0
        if vw is not None:
            v = frame
            if a.blur_video and priv:
                v = priv.apply(v, priv.detect(v))
            v = v.copy()
            if mask is not None:
                mm = cv2.resize(mask, (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)
                v[mm] = (0.75 * v[mm] + 0.25 * np.array([0, 180, 0])).astype(np.uint8)
            for d in dets[dets[:, 4] >= a.start] if len(dets) else []:
                cv2.rectangle(v, (int(d[0]), int(d[1])), (int(d[2]), int(d[3])), (0, 255, 255), 1)
            for tr in trk.open:
                if tr.misses == 0:
                    b = tr.box.astype(int)
                    c = color(tr.id)
                    cv2.rectangle(v, (b[0], b[1]), (b[2], b[3]), c, 3)
                    cv2.putText(v, f"#{tr.id} {tr.sightings[-1].score:.2f}", (b[0], max(20, b[1] - 6)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.8, c, 2)
            label = f"t {t:6.1f}s  frame {fi}  open tracks {len(trk.open)}  records {stats['records']}"
            if reset:
                label += f"  RESET ({reset})"
            cv2.putText(v, label, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255) if reset else (255, 255, 255), 2)
            vw.write(cv2.resize(v, (1280, 720), interpolation=cv2.INTER_AREA))
        fi += 1
    finish(trk.flush("end"))
    tracks_f.close()
    if vw is not None:
        vw.release()
    dur = (fi - first) / fps
    stats["motion_steps"], stats["motion_steps_ok"] = motion.steps, motion.ok_steps
    summary = {"video": a.video, "seconds": round(dur, 1), "every": a.every, "settings": vars(a), **stats,
               "records_per_min": round(stats["records"] / max(dur / 60, 1e-9), 2),
               "reset_frames": reset_frames,
               "timing_ms_this_pc": {k: pct(v) for k, v in times.items() if v},
               "runtimes": {"detector": det_model.runtime}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ("seconds", "processed", "records", "records_per_min", "tracks_ended",
                                               "dropped_short", "resets_cut", "resets_gap", "motion_ok")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
