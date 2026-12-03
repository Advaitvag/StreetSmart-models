# Score-layer edit of clean_v2 (2026-11-29) — did not work

scripts/head_edit.py + scripts/run_head_edit.sh. Edit: w_s += alpha*u_s, b_s += alpha*c_s on
model.23.one2one_cv3.{0,1,2}.2 (768 weights + 3 biases), (u, c) = logistic probe on the 256-d
score-layer input, fitted on train-only boxes (10,650 pothole / 5,265 false-alarm on pothole-free frames).

* Separation check (val, held out): AUC real pothole vs false-alarm box 0.859 (model's own score)
  -> at most 0.879 with the probe. Little extra information at this layer.
* Variant P (no background term): raised 70% of background anchors -> flood of boxes, val AP50 0.000.
* Variant PB: val AP50 0.464 -> 0.466-0.476, selected PB_a1 by the pre-set rule. Test (v2_common):
  AP50 0.388 -> 0.412 with the Ultralytics-style interpolated AP, BUT COCO step AP 0.381 -> 0.360.
  The "gain" is an artifact: PB pushes background down, so only 8,254 boxes pass conf 0.001 (vs
  49,638), and np.interp from the last point to (recall 1, precision 0) adds free area.
  clean_v2 cut to its top 8,254 boxes scores 0.417 interpolated with no edit.
  At equal recall, pothole-free test frames flagged: 64 -> 58 and 22 -> 20 of 452 (small).
Conclusion: do not use these checkpoints. Undo: delete this folder.
