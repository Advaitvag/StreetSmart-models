#!/usr/bin/env bash
# Wait for the running D-FINE-m training to finish, evaluate D-FINE-m,
# then run YOLO26m on the same multi-class split overnight, and score all
# models head-to-head on eval_false_alarms.py and eval_road_seg.py.
#
# Launch in a memory-capped systemd user unit so it survives terminal close:
#   systemd-run --user --unit=streetsmart-overnight --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_overnight_dfine_then_yolo.sh >>runs/overnight_v5mc.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

REPO="$PWD"
COMFY_PY="/home/ad/miniconda3/envs/comfy/bin/python"
VENV_PY="$REPO/.venv/bin/python"

echo "=== $(date -Is) Waiting for D-FINE-m training to finish ==="
while pgrep -f "scripts/train_dfine.py" >/dev/null 2>&1; do
  sleep 30
done

if [[ ! -f "$REPO/runs/dfine_m_v5mc/weights/best.pt" ]]; then
  echo "error: D-FINE-m best.pt missing; aborting overnight pipeline"
  exit 1
fi

echo "=== $(date -Is) Evaluating D-FINE-m (test + pothole-free) ==="
"$COMFY_PY" -u scripts/train_dfine.py --eval-only \
  --out runs/dfine_m_v5mc \
  --pred-out runs/eval_false_alarms/preds_dfine_m_v5mc.json

echo "=== $(date -Is) Starting YOLO26m multi-class training on v5_mc ==="
"$VENV_PY" -u scripts/train_yolo_v5mc.py \
  --epochs 60 --patience 15 --batch 8 --workers 4 \
  --name yolo26m_v5mc \
  --pred-out runs/eval_false_alarms/preds_yolo26m_v5mc.json \
  > runs/yolo26m_v5mc.log 2>&1

echo "=== $(date -Is) Scoring head-to-head comparison ==="
"$COMFY_PY" -u scripts/eval_false_alarms.py \
  --model "clean_v2=runs/clean_v2-yolo26m/weights/best.pt" \
  --model "soup3=runs/merge_v4/soup3.pt" \
  --model "dfine_m_v5mc=$REPO/runs/dfine_m_v5mc/weights/best.pt" \
  --model "yolo26m_v5mc=$REPO/runs/yolo26m_v5mc/weights/best_pothole.pt" \
  --out runs/eval_false_alarms/head_to_head_v5mc.json

# Wait: eval_false_alarms.py predicts via YOLO() if cache is missing;
# preds_dfine_m_v5mc.json and preds_yolo26m_v5mc.json already match its cache
# key ("weights"), so it reuses the cached predictions without calling YOLO() on D-FINE!

echo "=== $(date -Is) Evaluating road segmentation on D-FINE-m & YOLO26m ==="
"$COMFY_PY" -u scripts/eval_road_seg.py \
  --preds clean_v2=runs/eval_false_alarms/preds_clean_v2.json \
  --preds dfine_m_v5mc=runs/eval_false_alarms/preds_dfine_m_v5mc.json \
  --preds yolo26m_v5mc=runs/eval_false_alarms/preds_yolo26m_v5mc.json \
  --out runs/road_seg/head_to_head_road_seg.json

notify-send -a "StreetSmart Overnight" "Head-to-head v5_mc complete" \
  "D-FINE-m and YOLO26m multi-class finished. See runs/eval_false_alarms/head_to_head_v5mc.json" 2>/dev/null || true
echo "=== $(date -Is) OVERNIGHT PIPELINE DONE ==="
