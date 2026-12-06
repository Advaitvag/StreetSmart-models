#!/usr/bin/env bash
# Multi-scale Stage 1 selected by recall at a false-box budget, then an
# out-of-fold Stage-2 verifier selected end to end. Idempotent: every step is
# skipped once its output exists, and training resumes from last.pt, so the
# unit can restart after an OOM kill.
#
#   1. scripts/train_stage1_budget.py   YOLO26m from clean_v2, imgsz 1280 with
#      random downscale to 640-1280, fitness = pFROC at 1280 and 640 on
#      datasets/selection_val_v3 -> runs/stage1_ms_budget-yolo26m
#   2. scripts/eval_stage1_budget.py    val/test at 640/960/1280 + TTA 640+1280,
#      config chosen on val -> budget_eval.json, preds_{val,test}_selected.json
#   3. scripts/make_oof_folds.py        2 grouped folds of v3 train -> datasets/oof2_v3
#   4. scripts/train_stage1_budget.py   YOLO26m from COCO on each fold's complement (640)
#   5. scripts/harvest_oof_proposals.py each fold model on its held-out fold
#   6. scripts/train_stage2_oof.py      ConvNeXt-S verifier, epoch + alpha chosen by val pFROC
#
# Launch (see memory: training must run in its own capped unit):
#   systemd-run --user --unit=streetsmart-ms --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 -p Restart=on-failure -p RestartSec=120 \
#     -p StartLimitBurst=6 -p StartLimitIntervalSec=12h \
#     /bin/bash -c 'exec scripts/run_stage1_ms_chain.sh >>runs/stage1_ms_chain.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export PYTORCH_ALLOC_CONF=expandable_segments:True
VENV=.venv/bin/python
COMFY=/home/ad/miniconda3/envs/comfy/bin/python
MS=stage1_ms_budget-yolo26m
RUN=runs/$MS
step() { echo "=== $(date -Is) $*"; }

[[ -f datasets/selection_val_v3/data_train_v3.yaml ]] || "$VENV" scripts/build_selection_val.py || exit 1

if [[ ! -f $RUN/.trained ]]; then
  step "1. multi-scale Stage-1 training ($MS)"
  "$VENV" -u scripts/train_stage1_budget.py --name "$MS" --epochs "${MS_EPOCHS:-8}" --patience 3 \
    --batch 3 --imgsz 1280 --ms-min 640 --val-sizes 1280,640 --lr0 0.003 --close-mosaic 2 --resume
  rc=$?; ((rc == 0)) || { echo "error: training exited with $rc"; exit "$rc"; }
fi

if [[ ! -f $RUN/budget_eval.json ]]; then
  step "2. evaluate $MS at several sizes (selection on val)"
  "$VENV" -u scripts/eval_stage1_budget.py --weights "$RUN/weights/best.pt" --name ms_budget --out-dir "$RUN" || exit 1
fi

if [[ ! -f datasets/oof2_v3/folds.csv ]]; then
  step "3. grouped OOF folds"
  "$VENV" -u scripts/make_oof_folds.py || exit 1
fi

for k in 0 1; do
  N=oof2_fold${k}-yolo26m
  if [[ ! -f runs/$N/.trained ]]; then
    step "4. OOF fold model $k ($N, COCO start, 640)"
    "$VENV" -u scripts/train_stage1_budget.py --name "$N" --data "datasets/oof2_v3/data_fold${k}.yaml" \
      --model yolo26m.pt --imgsz 640 --ms-min 640 --val-sizes 640 --epochs "${OOF_EPOCHS:-25}" --patience 100 \
      --batch 8 --optimizer MuSGD --lr0 0.01 --warmup-epochs 3 --close-mosaic 5 --no-val --resume
    rc=$?; ((rc == 0)) || { echo "error: fold $k exited with $rc"; exit "$rc"; }
  fi
done

if [[ ! -f runs/stage1_proposals_oof2/proposals_train.jsonl ]]; then
  step "5. harvest out-of-fold proposals"
  "$VENV" -u scripts/harvest_oof_proposals.py \
    --weights runs/oof2_fold0-yolo26m/weights/last.pt runs/oof2_fold1-yolo26m/weights/last.pt \
    --out runs/stage1_proposals_oof2/proposals_train.jsonl.tmp || exit 1
  mv runs/stage1_proposals_oof2/proposals_train.jsonl.tmp runs/stage1_proposals_oof2/proposals_train.jsonl
fi

if [[ ! -f runs/stage2_oof_convnext_s/.done ]]; then
  step "6. Stage-2 verifier on OOF proposals, selected end to end"
  "$COMFY" -u scripts/train_stage2_oof.py --draw-zoom-box \
    --stage1-val-preds "$RUN/preds_val_selected.json" --stage1-test-preds "$RUN/preds_test_selected.json" \
    --out runs/stage2_oof_convnext_s || exit 1
fi
step "CHAIN DONE"
