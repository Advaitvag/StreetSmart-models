#!/usr/bin/env bash
# Train a 1280px Road-Band ROI YOLO26 detector on clean_split_v2_road1280,
# then evaluate both full_1280 and road_roi_tiles (+ Stage-2 verifier) on val/test.
#
# Launch in a memory-capped systemd scope:
#   systemd-run --user --scope -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/train_road_roi_1280.sh >>runs/road_roi_s_1280.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

REPO="$PWD"
VENV_PY="$REPO/.venv/bin/python"
COMFY_PY="/home/ad/miniconda3/envs/comfy/bin/python"

NAME="${ROI_NAME:-road_roi_s_1280}"
SPLIT="${ROI_SPLIT:-datasets/clean_split_v2_road1280}"
MODEL="${ROI_MODEL:-runs/clean_v2_1280-yolo26s/weights/best.pt}"
IMGSZ="${ROI_IMGSZ:-1280}"
BATCH="${ROI_BATCH:-4}"
EPOCHS="${ROI_EPOCHS:-8}"
PATIENCE="${ROI_PATIENCE:-4}"
STAGE2_CKPT="${ROI_STAGE2_CKPT:-runs/stage2_convnext_s_v2/weights/best.pt}"
RUN_DIR="$REPO/runs/$NAME"

if [[ ! -f "$SPLIT/data.yaml" ]]; then
  echo "=== $(date -Is) Building road-ROI split -> $SPLIT ==="
  "$VENV_PY" -u scripts/build_road_roi_split.py --base datasets/clean_split_v2_1280 --out "$SPLIT"
fi

echo "=== $(date -Is) Training $NAME ($MODEL @ imgsz=$IMGSZ, batch=$BATCH, epochs=$EPOCHS) ==="
"$VENV_PY" -u scripts/train_stage1_recall.py \
  --repo-root "$REPO" \
  --split "$SPLIT" \
  --model "$MODEL" \
  --name "$NAME" \
  --epochs "$EPOCHS" \
  --patience "$PATIENCE" \
  --batch "$BATCH" \
  --imgsz "$IMGSZ" \
  --workers 4 \
  --optimizer MuSGD \
  --lr0 "${ROI_LR0:-0.002}" \
  --mosaic 0.0 \
  --close-mosaic 0 \
  --mixup 0.0 \
  --scale 0.35 \
  --erasing 0.1 \
  --pos-weight "${ROI_POS_W:-1.5}" \
  --neg-weight "${ROI_NEG_W:-0.75}" \
  --o2o-pos-weight "${ROI_O2O_POS_W:-1.2}" \
  --o2o-neg-weight "${ROI_O2O_NEG_W:-0.85}" \
  --neg-gamma 0.0 \
  --small-box-boost "${ROI_SMALL_BOOST:-1.25}" \
  --beta 2.0 \
  --eval-conf 0.15 \
  --skip-post-pred \
  --resume
rc=$?
if ((rc != 0)); then
  echo "error: training exited with $rc"
  exit "$rc"
fi

WEIGHTS="$RUN_DIR/weights/best.pt"
[[ -f "$WEIGHTS" ]] || WEIGHTS="$RUN_DIR/weights/best_recall.pt"

echo "=== $(date -Is) Evaluating $NAME (full_1280 + Stage 2) ==="
"$COMFY_PY" -u scripts/eval_road_roi_1280.py \
  --name "${NAME}_full1280" \
  --weights "$WEIGHTS" \
  --mode full_1280 \
  --imgsz "$IMGSZ" \
  --stage2-ckpt "$STAGE2_CKPT" \
  --min-s1-conf 0.01

echo "=== $(date -Is) Evaluating $NAME (road_roi_tiles @ 640 + Stage 2) ==="
"$COMFY_PY" -u scripts/eval_road_roi_1280.py \
  --name "${NAME}_roitiles640" \
  --weights "$WEIGHTS" \
  --mode road_roi_tiles \
  --imgsz 640 \
  --stage2-ckpt "$STAGE2_CKPT" \
  --min-s1-conf 0.01

echo "=== $(date -Is) ROAD ROI 1280 PIPELINE DONE ==="
