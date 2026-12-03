#!/usr/bin/env bash
# YOLO26s at 1280 px on the v2 data: the clean_v2 recipe (60 epochs, cosine
# LR, mixup 0.1, patience 15) at twice the input size.
#
# Why: in a 25-epoch YOLO26s comparison on the same split (val mAP50,
# runs/ablate_sources_v2/all at 640 vs runs/exp_res1280/all at 1280) the
# pooled score went 0.443 -> 0.494; HRP4K 0.411 -> 0.521, dataset-generic
# 0.622 -> 0.738, RDD 0.558 -> 0.617, Bharat 0.187 -> 0.201, PData
# 0.887 -> 0.782. YOLO26s, not m: it is what was tested, 60 epochs fit in one
# night (~10.5 min/epoch here), and m at 1280 is ~4x m at 640 on the NPU.
#
# Batch 4 fits 1280 px in 8 GB (5.3 GB measured); Ultralytics accumulates to
# nbs 64. Everything else is train_clean_v2.sh / train_clean.sh: COCO start,
# resume on re-run, stop -> checkpoint, final test score with per-source
# numbers -> runs/<name>/test_metrics.json.
#
#   systemd-run --user --unit=streetsmart-v2-1280 --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/train_clean_v2_1280.sh >>runs/streetsmart_clean_v2_1280.out 2>&1'

export STREETSMART_MODEL="${STREETSMART_MODEL:-yolo26s}"
export STREETSMART_NAME="${STREETSMART_NAME:-clean_v2_1280-$STREETSMART_MODEL}"
export STREETSMART_IMGSZ="${STREETSMART_IMGSZ:-1280}"
export STREETSMART_BATCH="${STREETSMART_BATCH:-4}"

exec "$(dirname "$0")/train_clean_v2.sh"
