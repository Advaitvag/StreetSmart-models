#!/usr/bin/env bash
set -euo pipefail

cd /home/ad/potholes
PY=/home/ad/miniconda3/envs/comfy/bin/python
OUT=runs/stage2_dinov3_l_v2

echo "=== Training DINOv3-L (303M) Stage-2 Verifier -> $OUT ==="
"$PY" -u scripts/train_stage2_verifier.py \
  --proposals-dir runs/stage1_proposals_clean_v2_p02 \
  --v5-split datasets/clean_split_v5_mc_1280 \
  --out "$OUT" \
  --backbone vit_large_patch16_dinov3 \
  --crop-size 256 \
  --pool-patches \
  --head-dim 512 \
  --freeze-below 18 \
  --lora-rank 16 \
  --lora-alpha 32 \
  --lora-dropout 0.05 \
  --draw-zoom-box \
  --batch 16 \
  --grad-accum 2 \
  --workers 4 \
  --epochs 4 \
  --lr 2e-4 \
  --backbone-lr-mult 0.5 \
  --weight-decay 2e-2 \
  --pos-weight 1.2 \
  --eval-mid-epoch

echo "=== Evaluating end-to-end clean_v2 + DINOv3-L ==="
"$PY" -u scripts/eval_stage2_pipeline.py \
  --stage1-val-preds runs/eval_false_alarms/val_preds_clean_v2.json \
  --stage1-preds runs/eval_false_alarms/preds_clean_v2.json \
  --stage2-ckpt "$OUT/weights/best.pt" \
  --min-s1-conf 0.01 \
  --out "$OUT/end_to_end_clean_v2_s1_001.json"
