#!/usr/bin/env bash
# Weight-space merges of clean_v2 and its fine-tunes, chosen on val.
#
# ft_v4 (fine-tuned from clean_v2 with pothole-free images) flags far fewer
# pothole-free frames but scores lower AP50 than clean_v2
# (runs/eval_false_alarms/finetune_partial.json). The merges below look for a
# point between them. All ingredients start from clean_v2 best.pt, so they can
# be averaged (scripts/merge_weights.py). Selection rule, fixed before any
# result: highest val AP50 among models whose pothole-free val flag rate at
# conf 0.25 is at most halfway between clean_v2's and ft_v4's. Only the
# selected merge is then scored on test (scripts/eval_false_alarms.py).
#
#   systemd-run --user --unit=streetsmart-merge --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_merge_v4.sh >>runs/merge_v4.log 2>&1'
#
# Undo: delete runs/merge_v4 (inputs are only read).
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
PY=.venv/bin/python
OUT=runs/merge_v4
C=runs/clean_v2-yolo26m/weights/best.pt
F4=runs/ft_v4-yolo26m/weights/best.pt
F4L=runs/ft_v4-yolo26m/weights/last.pt
F3N=runs/ft_v3neg-yolo26m/weights/best.pt # stopped run, epoch 9 of 30

merge() { # <name> <path=coef>...
  local name=$1; shift
  [[ -f $OUT/$name.pt ]] && return 0
  local args=(); for m in "$@"; do args+=(--model "$m"); done
  $PY scripts/merge_weights.py "${args[@]}" --out "$OUT/$name.pt"
}

merge wise_v4_a25   "$C=0.75" "$F4=0.25"
merge wise_v4_a50   "$C=0.5"  "$F4=0.5"
merge wise_v4_a75   "$C=0.25" "$F4=0.75"
merge wise_v3neg_a50 "$C=0.5" "$F3N=0.5"
merge soup3         "$C=0.333333333333" "$F4=0.333333333333" "$F3N=0.333333333334"
merge soup_ft2      "$F4=0.5" "$F3N=0.5"
merge swa_v4        "$F4=0.5" "$F4L=0.5"

$PY scripts/eval_val_selection.py --out $OUT/val_selection.json \
  --model clean_v2=$C --model ft_v4=$F4 --model ft_v3neg_ep9=$F3N \
  --model wise_v4_a25=$OUT/wise_v4_a25.pt --model wise_v4_a50=$OUT/wise_v4_a50.pt \
  --model wise_v4_a75=$OUT/wise_v4_a75.pt --model wise_v3neg_a50=$OUT/wise_v3neg_a50.pt \
  --model soup3=$OUT/soup3.pt --model soup_ft2=$OUT/soup_ft2.pt --model swa_v4=$OUT/swa_v4.pt
echo "MERGE VAL DONE"
