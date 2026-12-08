#!/bin/bash
cd /home/ad/potholes
.venv-rknn/bin/python device/export/to_rknn.py --onnx runs/device/models/detector_ms_budget_640x640.onnx --quant fp16 \
  --out runs/device/int8/detector_640x640_fp16.rknn --sim runs/device/calib/eval_640x640_100.txt \
  --sim-out runs/device/int8/detector_640x640_fp16.sim.npz > runs/device/int8/convert_640x640_fp16.log 2>&1 || exit 1
.venv/bin/python device/tools/check_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
  --sim runs/device/int8/detector_640x640_fp16.sim.npz --set runs/device/calib/eval_640x640_100.csv \
  --out runs/device/int8/check_640x640_fp16.json
