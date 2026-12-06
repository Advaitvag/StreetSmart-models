# stage1_ms_budget-yolo26m — multi-scale Stage 1 selected by recall at a false-box budget

Trained 2026-12-03 15:39–18:00 by `scripts/run_stage1_ms_chain.sh` step 1
(`scripts/train_stage1_budget.py`), unit `streetsmart-ms`, RTX 5060 Laptop 8 GB.

## Setup

- Start: `runs/clean_v2-yolo26m/weights/best.pt`. Data: `clean_split_v3_1280/train`.
- Images loaded at 1280; each batch downscaled to a random stride multiple in [640, 1280]
  (never upscaled). Batch 3 (batch 4 ran out of GPU memory at 1280), MuSGD lr0 0.003, cosine,
  mosaic 1.0 (off for the last 2 epochs), mixup 0.1, stock YOLO26 loss.
- Fitness (`best.pt`, early stop): pFROC = mean recall (IoU 0.5) at 1, 2 and 4 false boxes per
  frame, averaged over val at 1280 and 640. Val = `datasets/selection_val_v3` (1,279 pothole
  images + 183 non-Bharat pothole-free frames; same images as `sweep_thresholds.load_val_sets`).
- 8 epochs planned, patience 3: stopped after epoch 7. **best.pt = epoch 4** (fitness 0.5625).
  About 20 min per epoch.

## Per epoch (Ultralytics validator, `budget_metrics.csv`)

| ep | pFROC 640 | R@1 640 | pFROC 1280 | R@1 1280 | maxR 1280 |
|---|---|---|---|---|---|
| 1 | 0.557 | 0.492 | 0.553 | 0.476 | 0.762 |
| 2 | 0.545 | 0.482 | 0.553 | 0.474 | 0.787 |
| 3 | 0.544 | 0.484 | 0.542 | 0.467 | 0.802 |
| 4 | 0.557 | 0.495 | 0.568 | 0.495 | 0.784 |
| 5 | 0.556 | 0.494 | 0.552 | 0.476 | 0.766 |
| 6 | 0.561 | 0.505 | 0.558 | 0.486 | 0.766 |
| 7 | 0.558 | 0.498 | 0.567 | 0.494 | 0.769 |

The curve is flat (fitness 0.543–0.563) from epoch 1 on. clean_v2 itself was not measured with this validator, so these rows cannot be compared with it; the table below can.

## Evaluation (`scripts/eval_stage1_budget.py`, `budget_eval.json`)

Same prediction code for every row (`eval_false_alarms.predict`). The configuration was chosen
on val among this model's configurations before test was read: **selected = 640+1280 test-time
union (NMS 0.6)**, board = single pass at 640.

R@b = recall when b false boxes per frame are allowed; negFl@1 = share of pothole-free frames
with any box at the R@1 threshold.

| pipeline | val pFROC | val R@1 | test pFROC | test R@1 | test negFl@1 | test w/o phone pFROC | test ignore-small pFROC |
|---|---|---|---|---|---|---|---|
| ms_budget @640 (board) | 0.553 | 0.488 | 0.494 | 0.442 | 0.162 | 0.637 | 0.535 |
| ms_budget @960 | 0.571 | 0.503 | 0.526 | 0.465 | 0.166 | 0.678 | 0.544 |
| ms_budget @1280 | 0.561 | 0.483 | 0.523 | 0.448 | 0.179 | 0.661 | 0.547 |
| ms_budget 640+1280 (selected) | 0.606 | 0.536 | 0.557 | 0.489 | 0.201 | 0.702 | 0.589 |
| clean_v2 m640 | 0.566 | 0.503 | 0.481 | 0.429 | 0.268 | 0.632 | 0.521 |
| clean_v2_1280 s@1280 | 0.573 | 0.507 | 0.477 | 0.428 | 0.259 | 0.682 | 0.480 |
| union clean_v2 640 + clean_v2_1280 s | **0.622** | **0.552** | 0.533 | 0.478 | 0.308 | 0.707 | 0.559 |

Test: 1,721 pothole images + 452 non-Bharat pothole-free frames. "w/o phone" drops the
`signal-` phone recordings (1,446 pothole images left).

Test R@1 per source, selected config vs clean_v2 m640: BharatPotHole 0.31 vs 0.24, CuratedRGB
0.69 vs 0.71, HRP4K 0.56 vs 0.43, PData 0.90 vs 0.92, RDD 0.67 vs 0.65, Roboflow 0.56 vs 0.53,
Stellenbosch 0.64 vs 0.58, dataset-generic 0.81 vs 0.80.

## What this shows and what it does not

- Single pass at 640 (the board setting): val pFROC 0.553 vs clean_v2's 0.566 (lower), test
  0.494 vs 0.481 (higher). Val and test disagree, so a gain at 640 is not established.
- The one-model 640+1280 union vs the two-model union: val 0.606 vs 0.622 (lower), test 0.557 vs
  0.533 (higher), test without phone recordings 0.702 vs 0.707. Again val and test disagree.
- Consistent in val and test: this model flags fewer pothole-free frames at the same false-box
  budget (test negFl@1 0.162 vs 0.268 at 640).
- One seed; no confidence intervals. Board latency of two passes is not measured.
- clean_v2-derived weights have seen some photos from the v3 Stellenbosch test drives (applies
  to every row).
