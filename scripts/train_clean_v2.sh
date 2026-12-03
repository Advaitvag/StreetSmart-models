#!/usr/bin/env bash
# YOLO26m on the v2 data (RDD labels fixed, embedding-deduplicated split) with
# a recipe against the overfitting seen in clean200-yolo26m.
#
# What clean200 showed (runs/clean200-yolo26m/results.csv): val mAP stopped
# improving near epoch 40 (0.62 / 0.32) and stayed flat to epoch 116, while
# val cls loss rose from 1.40 to 1.59 and train cls loss kept falling (0.77).
# The model was memorising the training set. Its data also held ~9,100 RDD
# "pothole" boxes that were really lane markings and manholes (removed in v2).
# This recipe stops training soon after the best val epoch; on clean_v2 it did
# NOT stop memorisation, which still starts around epoch 30-40:
#
#   * 60 epochs with a cosine LR instead of 200 with a linear one: the LR is
#     low by the time memorisation started in clean200;
#   * patience 15: stop once val fitness has not improved for 15 epochs;
#   * mixup 0.1 on top of mosaic: blended images are harder to memorise;
#   * scale stays 0.5: zooming out further shrinks the small potholes that
#     are already the weak point.
#
# Data: datasets/clean_split_v2_1280 (scripts/materialize_split.py), or the
# split named in STREETSMART_SPLIT. Everything else is train_clean.sh: COCO
# start, resume on re-run, Ctrl-C checkpoints, final test score with
# per-source numbers -> runs/<name>/test_metrics.json.
#
# Run it in its own memory-capped unit so an out-of-memory kill cannot take
# the terminal session with it (see StreetSmart_docs/Code/Training.md):
#
#   systemd-run --user --unit=streetsmart-v2 --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/train_clean_v2.sh >>runs/streetsmart_clean_v2.out 2>&1'
#   systemctl --user stop streetsmart-v2     # SIGTERM -> checkpoint; run again to resume

REPO="${STREETSMART_REPO:-/home/ad/potholes}"
export STREETSMART_SPLIT="${STREETSMART_SPLIT:-$REPO/datasets/clean_split_v2_1280}"
export STREETSMART_MODEL="${STREETSMART_MODEL:-yolo26m}"
export STREETSMART_NAME="${STREETSMART_NAME:-clean_v2-$STREETSMART_MODEL}"
export STREETSMART_EPOCHS="${STREETSMART_EPOCHS:-60}"
export STREETSMART_BATCH="${STREETSMART_BATCH:-8}"
export STREETSMART_WORKERS="${STREETSMART_WORKERS:-4}"
export STREETSMART_HYP="${STREETSMART_HYP:-cos_lr=true mixup=0.1 patience=15}"

exec "$(dirname "$0")/train_clean.sh"
