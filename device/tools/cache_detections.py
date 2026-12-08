#!/usr/bin/env python3
"""Run the pothole detector on every Nth frame of a video and cache the boxes (PC only).

Used by tools/eval_tracking.py and run_video.py --det-cache, so tracker settings can be
swept without re-running the network. ``--torch`` runs the same weights and the same raw
head as the ONNX export on the GPU (fp32), then the same numpy decode; checked against
the ONNX model on the first frames (max box/score difference printed).

    .venv/bin/python device/tools/cache_detections.py --video ".../Take a pothole tour of Greater Sudbury.mp4" \
        --onnx runs/device/models/detector_ms_budget_384x640.onnx --torch --every 1 \
        --out runs/device/cache/sudbury_ms_budget_384x640.npz
"""

from __future__ import annotations

import argparse
import sys
import time
import types
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "export"))
from pipeline.backends import Model  # noqa: E402
from pipeline.detector import Detector  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


class TorchModel:
    """Same interface as backends.Model, running the Ultralytics weights with the raw head on CUDA."""

    def __init__(self, onnx_model: Model):
        import torch
        from export_detector import raw_head_forward
        from ultralytics import YOLO

        self.torch = torch
        self.meta, self.h, self.w = onnx_model.meta, onnx_model.h, onnx_model.w
        self.color, self.runtime, self.last_ms = onnx_model.color, "torch", 0.0
        net = YOLO(str(ROOT / self.meta["weights"])).model.float().eval()
        net.fuse()
        head = net.model[-1]
        head._export_head = self.meta.get("head", "o2o")
        head.forward = types.MethodType(raw_head_forward, head)
        self.net = net.cuda()

    def run(self, img: np.ndarray) -> list[np.ndarray]:
        t0 = time.perf_counter()
        x = self.torch.from_numpy(np.ascontiguousarray(img)).cuda().permute(2, 0, 1)[None].float() / 255.0
        with self.torch.no_grad():
            outs = [o.float().cpu().numpy() for o in self.net(x)]
        self.last_ms = (time.perf_counter() - t0) * 1e3
        return outs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--onnx", default="runs/device/models/detector_ms_budget_384x640.onnx")
    ap.add_argument("--torch", action="store_true")
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--floor", type=float, default=0.005)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    om = Model(ROOT / a.onnx)
    ref = Detector(om, floor=a.floor)
    det = Detector(TorchModel(om), floor=a.floor) if a.torch else ref
    cap = cv2.VideoCapture(a.video)
    res, fi, maxdiff = {}, 0, 0.0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if fi % a.every == 0:
            d = det(f)
            res[f"f{fi}"] = d.astype(np.float32)
            if a.torch and fi < 30 * a.every:  # parity check against ONNX on the first frames
                r = ref(f)
                if len(r) == len(d) and len(d):
                    maxdiff = max(maxdiff, float(np.abs(r[:, :5] - d[:, :5]).max()))
                elif len(r) != len(d):
                    print(f"frame {fi}: torch {len(d)} boxes vs onnx {len(r)}")
        fi += 1
        if fi % 1000 == 0:
            print(fi, flush=True)
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, **res)
    print(f"{len(res)} frames -> {out}; torch vs onnx max abs diff on first frames: {maxdiff:.5f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
