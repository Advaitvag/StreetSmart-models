#!/bin/bash
# SegFormer-B0 288x512 -> INT8 RKNN (normal, then auto-hybrid), simulator on 149 comma10k images, scored
cd /home/ad/potholes
O=runs/device/models/roadseg_segformer_b0_288x512.onnx
C=runs/device/calib/calib_288x512_stretch.txt
S=runs/device/calib/c10k_288x512_stretch.txt
for v in normal hybrid98; do
  extra=""; [ $v = hybrid98 ] && extra="--auto-hybrid 0.98"
  .venv-rknn/bin/python device/export/to_rknn.py --onnx $O --calib $C --quant i8 $extra \
    --out runs/device/int8/roadseg_segformer_b0_288x512_i8_$v.rknn --sim $S \
    --sim-out runs/device/int8/roadseg_segformer_b0_288x512_i8_$v.sim.npz \
    > runs/device/int8/convert_roadseg_$v.log 2>&1 || { echo "$v failed"; continue; }
done
.venv/bin/python device/tools/eval_roadseg.py --models $O $O \
  --sim runs/device/int8/roadseg_segformer_b0_288x512_i8_normal.sim.npz runs/device/int8/roadseg_segformer_b0_288x512_i8_hybrid98.sim.npz \
  --report-name comma10k_val150_rknn_sim.json
