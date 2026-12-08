#!/usr/bin/env python3
"""Convert a device ONNX model (+ its .json) to .rknn for the RK3588. Run with ``.venv-rknn``
(rknn-toolkit2 2.5.0; the board needs rknn-toolkit-lite2 / librknnrt of the SAME version).

    .venv-rknn/bin/python device/export/to_rknn.py \
        --onnx runs/device/models/detector_ms_budget_384x640.onnx \
        --calib runs/device/calib/detector_384x640.txt --quant i8

Writes ``<out>.rknn`` and ``<out>.json`` (the ONNX meta plus conversion settings). The
mean/std from the meta are baked in, so on the board the model takes raw uint8 NHWC pixels
in the model's colour order.

Calibration list: one image path per line, each image already at the model's input size and
preprocessed the way the board does it (letterboxed), see ``device/export/make_calib.py``.
The toolkit loads calibration images as RGB; for BGR models (YuNet) ``quant_img_RGB2BGR``
is set from the meta.

``--sim`` also runs Rockchip's x86 simulator on the listed images after the build and saves
the raw outputs, so ``device/tools/check_int8.py`` can compare them with ONNX Runtime.
(The simulator only runs a model built in the same session, not a loaded .rknn file.)
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--out", default=None, help="default: <onnx stem>_<quant>.rknn next to the ONNX file")
    ap.add_argument("--target", default="rk3588")
    ap.add_argument("--quant", choices=["i8", "fp16"], default="i8")
    ap.add_argument("--calib", default=None, help="calibration list (required for i8)")
    ap.add_argument("--algo", choices=["normal", "mmse", "kl_divergence"], default="normal")
    ap.add_argument("--method", choices=["channel", "layer"], default="channel")
    ap.add_argument("--auto-hybrid", type=float, default=None, metavar="COS",
                    help="keep layers whose INT8 output falls below this cosine similarity in FP16 "
                         "(rknn build(auto_hybrid=True), auto_hybrid_cos_thresh=COS)")
    ap.add_argument("--sim", default=None, help="list of model-input-size images to run in the simulator")
    ap.add_argument("--sim-out", default=None, help="npz for simulator outputs (default <out>.sim.npz)")
    a = ap.parse_args()

    from rknn.api import RKNN

    onnx_path = (ROOT / a.onnx) if not Path(a.onnx).is_absolute() else Path(a.onnx)
    meta = json.loads(onnx_path.with_suffix(".json").read_text())
    inp = meta["input"]
    _, c, h, w = inp["shape"]
    out = Path(a.out) if a.out else onnx_path.with_name(f"{onnx_path.stem}_{a.quant}.rknn")
    out = (ROOT / out) if not out.is_absolute() else out
    if a.quant == "i8" and not a.calib:
        raise SystemExit("--calib is required for i8")

    rknn = RKNN(verbose=False)
    rknn.config(mean_values=[list(map(float, inp.get("mean", [0, 0, 0])))],
                std_values=[list(map(float, inp.get("std", [255, 255, 255])))],
                quant_img_RGB2BGR=inp.get("color", "RGB") == "BGR",
                target_platform=a.target,
                quantized_dtype="w8a8",
                quantized_algorithm=a.algo,
                quantized_method=a.method,
                optimization_level=3,
                **({"auto_hybrid_cos_thresh": a.auto_hybrid} if a.auto_hybrid else {}))
    if rknn.load_onnx(model=str(onnx_path)) != 0:
        raise SystemExit("load_onnx failed")
    calib = str((ROOT / a.calib) if a.calib and not Path(a.calib).is_absolute() else a.calib) if a.calib else None
    if rknn.build(do_quantization=a.quant == "i8", dataset=calib, auto_hybrid=bool(a.auto_hybrid)) != 0:
        raise SystemExit("build failed")
    out.parent.mkdir(parents=True, exist_ok=True)
    if rknn.export_rknn(str(out)) != 0:
        raise SystemExit("export_rknn failed")

    calib_sha = hashlib.sha256(Path(calib).read_bytes()).hexdigest()[:16] if calib else None
    meta_out = dict(meta)
    meta_out["rknn"] = {"source_onnx": onnx_path.name, "target": a.target, "quant": a.quant, "algo": a.algo,
                        "method": a.method, "auto_hybrid_cos": a.auto_hybrid,
                        "calib_list": a.calib, "calib_list_sha256_16": calib_sha,
                        "toolkit": "rknn-toolkit2 2.5.0",
                        "runtime_note": "board needs rknn-toolkit-lite2 + librknnrt 2.5.0"}
    out.with_suffix(".json").write_text(json.dumps(meta_out, indent=2))
    print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB) and {out.with_suffix('.json').name}")

    if a.sim:
        if rknn.init_runtime() != 0:  # no target = x86 simulator
            raise SystemExit("simulator init failed")
        sim_list = (ROOT / a.sim) if not Path(a.sim).is_absolute() else Path(a.sim)
        paths = [l.strip() for l in sim_list.read_text().splitlines() if l.strip()]
        res = {}
        for i, p in enumerate(paths):
            img = cv2.imread(p, cv2.IMREAD_COLOR)
            if img.shape[:2] != (h, w):
                raise SystemExit(f"{p}: {img.shape[:2]} != model input {(h, w)}")
            if inp.get("color", "RGB") == "RGB":
                img = img[:, :, ::-1]
            outs = rknn.inference(inputs=[np.ascontiguousarray(img[None])], data_format=["nhwc"])
            for k, o in enumerate(outs):
                res[f"{i}_{k}"] = np.asarray(o, np.float32)
            if i % 25 == 0:
                print(f"  sim {i + 1}/{len(paths)}", flush=True)
        sim_out = Path(a.sim_out) if a.sim_out else out.with_suffix(".sim.npz")
        sim_out = (ROOT / sim_out) if not sim_out.is_absolute() else sim_out
        np.savez_compressed(sim_out, paths=np.array(paths), **res)
        print(f"wrote {sim_out}")
    rknn.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
