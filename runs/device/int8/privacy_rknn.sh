#!/bin/bash
# Face (YuNet) and plate (YOLO11s) at 1088x1920 -> INT8 RKNN; calibrated on exact wrapper inputs from
# 100 train images, simulated on 98 Sudbury frames (30-418 s, every 4 s), compared with ONNX.
cd /home/ad/potholes
V="/run/media/ad/smallSSD/pothole_data/datasets/test_videos/Take a pothole tour of Greater Sudbury.mp4"
for spec in "face face_yunet_1088x1920" "plate plate_yolo11s_1088x1920"; do
  set -- $spec; kind=$1; name=$2; M=runs/device/models/$name.onnx
  .venv/bin/python device/tools/sim_io.py dump --model $M --kind $kind --images runs/device/calib/calib_384x640.csv \
    --n 100 --out runs/device/calib/${name}_calib || exit 1
  .venv/bin/python device/tools/sim_io.py dump --model $M --kind $kind --video "$V" --out runs/device/calib/${name}_sudbury || exit 1
  .venv-rknn/bin/python device/export/to_rknn.py --onnx $M --calib runs/device/calib/${name}_calib.txt --quant i8 \
    --out runs/device/int8/${name}_i8.rknn --sim runs/device/calib/${name}_sudbury.txt \
    --sim-out runs/device/int8/${name}_i8.sim.npz > runs/device/int8/convert_${name}.log 2>&1 || { echo "$name convert failed"; continue; }
  .venv/bin/python device/tools/sim_io.py compare --model $M --kind $kind --video "$V" \
    --sim runs/device/int8/${name}_i8.sim.npz --report runs/device/int8/check_${name}_i8.json
done
