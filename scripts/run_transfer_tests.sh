#!/usr/bin/env bash
# Does augmentation or normalisation make the model work on a camera it never
# saw? Leave one source out of training (YOLO26s, 640 px, 25 epochs, the
# runs/ablate_sources_v2 recipe) and score it on that source's val images:
#
#   held out:      BharatPotHole (phone/dashcam)   dataset-generic (GoPro/dashcam)
#   default aug    runs/ablate_sources_v2 (0.053)  runs/transfer_base
#   default, seed1 runs/transfer_base_s1           -
#   + camera aug   runs/transfer_camaug            runs/transfer_camaug
#   + CLAHE input  runs/transfer_norm              runs/transfer_norm
#
# camera aug = scripts/camera_aug.py; CLAHE = scripts/normalize_split.py
# (train and val images both normalised). Each config ~40-60 min.
#
#   systemd-run --user --unit=streetsmart-transfer --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_transfer_tests.sh >>runs/transfer_tests.log 2>&1'

set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
BASE=datasets/clean_split_v2_1280
NORM=datasets/clean_split_v2_1280_norm
A=(--model yolo26s --epochs 25 --imgsz 640 --batch 16 --workers 4)

[ -f "$NORM/data.yaml" ] || $PY scripts/normalize_split.py --src "$BASE" --dst "$NORM" --workers 4

$PY scripts/ablate_sources.py --split "$BASE" --name transfer_camaug --aug camera --configs=-BharatPotHole "${A[@]}"
$PY scripts/ablate_sources.py --split "$NORM" --name transfer_norm --configs=-BharatPotHole "${A[@]}"
$PY scripts/ablate_sources.py --split "$BASE" --name transfer_base_s1 --seed 1 --configs=-BharatPotHole "${A[@]}"
$PY scripts/ablate_sources.py --split "$BASE" --name transfer_base --configs=-dataset-generic "${A[@]}"
$PY scripts/ablate_sources.py --split "$BASE" --name transfer_camaug --aug camera --configs=-dataset-generic "${A[@]}"
$PY scripts/ablate_sources.py --split "$NORM" --name transfer_norm --configs=-dataset-generic "${A[@]}"
echo "TRANSFER TESTS DONE"
