#!/bin/bash
cd /home/ad/potholes
.venv-rknn/bin/python device/export/analyze_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
  --calib runs/device/calib/calib_640x640.txt --hybrid --keep score \
  --sim runs/device/calib/eval_640x640_100.txt > runs/device/int8/analyze_hybrid_score.log 2>&1 || exit 1
.venv/bin/python device/tools/check_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
  --sim runs/device/int8/detector_ms_budget_640x640_i8_hybrid_score.sim.npz --set runs/device/calib/eval_640x640_100.csv \
  --out runs/device/int8/check_640x640_i8_hybrid_score.json
