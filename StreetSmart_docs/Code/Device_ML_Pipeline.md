---
type: code-doc
component: Device ML pipeline
source: device/
tags:
  - code
  - device
  - rknn
---

# Device ML pipeline (Orange Pi 5 Max / RK3588)

## Purpose

Which models run on the Design 1 prototype, how they fit together, and the evidence for each
choice. Covers the "on-device" row of `Design_1_Prototype_Software_Flow.pdf`: pothole detection,
road mask, tracking (one record per pothole, not per frame), privacy blur (faces, and whole
vehicles in place of plate detection), and the saved record. Code: `device/` (see `device/README.md` for commands). Status 2026-12-07: everything runs
on the PC from the same code the board will run; nothing has run on the board yet.

All numbers below were measured on this PC unless marked **estimate** or **published**. Video
numbers use `Take a pothole tour of Greater Sudbury.mp4` (1920x1080, 29.97 fps, 12,784 frames,
18 hard cuts between clips). There are no pothole labels for that video, so video results are
counts and comparisons, not accuracy.

## How it works

```
every camera frame (30 fps)          cut check (96x54 grey difference) · road motion step (LK, 320 px)
every 6th frame (5 fps)              detector (NPU core 0)
                                     → tracker (road-plane homography + buffered IoU, 2 stages)
when a track ends (≥ 2 sightings)    on its best frame: road mask → road share (NPU core 1),
                                     then face + vehicle detection (NPU core 2)
                                     → blur → save crop + frame JPEG, then the JSON (atomic)
at a cut or a gap > 1 s              end every open track, restart motion
```

| Stage | Model | Input | Runs | Licence of weights |
| --- | --- | --- | --- | --- |
| Pothole detector | `stage1_ms_budget-yolo26m` best.pt, NMS-free (o2o) head | 384x640 letterbox (a 1080p frame, no wasted padding) | 5 fps, core 0 | AGPL-3.0 (Ultralytics); data per source |
| Road mask | SegFormer-B0 Cityscapes (fallback PP-LiteSeg-T) | 288x512, whole frame stretched | per record (best frame), core 1 | **non-commercial** (NVIDIA + Cityscapes) |
| Faces | YuNet 2023mar (OpenCV Zoo) | 1088x1920, whole frame | per record, core 2 | MIT |
| Vehicles (blurred whole, hides plates) | YOLO26s COCO (Ultralytics), cut to car, motorcycle, bus, truck | 384x640 letterbox | per record, core 2 | AGPL-3.0 (Ultralytics); COCO |
| (optional) Plates | morsetechlab YOLO11s plate, `--plate` | 1088x1920, whole frame | off by default | AGPL-3.0; data CC BY 4.0 |
| Motion | none (OpenCV LK + RANSAC homography) | 320x180 grey | every camera frame, CPU | — |
| Cuts / gaps | none (frame difference) | 96x54 grey | every camera frame, CPU | — |

### Pothole detector

- **Same model the team already evaluated.** `stage1_ms_budget-yolo26m` (see [[Models_and_Accuracy]]):
  on the v3 test set at 640, recall 0.315 at 0.25 false boxes per frame (TP:FP 2.35).
- **Export keeps the NMS-free head.** Ultralytics' own RKNN export switches YOLO26 to the
  one-to-many head + NMS. `device/export/export_detector.py` instead outputs the raw o2o box
  and score maps per stride (6 outputs), so INT8 gives pixel coordinates and scores separate
  scales, and the board decodes with numpy (top-k, no NMS).
- **Parity:** Ultralytics predict vs our ONNX + numpy decode on 40 Sudbury frames: 71 boxes
  matched, 0 unmatched, max score difference 3.0e-6 (`runs/device/parity_ultralytics_vs_onnx.json`).
- **384x640 input.** A 16:9 frame letterboxed to 640x640 is 44% grey padding. The model is
  fully convolutional, so 384x640 sees the same pixels with 40% less NPU work.
- **INT8** (rknn-toolkit2 2.5.0 simulator, 640x640, 300 letterboxed train images for
  calibration weighted to dashcam sources, scored on val images against labels):

  | 100 val images | step AP50 | recall @ 0.25 FP/img | recall @ 1 FP/img | mean score change per box |
  | --- | --- | --- | --- | --- |
  | FP32 ONNX | 0.544 | 0.461 | 0.582 | — |
  | FP16 RKNN | 0.544 | 0.461 | 0.582 | ±0.001 |
  | INT8 | 0.503 | 0.467 | 0.582 | −0.29 |
  | INT8, auto-hybrid (layers under cos 0.98 kept FP16) | 0.518 | 0.467 | 0.588 | −0.25 |
  | **INT8, score branches kept FP16 (used)** | **0.548** | **0.485** | **0.588** | **+0.003** |

  With plain INT8 almost every box loses score (95th percentile −0.05), so thresholds tuned on
  FP32, such as the tracker's 0.25 start score, would not carry over. FP16 matches FP32, so the
  export is right and the loss is quantization. Rockchip's per-layer analysis (`accuracy_analysis`)
  puts the 15 worst layers all in the score branches (`one2one_cv3.*`, the head's depthwise
  convs: single-layer cosine 0.86–0.94; backbone ≥ 0.99). Keeping just those 27 tensors in FP16
  (`device/export/analyze_int8.py --hybrid --keep score`) removes the drop: 1 of 283 boxes lost
  (37 with plain INT8), mean score change +0.003, model 23.7 MB (+0.6). The gain over FP32
  is within noise for 165 potholes. The NPU time cost of the FP16 branch is not measured yet.
  Same fix on the deployed 384x640 detector (100 val images letterboxed to 384x640): step AP50
  0.546 FP32 → 0.548, recall @ 0.25 FP/img 0.473 → 0.449, @ 1 FP/img 0.570 → 0.582 (each
  difference is about 4 of 165 potholes), mean score change −0.003, 3 of 270 boxes lost, 23.4 MB.

### Road mask

Used for the record's `road_share_best`: how much of the best sighting's box lies on road, a
tag, not a filter. It runs **once per record**, on the unblurred best frame, not on every
processed frame: the record only uses the best sighting's value, so the result is the same
(21 of 21 records identical on a 20 s Sudbury segment, `runs/device/smoke3` vs the per-frame
`runs/device/smoke2`) with about 4.8x fewer calls (448 records vs 2,131 processed frames on the
whole video). `run_video.py --road-every-frame` brings back the per-frame mask, for the annotated
video's road overlay and `road_share_mean`. Scored on 149 comma10k validation images (MIT,
road = road + lane markings; hood excluded separately):

| Model | road IoU | road IoU, hood removed | hood pixels called road | PC CPU ms |
| --- | --- | --- | --- | --- |
| PP-LiteSeg-T 512x512 | 0.361 | 0.606 | 68% | 33 |
| PP-LiteSeg-T 288x512 | 0.319 | 0.505 | 62% | 21 |
| SegFormer-B0 512x512 | 0.408 | 0.710 | 61% | 147 |
| **SegFormer-B0 288x512** | **0.444** | **0.735** | 56% | 79 |
| SegFormer-B0 288x512, INT8 RKNN (simulator) | 0.430 | 0.736 | 62% | — |

- Both Cityscapes models call the car's hood "road", so the install calibration has to supply a
  fixed hood line (`--hood-y`).
- On Sudbury, PP-LiteSeg leaves holes over broken and wet asphalt, which is where potholes
  are, while SegFormer covers them (impression from overlays, `runs/device/roadseg/video_overlays.jpg`).
- SegFormer-B0 converts to INT8 RKNN (6.5 MB, 200 stretched train frames for calibration) with
  no loss once the hood is masked (0.736 vs 0.735). Auto-hybrid FP16 layers gave no gain
  (0.734). Its speed on the NPU, and whether any of its ops fall back to the CPU, is only known
  after the board benchmark (open item 3). Published: PP-LiteSeg 512x512 runs at 23 ms per
  RK3588 core (Rockchip model zoo), the fallback if SegFormer is slow.
- Licence: both weights are non-commercial. A comma10k (MIT) fine-tune would remove that.

### Motion between samples

At 5 fps a pothole moves tens of pixels and grows between samples, so the tracker first moves
each open box with a road-plane homography. `device/tools/eval_motion.py` checks how often the
moved box lands on a detection in the next sample (878 boxes ≥ 0.5, hit = IoU ≥ 0.3 with a box
≥ 0.25):

| Motion model | hit rate | PC CPU per second of video |
| --- | --- | --- |
| none (box stays) | 10.4% | — |
| homography between the two 5 fps frames (best settings) | 13.0% | 61 ms |
| **homographies chained over every camera frame, 320 px** | **28.7%** | 111 ms |
| chained, 480 px | 29.7% | 167 ms |
| chained every 2nd frame (15 fps) | 24.5% | 74 ms |

The direct estimate barely beats no motion: 0.2 s apart, smooth asphalt gives optical flow
too little to lock onto. Chaining small steps works. The 29% absolute rate also counts the
detector not firing again on the next sample, so it is not pure motion error. On the board the
camera frames in between are decoded anyway (cut check), so chaining adds CPU only, not NPU.

### Tracking and hard cuts

Two-stage association (ByteTrack style): boxes ≥ 0.25 first, then boxes down to the 0.005 floor
only extend existing tracks; buffered IoU (buffer 0.3, match 0.2); a track ends after 2 missed
samples, when its predicted box leaves the frame, or at a cut/gap. A record needs ≥ 2 sightings.

Cut detector (causal, per camera frame: mean abs difference of 96x54 grey > 15 and > 5x the
recent median) found all 18 verified Sudbury cuts, plus 1 extra at the title card.

`device/tools/eval_tracking.py` compares 5 fps trackers with a 30 fps reference tracker on the
same cached detections (325 reference tracks = "pseudo-potholes"):

| 5 fps tracker | records | pseudo-potholes split into ≥ 2 records | records per pseudo-pothole | records mixing 2 | pseudo-potholes with no record |
| --- | --- | --- | --- | --- | --- |
| **chained motion + cut reset (used)** | 447 | 24% | 1.37 | 64 | 48 |
| direct 5 fps motion | 476 | 44% | 1.87 | 118 | 66 |
| no motion (constant velocity) | 467 | 43% | 1.87 | 122 | 64 |
| plain IoU | 378 | 31% | 1.88 | 92 | 126 |

Without the cut reset, 1 record spans a cut. The reference is a proxy, not ground truth: two
30 fps references (with and without motion) agree on only 45% of detection pairs. A hand count
of potholes on a short clip is needed to turn this into a duplicate rate (open item 4).

### Privacy blur

Blur runs on the record's best frame before anything is saved; a failure saves the record
without images (REQ-04). Each record lists the blurred boxes and scores for audit
(`blurred.faces`, `blurred.vehicles`, `blurred.faces_ignored`).

**Plates are hidden by blurring whole vehicles (used since 2026-12-07).** A stock COCO YOLO26s
(Ultralytics) at 384x640 finds cars, motorcycles, buses and trucks; every box down to 0.1 is
blurred with a 5% margin, which hides the plate on it.

- **Export:** `export_detector.py --classes 2 3 5 7` rebuilds the last convolution of each class
  branch with just those four output channels, so the graph stays plain convolutions and the
  board decodes it like the pothole detector. Parity with Ultralytics on 28 Sudbury frames: 275
  of 275 boxes matched (IoU > 0.99), score difference mean 0.0007, max 0.017.
- **Coverage** (`device/tools/eval_vehicle_blur.py`, the 448 Sudbury records' best frames,
  against the boxes the plate model blurred there): 249 of 289 plate boxes lie inside a vehicle
  box, and 91 of the 94 scoring ≥ 0.5. By eye the 40 outside are not plates: the title
  overlay, shop signs, house walls, snow and road debris (impression,
  `runs/device/vehicle_blur/yolo26s/plates_not_in_vehicle.jpg`). The full run with vehicle
  blur gives the same 249 of 289.
- **Threshold 0.1:** at 0.25, two real 14 px plates at frame 8970 are missed: their queued,
  oncoming vehicles score 0.20–0.24 (YOLO26m: 0.57–0.72). Over-blurring is cheap. YOLO26n
  misses more (88 of the 94 plates scoring ≥ 0.5).
- **Cost of the extra blur** (full run, vehicles + faces vs the plate model + faces before, both
  with the 300 px face limit): blurred share of the frame mean 5.1% (p90 13.9%) vs 0.7% (p90
  0.4%); saved crops more than 10% blurred 19 vs 2; pothole box more than half blurred in 3
  records vs 0. Those 3: twice the same pothole beside a passing car whose box (0.59 and 0.46)
  reaches far below the car over the road, and once a false 0.12 vehicle box on a water-filled
  pothole that the detector scored 0.78. No plate box lies in any of those vehicle boxes. A rule
  for this is open item 7. Blurring only the lower half of each vehicle box halves the area but
  keeps only 161 of 247 plates inside.
- **Why not the plate model:** 12.5 instead of 111.8 GFLOPs, a stock model with a published
  RKNN speed (YOLO26s at 640x640: 33 ms per RK3588 core, Rockchip), and no dependence on the
  plate model's Roboflow data, which leaks between its train and test splits.
- **INT8** with the score branches in FP16, as for the pothole detector (`analyze_int8.py
  --hybrid --keep score`, 11.6 MB). Simulator vs ONNX on 98 Sudbury frames: 837 of 919 ONNX
  vehicle boxes ≥ 0.1 kept (260 of 291 at 0.5), mean score change −0.04 (5th percentile −0.18);
  912 of 919 if INT8 boxes count down to 0.05. The boxes it loses carry no plate: the same plate
  boxes lie inside the INT8 and the ONNX blur (67 of 71 plate boxes ≥ 0.25, 30 of 30 ≥ 0.5) at
  thresholds 0.05, 0.1 and 0.25 (`device/tools/check_vehicle_int8_plates.py`), so 0.1 stays.
- **Not shown:** close cars with large, readable plates (Sudbury has few). Faces vs COCO person
  boxes can't be judged here, because most face boxes in these records are false; faces stay
  with YuNet.

**Faces: YuNet** on the whole 1088x1920 frame (faces in dashcam video are 8–35 px tall).

- Our decode matches OpenCV's `FaceDetectorYN` box for box on 5 frames. The two clear faces
  checked on Sudbury scored 0.58 (8x10 px) and 0.78 (30x35 px), under OpenCV's usual 0.9
  threshold, while the top score (0.79) is a car wheel: score alone cannot separate them. At
  0.3 it also returns large boxes (up to ~600 px) over road, wheels and signs.
- **INT8** (simulator vs ONNX on 98 Sudbury frames, inputs recorded from the wrapper by
  `device/tools/sim_io.py`): 11 of 13 boxes kept at 0.5 and 53 of 61 at 0.3, mean score change
  0.00 (5th–95th percentile −0.09 to +0.11). Counting INT8 boxes down to 0.1 below the ONNX
  threshold recovers 12 of 13 at 0.5 and 61 of 61 at 0.3: a lower face floor on the board
  narrows the gap but does not close it, so the floor has to be chosen on INT8 scores with the
  D-4 set. 1.6 MB.
- **Face size limit (used).** A 0.25 m face is only ~0.4 x focal length (px) tall at 0.6 m, so
  for a lens with a ~800 px focal length nothing outside the windshield can give a 300 px face.
  Face boxes taller than `--face-max-px` (300 here; set it from the Arducam's focal length at
  install) are not blurred and are listed under `faces_ignored` in the record. On the 448
  Sudbury records: 26 face boxes ignored, and records with more than half of the pothole box
  blurred by a face fell from 17 to 0 (those were 465–614 px boxes on empty road, scores
  0.51–0.72). This narrows REQ-04's "blur every detected face" to boxes that can physically be
  a face: the team should confirm it.

**Plate model (used until 2026-12-07; optional now with `--plate`).** morsetechlab YOLO11s at
1088x1920: on 195 Sudbury frames, boxes ≥ 0.3 / ≥ 0.7: 139 / 19 (YOLO11n 121 / 4; YOLO11s at
640x640 26 / 2, plates become too small). Crops ≥ 0.45 are nearly all plates by eye; below 0.3
signs and road appear. INT8 keeps every ONNX box (30 of 30 at 0.5) but raises scores by 0.09 on
average, so it adds boxes (80 vs 30 at 0.5); 12.6 MB. Running it at 384x640 on a 640x360 copy of
the frame (12.8 GFLOPs) caught only 31 of its 139 full-resolution boxes
(`device/tools/eval_privacy_scale.py`).

**NFR-07 (≥ 95% of labelled faces and plates found) is not measured:** it needs the D-4
labelled set, built from dashcam frames rather than generic face photos (open item 5). With
vehicle blur, a labelled plate counts as found when it lies inside a blurred vehicle box.

### Full Sudbury run

`device/run_video.py` on the whole video with the defaults of 2026-12-07 (cached FP32
detections, which equal the ONNX output; ONNX road, face and vehicle models on the PC CPU;
`runs/device/sudbury_full_v2/`): 2,131 processed frames, 448 records (438 in the 390 s of
driving footage = 67 per minute), 1,034 tracks ended of which 586 had a single sighting and were
dropped, 20 resets (19 cuts + 1 at the title card), 85% of motion steps found a homography.
End reasons: not seen 245, left view 196, cut 7. Blur: 3,775 vehicle boxes in 412 records, 51
face boxes in 44 records (26 more ignored by the size limit), 0 blur failures. Records, track
ids and best frames are identical to the earlier per-frame-road, plate-model run
(`runs/device/sudbury_full/`); road share matches in 447 of 448 records, and the 448th (a 0.1 px
rounding of the box before the road share) is fixed and checked on 41 records
(`runs/device/smoke5/`). Of 30 random record crops from the earlier run, most show potholes or
broken patches; one is a manhole cover, one a white object (impression). PC stage times are
inflated by ONNX Runtime threads competing and say nothing about the board.

### Model cost and lighter options

Parameters and compute per call (`device/tools/model_cost.py`, counted from real tensor shapes;
GFLOPs = 2 x multiply-adds), and the load at the rates the pipeline calls each model on Sudbury
(5 processed frames/s, 1.12 records/s):

| Model | Input | Params | GFLOPs / call | Calls / s | GFLOPs / s |
| --- | --- | --- | --- | --- | --- |
| Detector YOLO26m (ms_budget) | 384x640 | 20.35 M | 40.8 | 5 | 204 |
| Road SegFormer-B0 | 288x512 | 3.72 M | 8.3 | 1.12 | 9 |
| Faces YuNet | 1088x1920 | 0.05 M | 3.5 | 1.12 | 4 |
| Vehicles YOLO26s COCO | 384x640 | 9.52 M | 12.5 | 1.12 | 14 |
| (was used) Plates YOLO11s | 1088x1920 | 9.41 M | 111.8 | 1.12 | 125 |
| (alt) Detector YOLO26s | 384x640 | 9.47 M | 12.4 | 5 | 62 |
| (alt) Road PP-LiteSeg-T | 288x512 | 8.04 M | 6.4 | 1.12 | 7 |
| (alt) Plates YOLO11n | 1088x1920 | 2.58 M | 33.8 | 1.12 | 38 |
| (alt) Plates YOLO11s | 384x640 | 9.41 M | 12.8 | 1.12 | 14 |
| (alt) Vehicles YOLO26n COCO | 384x640 | 2.43 M | 3.3 | 1.12 | 4 |

Estimate only: Rockchip's zoo time for YOLO26m at 640 (68.1 GFLOPs in 71 ms) is ~1 TFLOP/s of
useful work per NPU core; at that rate the current load (~230 GFLOPs/s, 88% of it the pothole
detector) is ~0.23 of one core spread over three, or ~0.4 at Ultralytics' slower figure. With
the road mask per record and vehicles in place of the full-frame plate model, the load dropped
from ~375 GFLOPs/s. More speed-ups buy headroom and heat, not the 5 fps target,
unless the board timing comes in far worse.

Measured on the lighter options:

- **Smaller detector costs recall.** YOLO26s (`clean_v2_1280-yolo26s`, trained at 1280) at 640
  with the team's budget evaluation (`runs/device/detector_small_eval/`): val R@0.25 0.335 /
  R@1 0.461 vs 0.362 / 0.488 for the deployed YOLO26m; test 0.274 / 0.369 vs 0.315 / 0.442.
  Val and test agree. A YOLO26s trained with the ms_budget recipe is not measured.
- **Road mask once per record (used):** same `road_share_best`, about 4.8x fewer
  calls (see Road mask). It barely changes the records anyway: only 6 of 448 Sudbury records
  have less than half their box on road. A fixed road polygon from the install calibration would
  remove the model altogether (not measured).
- **Privacy on a small context image** (tested before vehicle blur; now it would only save
  storage and upload, not compute). 6 of 340 blur boxes touch the saved pothole crop;
  plates are median 20x12 px at full resolution. Storing the context frame at 640x360 and
  running detection on it (plate model 12.8 instead of 111.8 GFLOPs) covers only 31 of 139
  full-resolution plate boxes and 1 of 22 face boxes (`device/tools/eval_privacy_scale.py`),
  but the missed ones are 4–11 px wide in the stored image, and every missed box ≥ 20 px wide
  is a house, sign or road by eye (impression, `runs/device/privacy_scale/`). The footage has
  no close, large real plate, so catching those at 640x360 is not shown. The pothole crop
  would still get full-resolution detection (median crop 321x164).
- **Blur whole vehicles instead of finding plates (used):** 12.5 instead of 111.8 GFLOPs and every
  real plate covered on Sudbury; see Privacy blur.
- **Detector crop to the road:** not a safe saving. Sudbury's horizon is high and 34% of boxes
  ≥ 0.25 have their top edge in the upper 40% of the frame.
- **Motion** is already classical (LK + RANSAC); following every 2nd frame halves its CPU for
  a 24.5% vs 28.7% next-sample hit. A homography from GPS speed and heading plus the camera
  height and tilt would need no image work but cannot be tested on Sudbury.

### Records

One JSON per pothole track: time, frame, first/last frame, sightings, best and mean score, box,
road share of the best box (`road_share_mean` only with `--road-every-frame`), end reason, model version, ±5 s clip window, GPS (null in video tests), blur boxes.
Crop and full frame JPEGs are written first and the JSON last (temp file + fsync + rename), so a
power cut never leaves a JSON pointing at missing images.

## Usage

See `device/README.md`: export → RKNN conversion → `device/run_video.py` on a video →
`device/tools/bench_board.py` on the board (T10).

## Open items

1. INT8 detector: fixed in the simulator by keeping the score branches in FP16; check its NPU
   time on the board (fallback: plain INT8 with thresholds re-tuned on INT8 scores). The vehicle
   model uses the same fix.
2. Road mask: SegFormer-B0 INT8 keeps its accuracy in the simulator; NPU time is unknown until
   the board benchmark.
3. Board timing (T10, `bench_board.py`): nothing is measured on the NPU yet. Published single-core
   INT8 times (Rockchip zoo, 640x640): YOLO26m 71 ms, YOLO26s 33 ms, PP-LiteSeg 23 ms.
   Ultralytics lists YOLO26m at 122 ms, so the sources disagree by 1.8x.
4. Duplicate rate: hand-count potholes in a 60 s clip and compare with the records.
5. D-4 privacy set from dashcam frames (NFR-07 find rate): pick the face floor on INT8 scores;
   count labelled plates inside the vehicle blur, including close cars with large plates, which
   Sudbury lacks; confirm the face size limit and set it from the Arducam's focal length.
6. Licences: road weights are non-commercial (a comma10k fine-tune would fix that); the
   vehicle model is AGPL-3.0 like the pothole detector. The optional plate model's data leaks
   between train and test on Roboflow, so its published accuracy is not trustworthy.
7. Vehicle blur over potholes: in 3 of 448 Sudbury records more than half of the pothole box is
   blurred (Privacy blur). Two options, not measured: skip vehicle boxes under 0.25 that cover the
   pothole box (fixes 1 of the 3), or never blur inside the pothole box and run the plate model
   on that box alone (fixes all 3, adds a small full-resolution plate check). Team decision.

## Related

- [[Models_and_Accuracy]]: detector accuracy
- [[Backend_Pipeline]]: the workstation path (ONNX in Go)
