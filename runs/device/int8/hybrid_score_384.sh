#!/bin/bash
# the deployed detector: 384x640, score branches in FP16, simulator on 100 val images, then the plain INT8 for comparison
cd /home/ad/potholes
O=runs/device/models/detector_ms_budget_384x640.onnx
.venv-rknn/bin/python device/export/analyze_int8.py --onnx $O --calib runs/device/calib/calib_384x640.txt \
  --hybrid --keep score --sim runs/device/calib/eval_384x640.txt --work runs/device/int8/analysis_384 \
  > runs/device/int8/analyze_hybrid_score_384.log 2>&1 || exit 1
.venv/bin/python device/tools/check_int8.py --onnx $O \
  --sim runs/device/int8/detector_ms_budget_384x640_i8_hybrid_score.sim.npz --set runs/device/calib/eval_384x640.csv \
  --out runs/device/int8/check_384x640_i8_hybrid_score.json
