---
type: code-doc
component: Dataset builder
source: scripts/build_dataset.py
tags:
  - code
  - dataset
---

# Dataset Builder (`scripts/build_dataset.py`)

## Purpose

Merges independently published pothole datasets into one YOLO-format detection dataset with a single class (`0: pothole`) and a `train` / `val` split. Needs only the standard library.

## How it works

The `Builder` class ingests each source and copies image + label into `<out>/{train,val}/{images,labels}`:

| # | Source dir under `datasets/` | Builder name | Handling | Count in clean build |
| --- | --- | --- | --- | --- |
| 1 | `BharatPotHole/BharatPotHole/{train,valid,test}` | `BharatPotHole` | plain YOLO | 4,196 |
| 2 | `HRP4K/{train,valid,test}` | `HRP4K` | plain YOLO | 2,697 |
| 3 | `A Curated RGB Dataset…/Data Y12 Final/{train,valid}` | `CuratedRGB` | keep class 1 → 0 | 328 |
| 4 | `Pothole-detection-Yolov8/{train,valid,test}` | `Roboflow-YOLOv8` | plain YOLO | 300 |
| 5 | `dataset/{train,valid,test}` (images + labels in the same folder) | `dataset-generic` | plain YOLO | 1,784 |
| 6 | `PData/{images,labels}` | `PData` | **polygon → axis-aligned box** | 996 |
| 7 | `RDD_SPLIT/{train,val,test}` | `RDD` | keep **class 4** (D40 pothole) → 0; skip `China_Drone` | 3,610 (was 6,340 with the class-3 bug) |
| 8 | `cincinnati/**` + `labels/*.txt` | `Cincinnati` | **only with `--cincinnati`**; images ≤ 5 KB skipped | — |

Key details:

- **Upstream splits are ignored.** All of a source's pairs are pooled, shuffled with a single `random.Random(seed)`, and the first `int(n × train_ratio)` go to train. The rest go to val.
- `add_yolo_dir(..., cls_map=)` drops any class not in `cls_map` and remaps the kept ones. An image whose labels are all dropped (or empty) is skipped.
- `add_segmentation_dir` turns each polygon (≥ 3 points) into its bounding box.
- **Filename collisions** across sources are resolved by prefixing the later source's stem (`<source>_<stem>`).
- Outputs in `<out>/`: `data.yaml` (relative `path: .`), `build_manifest.json` (seed, ratio, `cincinnati_included`, per-source train/val counts), and `SOURCES.md` (attribution + license table).
- Refuses to write into a non-empty output dir unless `--force` is given.

> [!danger] RDD class bug (found 2026-11-27, fixed)
> `RDD_SPLIT/data.yaml` lists `3: D40_pothole`, and every build before 2026-11-27 kept class 3. Drawing the boxes shows that **class 3 is lane markings, worn white lines, crosswalks, road text and manhole covers** (the Japan/India "other damage" annotations). **Class 4 is the pothole class** (checked on crops from every country). So `combined_dataset`, `_upload_PotholesCombined` and `clean_split` contain 6,340 RDD images whose 9,115 "pothole" boxes (27.5% of all boxes) are road paint and manholes, and every model trained before 2026-11-27 learned to fire on them. US, Norway and Czech images never entered those builds because they have no class-3 boxes.
>
> Fix in `build_dataset.py`: class 4, all three RDD_SPLIT splits, and `China_Drone` skipped (top-down drone photos; a windshield camera never sees that view). Result: 3,610 RDD images with real potholes from Japan, India, Czech, Norway, the US and China (motorbike).

## Usage

```bash
.venv/bin/python scripts/build_dataset.py                 # publishable build → datasets/combined_dataset
.venv/bin/python scripts/build_dataset.py --out datasets/_upload_PotholesCombined
.venv/bin/python scripts/build_dataset.py --cincinnati --force   # local-only build incl. Cincinnati
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `--repo-root` | `.` | Everything else resolves against it |
| `--sources-dir` | `<repo-root>/datasets` | Where the upstream datasets are |
| `--out` | `<sources-dir>/combined_dataset` | Output dir |
| `--cincinnati` | off | Include Cincinnati 311 pairs (**never for publishing**) |
| `--cincinnati-images` / `--cincinnati-labels` | `cincinnati` / `labels` | Cincinnati roots |
| `--train-ratio` | `0.85` | Train fraction per source |
| `--seed` | `42` | Shuffle seed |
| `--force` | off | Allow a non-empty output dir |

## Datasets currently on disk

| Dataset | Images (train / val) | Cincinnati | Built by | Used for |
| --- | --- | --- | --- | --- |
| `datasets/combined_dataset` | 19,547 (16,468 / 3,079) | **yes** | an **earlier** version of the merge script (no `build_manifest.json`) | 50-epoch runs, night sweep, RF-DETR |
| `datasets/_upload_PotholesCombined` (`datasets/data_nocincinnati.yaml`) | 16,641 (14,139 / 2,502) | no | `build_dataset.py`, seed 42, 2026-09-03 | clean fine-tunes; staging dir for the HuggingFace upload |

> [!warning] The two splits are not compatible
> Because `combined_dataset` was split by an older script, **954 of the clean val images are in `combined_dataset/train`**. Never evaluate a model trained on `combined_dataset` on the full clean val split. Use the held-out subset in [[Models_and_Accuracy]].

> [!warning] Both splits leak near-identical images between train and val
> `build_dataset.py` splits image by image, but most sources are not independent images:
> - Roboflow exports (BharatPotHole, PothRGBD, CuratedRGB, Roboflow-YOLOv8, part of `dataset/`) hold **3 augmented copies of each photo** (`<name>_jpg.rf.<hash>.jpg`). In `_upload_PotholesCombined`, 612 val images have a copy in train.
> - BharatPotHole is **frames of 85 dashcam clips** (1,342 originals × 3 copies); `dataset/` `G*.JPG` are GoPro sequences; PothRGBD captures are seconds apart.
> - 24 label files mix polygon and box lines. Ultralytics then reads every line as a polygon, which turns the box lines into wrong boxes.
>
> `scripts/build_clean_split.py` fixes all three for training (below).

## Leak-free split (`scripts/build_clean_split.py`)

Re-splits `_upload_PotholesCombined` (both splits pooled) into `datasets/clean_split/{train,val,test}`, 80 / 10 / 10 per source. Whole **groups** go to one split. A group joins images that share file contents, a Roboflow original, a drive (BharatPotHole clips < 2 min apart, GoPro frames < 20 numbers apart, PothRGBD captures < 60 s apart) or a near-duplicate (256-bit dHash, flip-aware, distance ≤ 22; random road pairs are ≥ 43).

- Images are relative symlinks into the pool. Labels are rewritten as clean boxes (polygons → boxes, clipped to [0, 1], degenerate and duplicate boxes dropped).
- Refuses to build if any image is byte-identical to a file under `cincinnati/` or is named `SR*`.
- Verifies no group link crosses splits, then writes `data.yaml` (absolute `path`, with `test:`) and `split_manifest.json` (counts, groups, label fixes).
- Also writes `test_unseen_by_night.txt` / `data_unseen_by_night.yaml`: the test images whose whole group is absent from `combined_dataset/train`. Only on this subset can the night models be compared fairly with new runs.
- Deterministic for a given pool and `--seed` (default 0). It needs numpy + Pillow, so run it with the venv.

Build of 2026-10-19: 16,641 → 16,556 images (85 exact duplicates dropped) in 10,581 groups. Train 13,228 / val 1,671 / test 1,657. 208 test images are unseen by the night runs (116 RDD, 51 GoPro, 34 HRP4K, 7 other).

```bash
.venv/bin/python scripts/build_clean_split.py            # -> datasets/clean_split
.venv/bin/python scripts/build_clean_split.py --force    # rebuild
```

## Version 2 (2026-11-27): `combined_v2` → `clean_split_v2` → `clean_split_v2_1280`

`datasets/` is now a local folder on the internal NVMe. Each upstream source is a symlink to `/run/media/ad/smallSSD/pothole_data/datasets/` (a USB drive that reads at about 44 MB/s, too slow to train from), and everything derived is built locally:

```bash
.venv/bin/python scripts/build_dataset.py --out datasets/combined_v2          # Cincinnati-free pool, RDD fixed
.venv/bin/python scripts/find_near_dups.py --pool datasets/combined_v2        # -> combined_v2/near_dups.json
.venv/bin/python scripts/build_clean_split.py --pool datasets/combined_v2 \
    --extra-dups datasets/combined_v2/near_dups.json --out datasets/clean_split_v2
.venv/bin/python scripts/materialize_split.py --split datasets/clean_split_v2 \
    --out datasets/clean_split_v2_1280 --max-side 1280                        # training copy
```

| Step | Output | Numbers |
| --- | --- | --- |
| `build_dataset.py` | `datasets/combined_v2` (full-resolution copies, 9 GB) | 13,911 images: Bharat 4,196 · RDD 3,610 · HRP4K 2,697 · dataset-generic 1,784 · PData 996 · CuratedRGB 328 · Roboflow-YOLOv8 300 |
| `find_near_dups.py` | `combined_v2/near_dups.json` | 29,760 pairs with cosine ≥ 0.92 |
| `build_clean_split.py` | `datasets/clean_split_v2` | 13,826 images (85 exact duplicates dropped) in 3,933 groups; train 11,001 / val 1,437 / test 1,388; 0 Cincinnati matches; 0 group links across splits; 152 test images unseen by the night runs |
| `materialize_split.py` | `datasets/clean_split_v2_1280` | 4,072 images over 1,280 px re-encoded (JPEG q95), the rest symlinked; same split, labels and `sources.csv` |

**Embedding near-duplicates (`scripts/find_near_dups.py`).** dHash only compares a 16×17 grey thumbnail, so it misses crops, zooms and recolours. The script embeds every pool image with an ImageNet ResNet-50 (torchvision weights, `f(x) + f(mirror x)`) and lists pairs with cosine ≥ 0.92; `build_clean_split.py --extra-dups` joins them into groups. The threshold comes from looking at sample pairs per band: road photos are alike overall (median best match 0.945), below about 0.90 different roads in one city pair up, and from 0.92 up the pairs are the same road segment or the same photo. What it caught that dHash missed:
- **CuratedRGB ↔ dataset-generic:** about 70 pairs where CuratedRGB re-uploaded the Chitholian photos (`img-*`) with new crops/augmentations. Before v2 these could sit in train and test at once.
- **HRP4K:** a handful of drives along a few roads; frames of the same stretch now stay in one split (largest groups 400–1,200 images, which land in train).
- Further consecutive Bharat, GoPro and RDD India frames.

`build_clean_split.py` also groups RDD images of one country whose numbers are ≤ 5 apart (same drive) and writes `sources.csv` (split, image, source) for per-source evaluation and ablations.

**Which sources to keep: leave-one-source-out test (`scripts/ablate_sources.py`, 2026-11-27).** A source was to be dropped if its low-quality labels hurt the other sources. Each configuration trains YOLO26s from COCO weights for 25 epochs (640 px, cosine LR, mixup 0.1, seed 0) on `clean_split_v2_1280` minus the listed source, then scores `last.pt` on every source's val images separately. Results in `runs/ablate_sources_v2/summary.csv`.

| Removed | Train images | Δ mAP50 on the other sources | Δ mAP50-95 on the other sources | Its own val mAP50 |
| --- | --- | --- | --- | --- |
| (none: all sources) | 11,001 | — | — | — |
| Roboflow-YOLOv8 | 10,762 | +0.002 | +0.002 | 0.707 → 0.623 |
| PData | 10,206 | −0.006 | +0.004 | 0.887 → 0.605 |
| BharatPotHole | 7,762 | +0.008 | +0.006 | 0.187 → 0.053 |

Per-source val mAP50 with all sources: PData 0.887, Roboflow-YOLOv8 0.707, dataset-generic 0.622, RDD 0.558, CuratedRGB 0.527, HRP4K 0.411, BharatPotHole 0.187. Each configuration was trained once (seed 0); there are no repeat runs, so run-to-run noise was not measured. The ±0.02–0.03 "noise floor" is only an estimate from how much single sources moved when a 2% source was removed. No removal changed the others' mean by more than 0.01. **Decision: keep all seven sources** (no source measurably hurt the others; a removal that helped by less than about 0.02 could not be detected).
- **BharatPotHole** has the noisiest labels (boxes on bare road and puddles, the same spot boxed in one frame and not the next, a windshield reflection in every frame, 640×640 squashed dashcam frames), seen by eye in sampled images; how much of its 0.19 the label noise causes was not measured. Removing it did not measurably help the others, it is the only large dashcam source (the closest to the deployment camera), and without it the model nearly stops finding potholes in that footage (0.19 → 0.05). Its low score is a real weakness for deployment.
- **Roboflow-YOLOv8** boxes some cracks and patches as potholes (seen in sampled images; the share was not counted), but it is 2% of the data and neutral for the others.
- **PData** is all close-ups (median box 28% of the image), unlike dashcam views. It is neutral for the others; its 0.93 test score does not indicate dashcam performance.

`scripts/materialize_split.py --drop-sources A,B` builds the training copy without given sources while keeping every other image's split, should a later test show that one hurts.

**Why the 1,280 px copy.** The originals include 3840×2160 (HRP4K), 3680×2760 (GoPro) and 3650×2044 (RDD Norway) frames. Training at 640–1,024 px never uses those pixels, but each dataloader worker decoded them for every mosaic tile; on 2026-11-27 that used up the 14 GB of RAM and `systemd-oomd` killed the terminal session running the training. Train on `clean_split_v2_1280`, run long jobs with `systemd-run --user … -p MemoryMax=7G`, and keep `combined_v2` for tiling or higher-resolution work.

## Related

- `docs/BUILDING_THE_DATASET.md`: full per-source credits and licenses
- [[Training]] · [[Models_and_Accuracy]] · [[Known_Issues]]
