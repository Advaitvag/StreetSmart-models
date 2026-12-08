#!/usr/bin/env python3
"""Exact model inputs for the RKNN simulator, and its outputs replayed through the board decode.

Each pipeline wrapper (Detector letterbox, YuNet bottom/right padding, RoadSeg stretch) builds
its own model input. Rather than re-implement that, ``dump`` runs the wrapper on frames with a
recording backend and saves the exact tensors it passed to the model (as BGR PNG, the form
``to_rknn.py --calib/--sim`` reads). ``compare`` replays the simulator's outputs through the
same wrapper and compares the decoded boxes with the ONNX model's on the same frames.

    # 1) calibration inputs from train images, eval inputs from Sudbury frames
    .venv/bin/python device/tools/sim_io.py dump --model runs/device/models/face_yunet_1088x1920.onnx --kind face \
        --images runs/device/calib/calib_384x640.csv --n 100 --out runs/device/calib/face_yunet_calib
    .venv/bin/python device/tools/sim_io.py dump --model ... --kind face --video ".../Sudbury.mp4" --out runs/device/calib/face_yunet_sudbury
    # 2) .venv-rknn: to_rknn.py --calib <calib>.txt --sim <sudbury>.txt
    # 3) compare
    .venv/bin/python device/tools/sim_io.py compare --model ... --kind face --video ".../Sudbury.mp4" --sim <npz>
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import Detector  # noqa: E402
from pipeline.privacy import YuNet  # noqa: E402
from tools_common import iou  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class Recorder:
    """Model stand-in: keeps every input it is given, returns the real model's outputs."""

    def __init__(self, model: Model):
        self.m = model
        self.__dict__.update({k: getattr(model, k) for k in ("meta", "h", "w", "color")})
        self.inputs: list[np.ndarray] = []
        self.last_ms = 0.0

    def run(self, img):
        self.inputs.append(img.copy())
        return self.m.run(img)


class Replay:
    """Model stand-in: returns the saved simulator outputs, one input after another."""

    def __init__(self, model: Model, npz: Path):
        self.__dict__.update({k: getattr(model, k) for k in ("meta", "h", "w", "color")})
        self.z = np.load(npz, allow_pickle=True)
        self.n = sum(1 for k in self.z.files if k.endswith("_0") and k != "paths")
        self.k = sum(1 for k in self.z.files if k.startswith("0_"))
        self.i, self.last_ms = 0, 0.0

    def run(self, img):
        out = [self.z[f"{self.i}_{k}"] for k in range(self.k)]
        self.i += 1
        return out


def wrap(kind: str, model, floor: float):
    return YuNet(model, floor=floor) if kind == "face" else Detector(model, floor=floor)


def frames_from(a) -> list[tuple[str, np.ndarray]]:
    out = []
    if a.video:
        cap = cv2.VideoCapture(a.video)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        t = a.start_s
        while t <= a.end_s and len(out) < a.n:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
            ok, f = cap.read()
            if ok:
                out.append((f"f{int(round(t * fps))}", f))
            t += a.every_s
    else:
        rows = list(csv.DictReader(open(ROOT / a.images)))
        for r in rows[: a.n]:
            f = cv2.imread(r["original"], cv2.IMREAD_COLOR)
            if f is not None:
                out.append((Path(r["original"]).stem, f))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["dump", "compare"])
    ap.add_argument("--model", required=True)
    ap.add_argument("--kind", choices=["face", "vehicle", "plate", "detector"], required=True)
    ap.add_argument("--video", default=None)
    ap.add_argument("--images", default=None, help="CSV with an 'original' column (make_calib.py output)")
    ap.add_argument("--start-s", type=float, default=30.0)
    ap.add_argument("--end-s", type=float, default=418.0)
    ap.add_argument("--every-s", type=float, default=4.0)
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--out", default=None, help="dump: folder for the input PNGs (+ <folder>.txt list)")
    ap.add_argument("--sim", default=None, help="compare: simulator npz from to_rknn.py --sim on the dumped list")
    ap.add_argument("--floor", type=float, default=0.1)
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.3, 0.5, 0.7],
                    help="compare: score thresholds to count boxes at (vehicles blur from 0.1)")
    ap.add_argument("--report", default=None)
    ap.add_argument("--sim-margin", type=float, default=0.0,
                    help="compare: count an ONNX box >= t as kept if a simulator box >= t - margin matches it")
    a = ap.parse_args()

    model = Model(ROOT / a.model)
    frames = frames_from(a)
    if a.mode == "dump":
        rec = Recorder(model)
        det = wrap(a.kind, rec, a.floor)
        out = ROOT / a.out
        out.mkdir(parents=True, exist_ok=True)
        lst = []
        for name, f in frames:
            det(f)
            img = rec.inputs[-1]
            bgr = img[:, :, ::-1] if model.color == "RGB" else img
            p = out / f"{name}.png"
            cv2.imwrite(str(p), np.ascontiguousarray(bgr))
            lst.append(str(p))
        out.with_suffix(".txt").write_text("\n".join(lst) + "\n")
        print(f"{len(lst)} inputs -> {out.with_suffix('.txt')}")
        return 0

    onnx_det = wrap(a.kind, model, a.floor)
    rep = Replay(model, ROOT / a.sim)
    sim_det = wrap(a.kind, rep, a.floor)
    assert rep.n == len(frames), f"simulator has {rep.n} inputs, {len(frames)} frames selected"
    rows = {t: [0, 0, 0] for t in a.thresholds}  # onnx boxes, sim boxes, matched (IoU >= 0.5)
    diffs = []
    for _, f in frames:
        x, y = onnx_det(f), sim_det(f)
        for t in rows:
            xa, ya = x[x[:, 4] >= t], y[y[:, 4] >= t - a.sim_margin]
            rows[t][0] += len(xa); rows[t][1] += len(ya)
            if len(xa) and len(ya):
                rows[t][2] += int((iou(xa[:, :4], ya[:, :4]).max(1) >= 0.5).sum())
        xa = x[x[:, 4] >= 0.3]
        if len(xa) and len(y):
            m = iou(xa[:, :4], y[:, :4])
            j = m.argmax(1)
            ok = m.max(1) >= 0.5
            diffs += list(y[j[ok], 4] - xa[ok, 4])
            diffs += [-xa[i, 4] for i in np.nonzero(~ok)[0]]  # lost boxes count as dropping to 0
        elif len(xa):
            diffs += list(-xa[:, 4])
    d = np.array(diffs) if diffs else np.zeros(1)
    rep_out = {"model": a.model, "kind": a.kind, "frames": len(frames), "sim": a.sim, "sim_margin": a.sim_margin,
               "by_threshold": {str(t): {"onnx_boxes": v[0], "sim_boxes": v[1], "onnx_boxes_matched": v[2]}
                                for t, v in rows.items()},
               "score_change_sim_minus_onnx_for_onnx_boxes_ge_0.3": {
                   "mean": round(float(d.mean()), 4), "p5": round(float(np.percentile(d, 5)), 4),
                   "p95": round(float(np.percentile(d, 95)), 4)}}
    print(json.dumps(rep_out, indent=1))
    if a.report:
        (ROOT / a.report).write_text(json.dumps(rep_out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
