#!/usr/bin/env python3
"""Does the INT8 vehicle model still cover the plates? (simulator outputs vs ONNX, Sudbury)

On the frames recorded by ``sim_io.py dump --kind vehicle`` (same --video/--start-s/--every-s),
finds plates with the full-resolution plate model (ONNX) and counts how many lie inside the
vehicle blur (box + 5% margin) of the ONNX vehicle model and of the INT8 simulator outputs,
at each vehicle threshold. Plate boxes scoring >= --plate-real are the ones that are nearly
all real plates by eye (Device_ML_Pipeline.md, Privacy blur).

    .venv/bin/python device/tools/check_vehicle_int8_plates.py --video ".../Sudbury.mp4" \
        --sim runs/device/int8/vehicle_yolo26s_coco_384x640_i8_hybrid_score.sim.npz
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import Detector  # noqa: E402
from sim_io import Replay, frames_from  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def inside(plate, boxes, margin=0.05) -> float:
    """Share of the plate box inside the union of the (grown) vehicle boxes."""
    x1, y1, x2, y2 = plate[:4]
    w, h = max(1, int(np.ceil(x2 - x1))), max(1, int(np.ceil(y2 - y1)))
    m = np.zeros((h, w), bool)
    for b in boxes:
        bw, bh = b[2] - b[0], b[3] - b[1]
        a, c = b[0] - margin * bw - x1, b[2] + margin * bw - x1
        d, e = b[1] - margin * bh - y1, b[3] + margin * bh - y1
        m[max(0, int(d)):max(0, int(np.ceil(e))), max(0, int(a)):max(0, int(np.ceil(c)))] = True
    return float(m.mean())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--sim", required=True)
    ap.add_argument("--vehicle", default="runs/device/models/vehicle_yolo26s_coco_384x640.onnx")
    ap.add_argument("--plate", default="runs/device/models/plate_yolo11s_1088x1920.onnx")
    ap.add_argument("--plate-floor", type=float, default=0.25)
    ap.add_argument("--plate-real", type=float, default=0.5)
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.05, 0.1, 0.25])
    ap.add_argument("--start-s", type=float, default=30.0)
    ap.add_argument("--end-s", type=float, default=418.0)
    ap.add_argument("--every-s", type=float, default=4.0)
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--images", default=None)
    ap.add_argument("--report", default="runs/device/int8/vehicle_int8_plates_sudbury.json")
    a = ap.parse_args()
    frames = frames_from(a)
    vm = Model(ROOT / a.vehicle)
    onnx_v = Detector(vm, floor=min(a.thresholds))
    sim_v = Detector(Replay(vm, ROOT / a.sim), floor=min(a.thresholds))
    plate = Detector(Model(ROOT / a.plate), floor=a.plate_floor)
    rows = []
    for name, f in frames:
        pv, sv, pl = onnx_v(f), sim_v(f), plate(f)
        for p in pl:
            r = {"frame": name, "score": round(float(p[4]), 3), "w": round(float(p[2] - p[0]), 1)}
            for t in a.thresholds:
                r[f"onnx_{t}"] = inside(p, pv[pv[:, 4] >= t]) >= 0.8
                r[f"int8_{t}"] = inside(p, sv[sv[:, 4] >= t]) >= 0.8
            rows.append(r)
    out = {"frames": len(frames), "plate_boxes": len(rows)}
    for lab, sel in (("all", rows), (f"score_ge_{a.plate_real}", [r for r in rows if r["score"] >= a.plate_real])):
        out[lab] = {"n": len(sel), **{f"{k}_{t}": sum(r[f"{k}_{t}"] for r in sel) for t in a.thresholds for k in ("onnx", "int8")}}
    out["real_plates_lost_by_int8"] = [r for r in rows if r["score"] >= a.plate_real
                                       and r[f"onnx_{a.thresholds[1]}"] and not r[f"int8_{a.thresholds[1]}"]]
    (ROOT / a.report).write_text(json.dumps({"summary": out, "settings": vars(a), "plates": rows}, indent=1))
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
