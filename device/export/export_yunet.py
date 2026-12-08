#!/usr/bin/env python3
"""Fix OpenCV Zoo's YuNet face detector (MIT) to a given input size and write its .json meta.

    .venv/bin/python device/export/export_yunet.py --size 1088 1920

YuNet's graph reshapes with -1, so it runs at any multiple of 32. Faces in a 110-degree
dashcam frame are small, so the board runs it on the whole 1080p frame (padded to 1088)
rather than a 640 letterbox. Input: BGR, 0..255, no normalisation.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "runs/device/third_party/opencv_yunet/face_detection_yunet_2023mar.onnx"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, nargs=2, default=[1088, 1920], metavar=("H", "W"))
    ap.add_argument("--floor", type=float, default=0.5)
    a = ap.parse_args()
    import onnx

    h, w = a.size
    m = onnx.load(str(SRC))
    for d, v in zip(m.graph.input[0].type.tensor_type.shape.dim, [1, 3, h, w]):
        d.ClearField("dim_param")
        d.dim_value = v
    del m.graph.value_info[:]  # drop the 640x640 intermediate shapes
    for o in m.graph.output:  # and the 640x640 output shapes
        for d in o.type.tensor_type.shape.dim:
            d.ClearField("dim_value")
            d.dim_param = "n"
    out = ROOT / f"runs/device/models/face_yunet_{h}x{w}.onnx"
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(out))
    meta = {"kind": "face_detector", "source": str(SRC.relative_to(ROOT)), "licence": "MIT (OpenCV Zoo YuNet)",
            "input": {"name": m.graph.input[0].name, "shape": [1, 3, h, w], "color": "BGR",
                      "mean": [0, 0, 0], "std": [1, 1, 1]},
            "outputs": [o.name for o in m.graph.output], "strides": [8, 16, 32],
            "floor": a.floor, "nms_iou": 0.3,
            "decode": "score = sqrt(cls * obj); cx = (col + b0) * s; cy = (row + b1) * s; w = exp(b2) * s; h = exp(b3) * s"}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
