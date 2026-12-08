#!/usr/bin/env python3
"""T10 on the Orange Pi 5 Max: time every model on its NPU core, alone and all together.

Run ON THE BOARD (python3 with rknn-toolkit-lite2 2.5.0, numpy, opencv-python-headless):

    python3 device/tools/bench_board.py --frames test_frames/ \
        --detector board_bundle/detector_ms_budget_384x640_i8_hybrid_score.rknn \
        --roadseg board_bundle/roadseg_segformer_b0_288x512_i8_normal.rknn \
        --face board_bundle/face_yunet_1088x1920_i8.rknn \
        --vehicle board_bundle/vehicle_yolo26s_coco_384x640_i8_hybrid_score.rknn

``--frames``: a folder of 1920x1080 JPEGs (e.g. frames grabbed from the Arducam, or from the
Sudbury video with ffmpeg). Reports per model: NPU call time and full call time (resize,
NPU, decode) as median / p95 over ``--n`` runs, first alone on its core, then all at once in
the pipeline's layout: the detector on every frame (core 0) while the per-record models (road
mask, core 1; faces and vehicles, core 2) loop non-stop beside it as a worst case. Also
records the NPU/CPU temperatures before and after. ``--dump DIR`` saves the raw detector
outputs for the frames so they can be compared with ONNX on the PC (tools/check_int8.py
style). Writes bench_board.json next to --out.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import Detector  # noqa: E402
from pipeline.privacy import YuNet  # noqa: E402
from pipeline.roadseg import RoadSeg  # noqa: E402


def temps() -> dict:
    out = {}
    for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        try:
            out[Path(z, "type").read_text().strip()] = int(Path(z, "temp").read_text()) / 1000
        except OSError:
            pass
    return out


def stats(v: list[float]) -> dict:
    return {"median": round(float(np.median(v)), 1), "p95": round(float(np.percentile(v, 95)), 1), "n": len(v)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--detector", required=True)
    ap.add_argument("--roadseg", default=None)
    ap.add_argument("--face", default=None)
    ap.add_argument("--vehicle", default=None)
    ap.add_argument("--plate", default=None, help="optional, not in the default pipeline")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--dump", default=None)
    ap.add_argument("--out", default="bench_board.json")
    a = ap.parse_args()

    frames = [cv2.imread(p) for p in sorted(glob.glob(str(Path(a.frames) / "*.jpg")))[:50]]
    if not frames:
        raise SystemExit("no frames")
    t_before = temps()
    jobs = {"detector": (Detector(Model(a.detector, core=0)), 0)}
    if a.roadseg:
        jobs["roadseg"] = (RoadSeg(Model(a.roadseg, core=1)), 1)
    if a.face:
        jobs["face"] = (YuNet(Model(a.face, core=2)), 2)
    if a.vehicle:
        jobs["vehicle"] = (Detector(Model(a.vehicle, core=2)), 2)
    if a.plate:
        jobs["plate"] = (Detector(Model(a.plate, core=2)), 2)

    def call(fn, i):
        t0 = time.perf_counter()
        fn(frames[i % len(frames)])
        return (time.perf_counter() - t0) * 1e3, fn.model.last_ms

    res = {"alone": {}, "parallel": {}}
    for name, (fn, core) in jobs.items():
        for i in range(5):  # warm-up
            call(fn, i)
        full, npu = zip(*[call(fn, i) for i in range(a.n)])
        res["alone"][name] = {"core": core, "full_ms": stats(full), "npu_ms": stats(npu)}
        print(name, res["alone"][name], flush=True)

    # pipeline layout: the detector runs on every processed frame (core 0); the road model
    # (core 1) and the privacy models (core 2) run once per record. Worst case here: the per-record
    # models loop non-stop in their own threads while the detector runs.
    par: dict[str, list[float]] = {k: [] for k in jobs}
    stop = threading.Event()

    def loop(keys):
        i = 0
        while not stop.is_set():
            for k in keys:
                if k in jobs:
                    par[k].append(call(jobs[k][0], i)[0])
            i += 1

    bg = [threading.Thread(target=loop, args=(ks,), daemon=True) for ks in (("roadseg",), ("face", "vehicle", "plate"))]
    for t in bg:
        t.start()
    for i in range(a.n):
        par["detector"].append(call(jobs["detector"][0], i)[0])
    stop.set()
    for t in bg:
        t.join(timeout=5)
    res["parallel"] = {k: stats(v) for k, v in par.items() if v}
    # ~1.0: the three cores really ran at once. Much more than 1 (towards the sum of all models'
    # times): calls were serialized (e.g. the runtime holds Python's GIL), so the per-record models
    # must run in a separate process from the detector.
    res["parallel"]["detector_slowdown_under_load"] = round(
        res["parallel"]["detector"]["median"] / max(res["alone"]["detector"]["full_ms"]["median"], 1e-6), 2)
    res["temps_before"], res["temps_after"] = t_before, temps()
    if a.dump:
        Path(a.dump).mkdir(parents=True, exist_ok=True)
        det = jobs["detector"][0]
        from pipeline.detector import letterbox

        for i, f in enumerate(frames):
            img, _, _ = letterbox(f, (det.model.h, det.model.w))
            outs = det.model.run(np.ascontiguousarray(img[:, :, ::-1]))
            np.savez_compressed(Path(a.dump) / f"{i:04d}.npz", *outs)
    Path(a.out).write_text(json.dumps(res, indent=2))
    print(json.dumps(res["parallel"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
