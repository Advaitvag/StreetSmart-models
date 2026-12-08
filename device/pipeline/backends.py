"""Run one network on ONNX Runtime (PC) or RKNN Lite (board).

Every model file has a ``<name>.json`` next to it (written by the export
scripts) that says how its input is built:

    {"input": {"shape": [1, 3, H, W], "color": "RGB" | "BGR",
               "mean": [m, m, m], "std": [s, s, s]}, ...}

``mean``/``std`` are in 0..255 pixel units, so the network sees
``(pixel - mean) / std``. ONNX Runtime applies them here; for ``.rknn`` files
they are baked into the model at conversion (``rknn.config(mean_values=...)``),
so the board feeds raw uint8 NHWC pixels and the NPU does the normalisation.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

# RKNN Lite core masks (rknnlite.api.RKNNLite.NPU_CORE_*)
CORE_MASKS = {"auto": 0, 0: 1, 1: 2, 2: 4, "0_1": 3, "0_1_2": 7}


class Model:
    """A network on one runtime. ``run(img)`` takes a uint8 HxWx3 image that already has the
    model's input size and colour order and returns the outputs as float32 arrays."""

    def __init__(self, path: str | Path, core: int | str = "auto", threads: int = 0):
        self.path = Path(path)
        self.meta = json.loads(self.path.with_suffix(".json").read_text())
        inp = self.meta["input"]
        _, _, self.h, self.w = inp["shape"]
        self.color = inp.get("color", "RGB")
        self.mean = np.asarray(inp.get("mean", [0.0, 0.0, 0.0]), np.float32)
        self.std = np.asarray(inp.get("std", [255.0, 255.0, 255.0]), np.float32)
        self.last_ms = 0.0
        if self.path.suffix == ".rknn":
            from rknnlite.api import RKNNLite  # only on the board

            self.runtime = "rknn"
            self.rt = RKNNLite(verbose=False)
            if self.rt.load_rknn(str(self.path)) != 0:
                raise RuntimeError(f"load_rknn failed: {self.path}")
            if self.rt.init_runtime(core_mask=CORE_MASKS[core]) != 0:
                raise RuntimeError(f"init_runtime failed: {self.path} core {core}")
        elif self.path.suffix == ".onnx":
            import onnxruntime as ort

            self.runtime = "onnx"
            so = ort.SessionOptions()
            if threads:
                so.intra_op_num_threads = threads
            self.sess = ort.InferenceSession(str(self.path), so, providers=["CPUExecutionProvider"])
            self.in_name = self.sess.get_inputs()[0].name
            self.out_names = [o.name for o in self.sess.get_outputs()]
        else:
            raise ValueError(f"unknown model type: {self.path}")

    def run(self, img: np.ndarray) -> list[np.ndarray]:
        if img.shape[:2] != (self.h, self.w):
            raise ValueError(f"{self.path.name}: input {img.shape[:2]} != model {(self.h, self.w)}")
        t0 = time.perf_counter()
        if self.runtime == "rknn":
            outs = self.rt.inference(inputs=[np.ascontiguousarray(img[None])], data_format=["nhwc"])
            outs = [np.asarray(o, np.float32) for o in outs]
        else:
            x = (img.astype(np.float32) - self.mean) / self.std
            outs = self.sess.run(self.out_names, {self.in_name: x.transpose(2, 0, 1)[None]})
        self.last_ms = (time.perf_counter() - t0) * 1000
        return outs

    def close(self) -> None:
        if self.runtime == "rknn":
            self.rt.release()
