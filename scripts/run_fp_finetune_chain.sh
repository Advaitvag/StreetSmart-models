#!/usr/bin/env bash
# Fine-tune Stage 1 and the Stage-2 verifier on the team's fp_labeler labels
# (2026-12-06), then select and evaluate them with the team metric
# (scripts/eval_fp_finetune.py; its docstring holds the protocol). Idempotent:
# every step is skipped once its output exists and Stage-1 training resumes from
# last.pt, so the unit can restart after an OOM kill.
#
#   0. data: apply_fp_labels.py -> runs/stage1_proposals_oof2_fp (verifier: pothole+degraded+crack 1, others 0)
#            build_fp_split.py  -> datasets/clean_split_v3fp_1280 (pothole+crack+degradation = 1 class)
#   1. verifier, seed 0: train_stage2_oof.py recipe unchanged, new proposals, v5_mc cracks/erosion as
#      positives; used at its last epoch (6): its built-in epoch pick scores potholes only
#   2. Stage 1 ft_fp:   ms_budget best.pt + 5 epochs on v3fp, weights kept per epoch
#   3. Stage 1 ft_ctrl: same recipe on unchanged v3 (control)
#   4. per-epoch val predictions + verifier scores -> epoch per run (eval_fp_finetune.py select, damage target)
#   5. verifier, seed 1 (training-noise check)
#   6. test predictions of the selected epochs; verifier scores for every compared system
#   7. eval_fp_finetune.py report -> runs/fp_finetune/report.json (targets damage, damage_rddcur, pothole)
#
# Launch (training must run in its own capped unit):
#   systemd-run --user --unit=streetsmart-fp --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 -p Restart=on-failure -p RestartSec=120 \
#     -p StartLimitBurst=6 -p StartLimitIntervalSec=12h \
#     /bin/bash -c 'exec scripts/run_fp_finetune_chain.sh >>runs/fp_finetune_chain.log 2>&1'
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export PYTORCH_ALLOC_CONF=expandable_segments:True
VENV=.venv/bin/python
COMFY=/home/ad/miniconda3/envs/comfy/bin/python
MS=runs/stage1_ms_budget-yolo26m
EN=runs/report_ratio/evalneg_preds
FT=runs/fp_finetune
V0=runs/stage2_oof_fp_convnext_s/weights/last.pt
V1W=runs/stage2_oof_fp_convnext_s_seed1/weights/last.pt
VOLD=runs/stage2_oof_convnext_s/weights/best.pt
step() { echo "=== $(date -Is) $*"; }
die() { echo "error: $*"; exit 1; }
mkdir -p "$FT"

if [[ ! -f runs/stage1_proposals_oof2_fp/proposals_train.jsonl ]]; then
  step "0. team labels -> verifier proposals"
  "$VENV" scripts/apply_fp_labels.py --src runs/stage1_proposals_oof2/proposals_train.jsonl \
    --out runs/stage1_proposals_oof2_fp/proposals_train.jsonl || die "apply_fp_labels"
fi
if [[ ! -f datasets/clean_split_v3fp_1280/data_train.yaml ]]; then
  step "0. one-class Stage-1 split"
  "$VENV" scripts/build_fp_split.py || die "build_fp_split"
fi

train_ver() {  # $1 out dir, $2 seed
  if [[ ! -f $1/.done ]]; then
    step "verifier $1 (seed $2)"
    "$COMFY" -u scripts/train_stage2_oof.py --draw-zoom-box --seed "$2" \
      --proposals runs/stage1_proposals_oof2_fp/proposals_train.jsonl \
      --stage1-val-preds "$MS/preds_val_selected.json" --stage1-test-preds "$MS/preds_test_selected.json" \
      --old-ckpt "$VOLD" --out "$1" || die "verifier $1"
  fi
}
train_s1() {  # $1 short name, $2 data yaml
  local N=stage1_$1-yolo26m
  if [[ ! -f runs/$N/.trained ]]; then
    step "Stage 1 $N on $2"
    "$VENV" -u scripts/train_stage1_budget.py --name "$N" --data "$2" --model "$MS/weights/best.pt" \
      --epochs 5 --batch 3 --imgsz 1280 --ms-min 640 --val-sizes 640 --lr0 0.002 --close-mosaic 2 \
      --no-val --save-period 1 --resume
    rc=$?; ((rc == 0)) || die "training $N exited with $rc"
  fi
}
score() {  # $1 ckpt, $2 Stage-1 preds, $3 split, $4 out, [$5 --all-images]
  [[ -f $4 ]] || "$COMFY" -u scripts/score_stage2.py --ckpt "$1" --preds "$2" --split "$3" --out "$4" ${5:-} \
    || die "score $4"
}

train_ver runs/stage2_oof_fp_convnext_s 0
train_s1 ft_fp datasets/clean_split_v3fp_1280/data_train.yaml
train_s1 ft_ctrl datasets/selection_val_v3/data_train_v3.yaml

if [[ ! -f $FT/.selected ]]; then
  for R in ft_fp ft_ctrl; do
    for W in runs/stage1_${R}-yolo26m/weights/epoch*.pt; do
      k=$(basename "$W" .pt); k=${k#epoch}; D=$FT/epochs/$R/ep$k
      step "4. $R epoch $k: val predictions + verifier scores"
      "$VENV" -u scripts/predict_stage1_sets.py --weights "$W" --prefix ep --out "$D" --splits val || die "predict $W"
      score "$V0" "$D/ep_val.json" val "$D/fp_s0_val.json"
      score "$V0" "$D/ep_evalneg_val.json" val "$D/fp_s0_evalneg_val.json" --all-images
    done
  done
  step "4. epoch selection"
  "$VENV" -u scripts/eval_fp_finetune.py select || die "select"
  touch "$FT/.selected"
fi

train_ver runs/stage2_oof_fp_convnext_s_seed1 1

for R in ft_fp ft_ctrl; do
  step "6. $R selected epoch: predictions"
  "$VENV" -u scripts/predict_stage1_sets.py --weights "runs/stage1_${R}-yolo26m/weights/selected.pt" \
    --prefix "${R}_640" --out "$FT/preds" --splits val,test || die "predict $R"
done
for spec in "ms_budget_640 fp_s0 $V0" "ms_budget_640 fp_s1 $V1W" "ft_fp_640 fp_s0 $V0" "ft_fp_640 fp_s1 $V1W" \
            "ft_fp_640 old $VOLD" "ft_ctrl_640 fp_s0 $V0"; do
  read -r C VN CK <<<"$spec"
  for sp in val test; do
    if [[ $C == ms_budget_640 ]]; then pr=$MS/preds_${sp}_640.json; pe=$EN/ms_budget_640_${sp}.json
    else pr=$FT/preds/${C}_${sp}.json; pe=$FT/preds/${C}_evalneg_${sp}.json; fi
    step "6. score $C with $VN ($sp)"
    score "$CK" "$pr" "$sp" "$FT/scored/${C}__${VN}_${sp}.json"
    score "$CK" "$pe" "$sp" "$FT/scored/${C}__${VN}_evalneg_${sp}.json" --all-images
  done
done

if [[ ! -f $FT/report.json ]]; then
  step "7. report"
  "$VENV" -u scripts/eval_fp_finetune.py report >"$FT/report.log" 2>&1 || { cat "$FT/report.log"; die "report"; }
  cat "$FT/report.log"
fi
step "CHAIN DONE"
