#!/bin/bash
# normal INT8 rescored on the same 100 images as the hybrid, for a like-for-like comparison
cd /home/ad/potholes
.venv/bin/python - <<'PY'
import numpy as np
z = np.load("runs/device/int8/detector_640x640_i8_normal.sim.npz", allow_pickle=True)
keep = {k: z[k] for k in z.files if k == "paths" or int(k.split("_")[0]) < 100}
if "paths" in keep:
    keep["paths"] = keep["paths"][:100]
np.savez("runs/device/int8/detector_640x640_i8_normal_100.sim.npz", **keep)
PY
.venv/bin/python device/tools/check_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
  --sim runs/device/int8/detector_640x640_i8_normal_100.sim.npz --set runs/device/calib/eval_640x640_100.csv \
  --out runs/device/int8/check_640x640_i8_normal_100.json
.venv/bin/python device/tools/check_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
  --sim runs/device/int8/detector_640x640_i8_hybrid98.sim.npz --set runs/device/calib/eval_640x640_100.csv \
  --out runs/device/int8/check_640x640_i8_hybrid98.json
