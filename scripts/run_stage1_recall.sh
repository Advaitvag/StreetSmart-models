#!/usr/bin/env bash
# Train recall-prioritized Stage-1 YOLO26m on clean_split_v4_1280, sweep
# low confidence thresholds against clean_v2/ft_v4/soup3, and harvest
# Stage-1 proposals for Stage-2 training.
#
# Run in a memory-capped systemd user unit so it survives terminal close:
#   systemd-run --user --unit=streetsmart-stage1 --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_stage1_recall.sh >>runs/stage1_recall_v4.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

REPO="$PWD"
PY="$REPO/.venv/bin/python"
NAME="${STAGE1_NAME:-stage1_recall_v3neg-yolo26m}"
SPLIT="${STAGE1_SPLIT:-datasets/clean_split_v3neg_1280}"
RUN_DIR="$REPO/runs/$NAME"
PRED_OUT="$REPO/runs/eval_false_alarms/preds_${NAME}.json"

echo "=== $(date -Is) Stage 1 recall training: $NAME ($SPLIT) ==="
"$PY" -u scripts/train_stage1_recall.py \
  --repo-root "$REPO" \
  --split "$SPLIT" \
  --model runs/clean_v2-yolo26m/weights/best.pt \
  --name "$NAME" \
  --epochs "${STAGE1_EPOCHS:-12}" \
  --patience "${STAGE1_PATIENCE:-5}" \
  --batch "${STAGE1_BATCH:-8}" \
  --workers "${STAGE1_WORKERS:-4}" \
  --optimizer "${STAGE1_OPTIMIZER:-MuSGD}" \
  --lr0 "${STAGE1_LR0:-0.002}" \
  --mosaic "${STAGE1_MOSAIC:-0.5}" \
  --close-mosaic "${STAGE1_CLOSE_MOSAIC:-4}" \
  --mixup "${STAGE1_MIXUP:-0.1}" \
  --scale "${STAGE1_SCALE:-0.5}" \
  --erasing "${STAGE1_ERASING:-0.2}" \
  --pos-weight "${STAGE1_POS_WEIGHT:-2.0}" \
  --neg-weight "${STAGE1_NEG_WEIGHT:-0.5}" \
  --o2o-pos-weight "${STAGE1_O2O_POS_WEIGHT:-1.5}" \
  --o2o-neg-weight "${STAGE1_O2O_NEG_WEIGHT:-0.75}" \
  --neg-gamma "${STAGE1_NEG_GAMMA:-0.0}" \
  --small-box-boost "${STAGE1_SMALL_BOOST:-1.25}" \
  --beta "${STAGE1_BETA:-2.0}" \
  --eval-conf "${STAGE1_EVAL_CONF:-0.15}" \
  --pred-out "runs/eval_false_alarms/preds_${NAME}.json" \
  --resume
rc=$?
if ((rc != 0)); then
  echo "error: Stage 1 training exited with $rc"
  exit "$rc"
fi

WEIGHTS="$RUN_DIR/weights/best.pt"
[[ -f "$WEIGHTS" ]] || WEIGHTS="$RUN_DIR/weights/best_recall.pt"

echo "=== $(date -Is) Threshold sweep on val & test ==="
"$PY" -u scripts/sweep_thresholds.py \
  --mode val \
  --model "clean_v2=runs/clean_v2-yolo26m/weights/best.pt" \
  --model "ft_v4=runs/ft_v4-yolo26m/weights/best.pt" \
  --model "soup3=runs/merge_v4/soup3.pt" \
  --model "${NAME}=$WEIGHTS" \
  --out "runs/eval_false_alarms/sweep_${NAME}_val.json"

"$PY" -u scripts/sweep_thresholds.py \
  --mode test \
  --model "clean_v2=runs/clean_v2-yolo26m/weights/best.pt" \
  --model "ft_v4=runs/ft_v4-yolo26m/weights/best.pt" \
  --model "soup3=runs/merge_v4/soup3.pt" \
  --model "${NAME}=$WEIGHTS" \
  --out "runs/eval_false_alarms/sweep_${NAME}_test.json"

echo "=== $(date -Is) Harvesting Stage 1 proposals ==="
"$PY" -u scripts/harvest_stage1_proposals.py \
  --weights "$WEIGHTS" \
  --min-conf "${STAGE1_HARVEST_CONF:-0.05}" \
  --out-dir "runs/stage1_proposals_${NAME}"

echo "=== $(date -Is) STAGE 1 PIPELINE DONE ==="
