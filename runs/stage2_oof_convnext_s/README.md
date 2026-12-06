# stage2_oof_convnext_s — verifier trained on out-of-fold proposals, selected end to end

Trained 2026-12-03 21:09–22:14 by `scripts/run_stage1_ms_chain.sh` step 6
(`scripts/train_stage2_oof.py`, comfy env), after steps 3–5:

- `datasets/oof2_v3`: v3 train split into 2 grouped folds (`scripts/make_oof_folds.py`).
- `runs/oof2_fold{0,1}-yolo26m`: YOLO26m from COCO, 640, 25 epochs, each trained without its
  fold. Val pFROC at 640 (Ultralytics validator): fold 0 0.517, fold 1 0.487.
- `runs/stage1_proposals_oof2/proposals_train.jsonl`: each fold model's boxes (conf >= 0.01) on
  the fold it did not train on, plus pothole-free frames outside the folds split by name hash.
  Kept: 11,580 tp, 11,404 low-IoU duplicates, 4,942 unmatched boxes on thoroughly labelled
  sources, 12,481 boxes on pothole-free frames; 54,579 other unmatched boxes skipped (may be
  unlabelled potholes). Plus 7,377 v5mc hard negatives.

Verifier: ConvNeXt-S, 224 crops with zoom box, 6 epochs. After every epoch all val candidates
of the selected Stage 1 (stage1_ms_budget-yolo26m, 640+1280 union, boxes with conf >= 0.005)
were scored and fused as s1^a · s2^(1-a); epoch and a chosen by val pFROC:
**epoch 6, a = 0.65** (epochs 1–6 all within 0.614–0.617).

## Results (same candidates for every row)

| pipeline | val pFROC | val R@1 | test pFROC | test R@1 | test negFl@1 | w/o phone pFROC | ignore-small pFROC |
|---|---|---|---|---|---|---|---|
| Stage 1 only | 0.606 | 0.536 | 0.557 | 0.489 | 0.201 | 0.702 | 0.589 |
| new verifier (OOF), a=0.65 | 0.617 | 0.537 | 0.570 | 0.501 | 0.179 | 0.718 | 0.600 |
| old verifier (stage2_convnext_s_v2), a=0.8 (its own val pick) | 0.613 | 0.543 | 0.567 | 0.500 | 0.148 | 0.713 | 0.598 |

Test R@1 per source (Stage 1 / new / old): BharatPotHole 0.31/0.32/0.33, CuratedRGB
0.69/0.74/0.70, HRP4K 0.56/0.57/0.57, PData 0.90/0.93/0.90, RDD 0.67/0.69/0.68, Roboflow
0.56/0.59/0.58, Stellenbosch 0.64/0.65/0.64, dataset-generic 0.81/0.85/0.81.

## What this shows and what it does not

- Either verifier adds about +0.01 pFROC over Stage 1 alone, on val and on every test subset.
- New vs old verifier: +0.002 to +0.005 pFROC. That is smaller than the differences between
  val and test elsewhere in this project; with one seed and no confidence interval it is not an
  established improvement. Out-of-fold proposals did not give a measurable gain here.
- The old verifier flags fewer pothole-free test frames (0.148 vs 0.179), but more on val
  (0.180 vs 0.169).
- The 0.005 candidate floor drops 66% of Stage-1 boxes and limits the most any verifier can
  reach to recall 0.716 on test (0.789 keeping every box down to 0.001).
