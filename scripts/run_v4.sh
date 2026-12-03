#!/usr/bin/env bash
# Fine-tune clean_v2 on datasets/clean_split_v4_1280 (scripts/ignore_small_boxes.py:
# potholes < 0.05% of the image ignored, Bharat phone recordings out of train/val,
# HRP4K/RDD pothole-free images in, test unchanged), then resume the comparison
# runs of scripts/run_finetune_neg.sh (ft_v3neg: same data without the two fixes;
# ft_v3: also without the added pothole-free images) and score everything.
# Same recipe as run_finetune_neg.sh. Undo: delete runs/ft_v4-yolo26m.
#
#   systemd-run --user --unit=streetsmart-v4 --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_v4.sh >>runs/run_v4.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
REPO="$PWD"
STREETSMART_MODEL="$REPO/runs/clean_v2-yolo26m/weights/best" \
STREETSMART_EPOCHS=30 STREETSMART_BATCH=8 STREETSMART_WORKERS=4 \
STREETSMART_HYP="optimizer=MuSGD lr0=0.005 momentum=0.9 warmup_epochs=1 cos_lr=true mixup=0.1 patience=10" \
STREETSMART_COMPARE="$REPO/runs/clean_v2-yolo26m/weights/best.pt" \
STREETSMART_SPLIT="$REPO/datasets/clean_split_v4_1280" STREETSMART_NAME=ft_v4-yolo26m \
  scripts/train_clean.sh
exec scripts/run_finetune_neg.sh
