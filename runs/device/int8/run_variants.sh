#!/bin/bash
# INT8 variants of the 640x640 detector, simulator on the first 100 eval images
cd /home/ad/potholes
O=runs/device/models/detector_ms_budget_640x640.onnx
C=runs/device/calib/calib_640x640.txt
S=runs/device/calib/eval_640x640_100.txt
.venv-rknn/bin/python device/export/to_rknn.py --onnx $O --calib $C --quant i8 --auto-hybrid 0.98 \
  --out runs/device/int8/detector_640x640_i8_hybrid98.rknn --sim $S --sim-out runs/device/int8/detector_640x640_i8_hybrid98.sim.npz \
  > runs/device/int8/convert_640x640_i8_hybrid98.log 2>&1
.venv-rknn/bin/python device/export/to_rknn.py --onnx $O --calib $C --quant i8 --algo mmse \
  --out runs/device/int8/detector_640x640_i8_mmse.rknn --sim $S --sim-out runs/device/int8/detector_640x640_i8_mmse.sim.npz \
  > runs/device/int8/convert_640x640_i8_mmse.log 2>&1
.venv-rknn/bin/python device/export/to_rknn.py --onnx $O --quant fp16 \
  --out runs/device/int8/detector_640x640_fp16.rknn --sim $S --sim-out runs/device/int8/detector_640x640_fp16.sim.npz \
  > runs/device/int8/convert_640x640_fp16.log 2>&1
echo done
