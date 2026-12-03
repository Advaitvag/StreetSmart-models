#!/usr/bin/env bash
# Score-layer edit of clean_v2 (scripts/head_edit.py), chosen on val.
#
# Selection rule, fixed before any result: among the edits whose val AP50 is
# at least clean_v2's minus 0.005, the one flagging the fewest pothole-free val
# frames at conf 0.25 (ties: higher AP50). If none flags fewer than clean_v2,
# the edit did not work. Only the selected edit is scored on test.
#
#   systemd-run --user --unit=streetsmart-head-edit --working-directory="$PWD" \
#     -p MemoryMax=7500M -p CPUWeight=50 \
#     /bin/bash -c 'exec scripts/run_head_edit.sh >>runs/head_edit.log 2>&1'
#
# Undo: delete runs/head_edit (the base checkpoint is only read).
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
PY=.venv/bin/python
OUT=runs/head_edit
C=runs/clean_v2-yolo26m/weights/best.pt

$PY scripts/head_edit.py all --weights "$C" --out $OUT
models=(--model "clean_v2=$C")
for v in P PB; do for a in 0.25 0.5 1 2; do models+=(--model "${v}_a$a=$OUT/${v}_a$a.pt"); done; done
$PY scripts/eval_val_selection.py "${models[@]}" --out $OUT/val_selection.json
echo "HEAD EDIT VAL DONE"
