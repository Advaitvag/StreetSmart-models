# device/ — on-board ML pipeline (Design 1 prototype, Orange Pi 5 Max / RK3588)

Code for row 2 of `StreetSmart_docs/Design_1_Prototype_Software_Flow.pdf`: pothole detection,
road mask, tracking, privacy blur and the per-pothole record. Design, model choices and the
measurements behind them: `StreetSmart_docs/Code/Device_ML_Pipeline.md`.

The same Python runs on the PC (ONNX Runtime, CPU) and on the board (RKNN Lite, one NPU core
per model). Only `numpy` and `opencv` are needed on the board, no PyTorch or Ultralytics.

```
device/
  pipeline/        the on-board code (backends, detector, roadseg, motion, tracker, cuts, privacy, records)
  run_video.py     the full loop on a video file (PC or board)
  export/          PC-side model export: .pt/.onnx -> device ONNX (+ .json) -> .rknn
  tools/           checks and benchmarks (parity, INT8, road seg, privacy, tracking, board T10)
  requirements-board.txt
```

Every model file has a `<name>.json` next to it saying how its input is built (size, colour
order, mean/std) and how its output is decoded. Keep the pair together when copying to the board.

## 1. Export (PC, `.venv`)

```bash
# pothole detector: raw per-scale outputs, NMS-free head, camera-shaped 384x640 input
.venv/bin/python device/export/export_detector.py \
    --weights runs/stage1_ms_budget-yolo26m/weights/best.pt --imgsz 384 640 \
    --out runs/device/models/detector_ms_budget_384x640.onnx
.venv/bin/python device/tools/check_detector_parity.py --video "<video>"   # must match Ultralytics

# road mask (SegFormer-B0 needs transformers: see Device_ML_Pipeline.md for the env used)
.venv/bin/python device/export/export_roadseg.py --model ppliteseg --size 512 512

# privacy: YuNet faces on the whole 1080p frame; vehicles to blur (their plates go with them):
# stock COCO YOLO26s (yolo26s.pt from Ultralytics, in the repo root) cut to car, motorcycle, bus, truck
.venv/bin/python device/export/export_yunet.py --size 1088 1920
.venv/bin/python device/export/export_detector.py --weights yolo26s.pt --imgsz 384 640 \
    --classes 2 3 5 7 --kind vehicle_detector --floor 0.1 \
    --out runs/device/models/vehicle_yolo26s_coco_384x640.onnx

# optional, not in the default pipeline (run_video.py --plate): YOLO11s plates at 1088x1920
.venv/bin/python device/export/cut_yolo_onnx.py \
    --onnx runs/device/third_party/morsetechlab_plate/license-plate-finetune-v1s.onnx \
    --size 1088 1920 --name plate_yolo11s_1088x1920 --floor 0.2
```

## 2. Convert to .rknn (PC, `.venv-rknn` = rknn-toolkit2 2.5.0)

```bash
python3.12 -m venv .venv-rknn          # once; gitignored
.venv-rknn/bin/pip install "torch==2.2.0" --index-url https://download.pytorch.org/whl/cpu
.venv-rknn/bin/pip install rknn-toolkit2==2.5.0 "setuptools<80.1.0"

.venv/bin/python device/export/make_calib.py --set calib --size 384 640 --n 300   # letterboxed train images
.venv/bin/python device/export/make_calib.py --set eval --size 384 640 --n 100    # val images, for checking

# detector: INT8 with the score branches kept in FP16 (plain INT8 lowers every score by ~0.29)
.venv-rknn/bin/python device/export/analyze_int8.py \
    --onnx runs/device/models/detector_ms_budget_384x640.onnx --calib runs/device/calib/calib_384x640.txt \
    --hybrid --keep score --sim runs/device/calib/eval_384x640.txt --work runs/device/int8/analysis_384
.venv/bin/python device/tools/check_int8.py --onnx runs/device/models/detector_ms_budget_384x640.onnx \
    --sim runs/device/int8/detector_ms_budget_384x640_i8_hybrid_score.sim.npz \
    --set runs/device/calib/eval_384x640.csv --out runs/device/int8/check_384x640_i8_hybrid_score.json

# road mask: plain INT8 is fine (calibrate on whole frames stretched to the input)
.venv/bin/python device/export/make_calib.py --set calib --size 288 512 --n 200 --resize stretch
.venv-rknn/bin/python device/export/to_rknn.py --onnx runs/device/models/roadseg_segformer_b0_288x512.onnx \
    --calib runs/device/calib/calib_288x512_stretch.txt --quant i8

# faces: plain INT8; calibration = the exact wrapper inputs (sim_io dump), checked on Sudbury
.venv/bin/python device/tools/sim_io.py dump --model runs/device/models/face_yunet_1088x1920.onnx --kind face \
    --images runs/device/calib/calib_384x640.csv --n 100 --out runs/device/calib/face_yunet_1088x1920_calib
.venv-rknn/bin/python device/export/to_rknn.py --onnx runs/device/models/face_yunet_1088x1920.onnx \
    --calib runs/device/calib/face_yunet_1088x1920_calib.txt --quant i8

# vehicles: same head as the pothole detector, same fix (score branches in FP16); the letterboxed
# 384x640 train set calibrates it; the simulator runs on Sudbury inputs recorded by sim_io dump
.venv/bin/python device/tools/sim_io.py dump --model runs/device/models/vehicle_yolo26s_coco_384x640.onnx \
    --kind vehicle --video "<video>" --out runs/device/calib/vehicle_yolo26s_384x640_sudbury
.venv-rknn/bin/python device/export/analyze_int8.py \
    --onnx runs/device/models/vehicle_yolo26s_coco_384x640.onnx --calib runs/device/calib/calib_384x640.txt \
    --hybrid --keep score --sim runs/device/calib/vehicle_yolo26s_384x640_sudbury.txt --work runs/device/int8/analysis_vehicle
.venv/bin/python device/tools/sim_io.py compare --model runs/device/models/vehicle_yolo26s_coco_384x640.onnx \
    --kind vehicle --video "<video>" --sim runs/device/int8/vehicle_yolo26s_coco_384x640_i8_hybrid_score.sim.npz
```

`to_rknn.py --sim <list>` runs Rockchip's x86 simulator after the build (it only runs a model
built in the same session). Run every conversion in its own memory-capped unit, one at a time:
`systemd-run --user --wait --collect -p MemoryMax=7G ...` (a build peaks at ~5.5 GB).

## 3. Run on a video (PC)

```bash
.venv/bin/python device/run_video.py \
    --video "/run/media/ad/smallSSD/pothole_data/datasets/test_videos/Take a pothole tour of Greater Sudbury.mp4" \
    --out runs/device/sudbury --annotate
```

The road mask, faces and vehicles run once per record, on its best frame: road share first, then
the blur (faces with a margin, whole vehicles, which hides their plates). `--plate <onnx>` adds the
plate model on top. The road mask's road share is the only one the record keeps.
Add `--road-every-frame` to run it on every processed frame, for the road overlay in
`annotated.mp4` and `road_share_mean`.

## 4. On the board

The models to copy are in `runs/device/board_bundle/` (54 MB, `.rknn` + `.json` pairs, `SHA256SUMS`):

| File | What |
| --- | --- |
| `detector_ms_budget_384x640_i8_hybrid_score` | pothole detector, INT8 with the score branches in FP16 |
| `roadseg_segformer_b0_288x512_i8_normal` | road mask, INT8 |
| `face_yunet_1088x1920_i8` | faces, INT8 |
| `vehicle_yolo26s_coco_384x640_i8_hybrid_score` | vehicles to blur, INT8 with FP16 score branches |
| `plate_yolo11s_1088x1920_i8` | plates, INT8; optional (`--plate`), not in the default pipeline |

1. Flash Orange Pi's Ubuntu image (or ubuntu-rockchip) for the Orange Pi 5 Max; check the NPU
   driver: `sudo cat /sys/kernel/debug/rknpu/version`.
2. Copy `librknnrt.so` **2.5.0** to `/usr/lib/` (airockchip/rknn-toolkit2,
   `rknpu2/runtime/Linux/librknn_api/aarch64/`), then `pip install -r device/requirements-board.txt`.
3. Copy `device/` and `runs/device/board_bundle/` to the board; `sha256sum -c SHA256SUMS`.
4. T10 timing: each model alone on its core, then the pipeline's layout, with the detector on
   every frame (core 0) while the per-record models loop non-stop beside it (road on core 1,
   faces and vehicles on core 2) as a worst case. `detector_slowdown_under_load` near 1 means the
   cores really ran at once; far above 1 means the calls were serialized and the per-record
   models need a separate process:
   ```bash
   B=board_bundle
   python3 device/tools/bench_board.py --frames test_frames/ --out bench_board.json \
       --detector $B/detector_ms_budget_384x640_i8_hybrid_score.rknn \
       --roadseg $B/roadseg_segformer_b0_288x512_i8_normal.rknn \
       --face $B/face_yunet_1088x1920_i8.rknn --vehicle $B/vehicle_yolo26s_coco_384x640_i8_hybrid_score.rknn --dump dump/
   ```
5. The same Sudbury video as on the PC, then compare `summary.json` and the records with
   `runs/device/sudbury_full/` (the board uses INT8 scores, so counts will differ a little):
   ```bash
   python3 device/run_video.py --video sudbury.mp4 --out out_sudbury --annotate \
       --detector $B/detector_ms_budget_384x640_i8_hybrid_score.rknn \
       --roadseg $B/roadseg_segformer_b0_288x512_i8_normal.rknn \
       --face $B/face_yunet_1088x1920_i8.rknn --vehicle $B/vehicle_yolo26s_coco_384x640_i8_hybrid_score.rknn
   ```
6. Install calibration with the Arducam: hood line (`--hood-y`, fraction of frame height) and
   the face size limit (`--face-max-px`, about 0.4 x the lens focal length in pixels).

Not yet known: NPU times, whether RKNN Lite returns float outputs as the simulator did (the
build log says the outputs are stored as int8; `--dump` saves them for checking on the PC), and
whether any SegFormer op falls back to the CPU.
