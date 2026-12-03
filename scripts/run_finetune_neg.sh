#!/usr/bin/env bash
# Fine-tune the current model (runs/clean_v2-yolo26m, YOLO26m 640 px) on the
# v3 data with pothole-free images added, plus a control run without them, then
# score all three on the same pothole test images and pothole-free test frames.
#
#   ft_v3neg-yolo26m  datasets/clean_split_v3neg_1280 (scripts/add_negatives_to_split.py):
#                     v3 + 3,896 HRP4K and RDD pothole-free train images (30% of train has no pothole;
#                     Bharat empty frames left out: they hide unlabelled potholes)
#   ft_v3-yolo26m     datasets/clean_split_v3_1280 (10% pothole-free, South Africa only):
#                     same recipe, so the difference between the two is the negatives
#
# Recipe: start from clean_v2 best.pt (train_clean.sh prints "COCO weights",
# but the .pt given here is ours), 30 epochs, patience 10, MuSGD as the original
# run but lr0 0.005 instead of 0.01, 1 warm-up epoch, cosine LR, mixup 0.1.
# Each run ends with train_clean.sh's test score (runs/<name>/test_metrics.json);
# scripts/eval_false_alarms.py then writes runs/eval_false_alarms/finetune.json.
#
#   systemd-run --user --unit=streetsmart-finetune --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_finetune_neg.sh >>runs/finetune_neg.log 2>&1'

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
REPO="$PWD"
BASE="$REPO/runs/clean_v2-yolo26m/weights/best"

export STREETSMART_MODEL="$BASE"
export STREETSMART_EPOCHS=30
export STREETSMART_BATCH=8
export STREETSMART_WORKERS=4
export STREETSMART_HYP="optimizer=MuSGD lr0=0.005 momentum=0.9 warmup_epochs=1 cos_lr=true mixup=0.1 patience=10"
export STREETSMART_COMPARE="$BASE.pt"

STREETSMART_SPLIT="$REPO/datasets/clean_split_v3neg_1280" STREETSMART_NAME=ft_v3neg-yolo26m scripts/train_clean.sh
STREETSMART_SPLIT="$REPO/datasets/clean_split_v3_1280" STREETSMART_NAME=ft_v3-yolo26m scripts/train_clean.sh

models=(--model "clean_v2=$BASE.pt")
for n in ft_v4 ft_v3neg ft_v3; do
  w="$REPO/runs/$n-yolo26m/weights/best.pt"
  [[ -f "$REPO/runs/$n-yolo26m/.done" ]] && models+=(--model "$n=$w")
done
.venv/bin/python scripts/eval_false_alarms.py "${models[@]}" --out runs/eval_false_alarms/finetune.json
echo "FINETUNE DONE"
