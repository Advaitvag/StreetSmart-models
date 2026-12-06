# report_ratio — most reported potholes at TP:FP ≥ 3 (2026-12-05)

Target set by the team on 2026-12-05: **at least 3 true reports per false report, where a true
positive is a reported pothole.** No training here. Only cached predictions were used, plus the
OOF verifier run over cached Stage-1 boxes.

## Counting rule (`scripts/report_metrics.py`, fixed before results were read)

- A report is one output box, after the pipeline's merge step.
- Per image, in score order: a box with IoU ≥ 0.1 with a labelled pothole that hasn't been
  reported yet is a **TP**. A box that only hits potholes already reported is a **duplicate**
  and counts as neither. Every other box is a **FP**, including every box on a pothole-free frame.
- Recall = reported potholes / labelled potholes. `R@3:1` = highest recall at a threshold where
  TP ≥ 3·FP. It picks the threshold on the data it scores, so use it to compare pipelines. The
  deployment number is test recall and TP:FP **at the threshold chosen on val**.
- Pothole-free frames leave out BharatPotHole empty frames, which hide unlabelled potholes.

**Bug found and fixed:** `sweep_thresholds.load_test_sets` returns every v3 test image as a
pothole image, so the 172 empty Stellenbosch test frames were counted twice in every
`budget_metrics` test figure since 2026-12-03. Example: Stage-1 TTA test pFROC 0.557 → 0.552,
R@0.25 0.338 → 0.327. Here pothole images = test images with ≥ 1 box: 1,549 images
(4,059 potholes) + 452 pothole-free frames. Val: 1,279 (2,475) + 183. The old scripts are unchanged.

## Protocol (`scripts/eval_report_ratio.py`)

Pipeline = Stage-1 config → optional verifier fusion `s1^a·s2^(1-a)` → merge (greedy NMS
{none, 0.5, 0.3, 0.15} × containment {none, 0.8, 0.5}). Stage-1 floor 0.005 everywhere.
228 pipelines on val. Each family winner is the one with the highest val R@3:1:
**board** = one 640 pass, no verifier; **board+ver** = one 640 pass + server verifier;
**overall** = anything cached. Test is read once per winner and once per fixed reference row.
CIs: grouped bootstrap over recordings/sequences (val 377 groups, test 490), 2,000 resamples,
paired for differences.

Verifier test scores: `scripts/score_stage2.py` → `stage2_{test_tta,val_640,test_640}.json`.
Re-scoring reproduces the Dec 3 test numbers exactly (pFROC 0.570, R@1 0.501).

## Results (`report.json`, `eval.log`)

| pipeline | val R@3:1 | test R@3:1 | test recall @ val thr | test TP:FP @ val thr | test free frames flagged |
|---|---|---|---|---|---|
| board winner: clean_v2 m640 + containment 0.8 | 0.528 | 0.469 | 0.433 | 3.81 | 14.6% |
| board+ver winner: ms_budget @640 + verifier a=0.35 + NMS 0.15 | 0.539 | 0.461 | 0.419 | 3.80 | 4.0% |
| overall winner: union clean_v2 640 + clean_v2_1280 s + containment 0.5 | 0.581 | 0.506 | 0.465 | 3.80 | 15.5% |
| current pipeline: ms_budget TTA + verifier a=0.65 | 0.577 | 0.518 | 0.465 | 4.01 | 5.1% |
| ms_budget TTA, Stage 1 only | 0.535 | 0.498 | 0.448 | 4.03 | 8.4% |
| ms_budget @640 | 0.496 | 0.473 | 0.416 | 4.17 | 6.2% |
| clean_v2 m640 | 0.498 | 0.467 | 0.418 | 4.06 | 13.5% |

The same test rows (R@3:1) under other matching rules, current pipeline / board winner:
IoU 0.3 0.458 / 0.398, IoU 0.5 0.316 / 0.266, ignoring potholes < 0.05% of the frame
0.551 / 0.501, without the phone recordings 0.622 / 0.607.

Paired 95% CI of the R@3:1 difference (val; test):
- overall winner − board winner: +0.018..+0.132; +0.012..+0.065 (the second, 1280 pass helps at this mix)
- overall winner − current pipeline: −0.026..+0.037; −0.048..+0.058 (no difference)
- board+ver − board: −0.024..+0.079; −0.074..+0.033 (no difference)
- current pipeline − TTA Stage 1 only: +0.007..+0.112; −0.011..+0.052
- merge step vs none: includes 0 on val for all three winners. On test it includes 0 except for board+ver (+0.020..+0.051).

## Empty-road sensitivity (`scripts/eval_report_field_mix.py`, `field_mix.log`; post hoc, not part of the protocol)

Only 13% (val) / 23% (test) of frames are pothole-free, but a real drive is mostly empty road.
Here pothole-free frames are reweighted to a larger share of frames. They are hard negatives
(test: 274 Stellenbosch empty, 65 RDD empty, 57 RDD cracks, 56 RDD markings), so this is a
sensitivity check, not a field estimate.

| test R@3:1 at pothole-free share | 23% (as is) | 50% | 75% | 90% |
|---|---|---|---|---|
| board winner (no verifier) | 0.469 | 0.416 | 0.322 | 0.184 |
| board+ver winner | 0.461 | 0.440 | 0.395 | **0.345** |
| overall winner (two passes, no verifier) | 0.506 | 0.455 | 0.343 | 0.163 |
| current pipeline (two passes + verifier) | 0.518 | 0.493 | 0.424 | 0.330 |
| TTA Stage 1 only | 0.498 | 0.467 | 0.389 | 0.249 |

Val shows the same ordering: at 90%, board 0.212, board+ver 0.424, overall 0.227, current 0.443,
TTA Stage 1 0.097.

Paired CI (val; test):
- board+ver − board at 75%: +0.053..+0.283; +0.003..+0.203
- board+ver − board at 90%: +0.066..+0.435; +0.088..+0.307
- current − TTA Stage 1 at 90%: +0.173..+0.461; +0.018..+0.262
- current (two passes + verifier) − board+ver (one pass + verifier) at 90%: −0.071..+0.075; −0.062..+0.054
- overall winner − board at 90%: −0.102..+0.157; −0.075..+0.107

Pothole-free frames flagged at the val threshold, board+ver − board: −0.125..−0.013 (val),
−0.154..−0.062 (test).

## What this shows and what it does not

- At the frame mix of our val/test sets, every pipeline lands at about 0.42–0.47 test recall
  with TP:FP 3.8–4.2 at its val threshold. The second, 1280 pass is the only established gain.
- Once most frames are pothole-free, the verifier is what keeps 3:1 reachable: on both val and
  test, at 75% and 90%. With the verifier, the second pass adds nothing established. So the
  fixed protocol's val mix (13% free) picked the wrong winner for the field. The selection mix
  has to come from real drives.
- The CIs are wide because there are only 183 / 452 pothole-free frames. The real share of
  empty frames, and how hard real empty road is compared with these hard negatives, are not measured.
- The merge step has no established effect except with the low-alpha verifier on test.
- One seed per model. Board latency of the verifier and of a 1280 pass is not measured.

---

# v2 (2026-12-05): selection metric = R@3:1 with empty road weighted to 75% and 90%

The team's metric: **maximize reported potholes subject to TP:FP ≥ 3**, judged at a frame mix
like a real drive (mostly empty road). Until our own drives give the real share, a pipeline is
scored by the mean of R@3:1 with pothole-free frames weighted to 75% and to 90% of frames.
`scripts/eval_report_ratio_v2.py` (protocol in its docstring, fixed before results);
v1 (`eval_report_ratio.py`) unchanged.

**More pothole-free frames:** `scripts/add_eval_negatives.py` → `datasets/eval_negatives_v3`
(eval only). RDD frames with no pothole box, no train image within ±10 numbers (gap-5 chaining
would have linked every unused frame to train), anchored to a val or test image. Val +825, test
+1,026: plain road / cracks / markings, mostly Japan and Norway. Pothole-free frames are now
1,008 val and 1,478 test, up from 183 and 452. Predictions: `scripts/predict_eval_negatives.py`
(same predict code and settings) + `score_stage2.py --all-images` → `evalneg_preds/`.

## Results (`v2/report.json`, `v2_eval.log`)

Test R@3:1 (threshold on test; for comparison):

| pipeline | val score | 75% empty | 90% empty | as is |
|---|---|---|---|---|
| board winner: clean_v2 m640 + containment 0.8 | 0.264 | 0.271 | 0.157 | 0.414 |
| **board+ver winner: ms_budget @640 + verifier a=0.2 + NMS 0.3** | 0.395 | 0.360 | 0.276 | 0.415 |
| overall winner: ms_budget TTA + verifier a=0.2 + NMS 0.5 + containment 0.8 | 0.402 | 0.369 | 0.286 | 0.407 |
| current pipeline: TTA + verifier a=0.65 | 0.384 | 0.398 | 0.286 | 0.483 |
| TTA Stage 1 only | 0.192 | 0.303 | 0.193 | 0.427 |

Deployment check (val threshold on test, same weighting), 90% / 75%:
board+ver recall 0.238 at TP:FP 3.53 / 0.329 at 4.26; board 0.133 at 4.08 / 0.244 at 3.70;
overall 0.227 at 5.45 / 0.344 at 3.46. Val thresholds transfer to test at ratios between 3.5 and
10.8 across rows, so a threshold set on these sets is only roughly calibrated for the field.

Paired 95% CI, R@3:1 difference (val; test), at 75% and 90%:
- board+ver − board: +0.045..+0.186, +0.043..+0.291; +0.015..+0.175, +0.057..+0.195 → **the verifier helps**
- TTA + verifier − TTA Stage 1: +0.120..+0.307, +0.053..+0.289; +0.043..+0.155, +0.050..+0.181
- overall (two passes + verifier) − board+ver (one pass + verifier): −0.022..+0.074, −0.063..+0.052;
  −0.026..+0.015, −0.031..+0.049 → **no established gain from the 1280 pass**
- overall winner − current pipeline: includes 0 everywhere.

Board+ver winner at the 90% val threshold, test: recall by source BharatPotHole 0.09, HRP4K 0.23,
Stellenbosch 0.31, RDD 0.41, CuratedRGB 0.54, dataset-generic 0.55, PData 0.84. Share of
pothole-free frames flagged by kind: 0–3% each (RDD empty 3.1%, new RDD markings 2.1%, cracks
1.5–1.8%, Stellenbosch 0.4%). At 90% weighting, even this keeps the threshold high.
R@2:1 / R@4:1 at 90%: 0.339 / 0.222.

## What this shows and what it does not

- With 3–5× more empty frames, the verifier's gain at 75% and 90% empty road holds on val and
  test, and a second 1280 pass adds nothing clear. Recommended pipeline: one 640 pass on the
  board → verifier (a=0.2) → NMS 0.3.
- The absolute numbers are low. At 90% empty road it reports about a quarter of labelled potholes at
  3:1 (test 0.24 at the val threshold), and 9% on Bharat dashcam footage, the source closest to
  our camera.
- The added frames are RDD only: other cameras, countries and roads than Cincinnati with the
  Arducam. The 75%/90% shares are assumptions. Counting is per frame; per-pothole counting
  across frames on a real drive is not measured.
- One seed per model; verifier latency (server) not measured.
