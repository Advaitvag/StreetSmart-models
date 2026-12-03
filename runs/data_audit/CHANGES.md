# Changes made on 2026-11-28 and how to undo each

No original dataset, image or label file was modified. Every data change is a new folder built from links (plus new files), so deleting the folder undoes it.

Check: after building `clean_split_v4_1280`, `find` over `clean_split_v2_1280`, `clean_split_v3_1280`, `negatives_v2_1280`, `stellenbosch_1280` and `HRP4K` listed 0 image or label files changed. `scripts/ignore_small_boxes.py` refuses to write through a link.

The current model `runs/clean_v2-yolo26m` is untouched. The fine-tunes start from its `best.pt` and write only into their own `runs/ft_*` folders.

## Data (new folders)

| Folder | What it is | Undo |
|---|---|---|
| `datasets/clean_split_v2_1280_norm` | CLAHE copy for the transfer test | delete |
| `datasets/clean_split_v3neg_1280` | v3 plus HRP4K/RDD pothole-free images, as links only | delete |
| `datasets/clean_split_v4_1280` | v3neg with potholes under 0.05% inpainted (new image and label files inside it) and phone recordings out of train/val; every change listed in `changes/` | delete |
| `datasets/relabel_phone_recordings` | copies of 430 phone-recording frames for relabelling | delete |

A first version of `clean_split_v3neg_1280` (which included the Bharat pothole-free frames) was deleted. It held links only and can be rebuilt with:

```
scripts/add_negatives_to_split.py --exclude-sources ''
```

Ultralytics writes `labels.cache` files next to the `labels` folders of any split it trains on. They are safe to delete.

## Runs (new folders)

`runs/transfer_*`, `runs/ft_v4-yolo26m`, `runs/ft_v3neg-yolo26m`, `runs/ft_v3-yolo26m`, `runs/eval_false_alarms`, `runs/data_audit`

`runs/ft_v3neg-yolo26m.killed` is the first attempt, killed by out-of-memory with no weights. It was renamed from `runs/ft_v3neg-yolo26m`.

## Scripts and docs (nothing committed)

New files, which can be deleted:

- `scripts/camera_aug.py`
- `scripts/normalize_split.py`
- `scripts/run_transfer_tests.sh`
- `scripts/add_negatives_to_split.py`
- `scripts/eval_false_alarms.py`
- `scripts/audit_labels.py`
- `scripts/ignore_small_boxes.py`
- `scripts/run_finetune_neg.sh`
- `scripts/run_v4.sh`
- `StreetSmart_docs/Code/Labelling_Rule.md`

Edited: `scripts/ablate_sources.py`. It is untracked in git, so the edit is recorded here. It added `--aug`, `--seed`, and a `summary.csv` that merges every finished config in the run folder.

To undo the summary change, replace the block after `results = [...]` with the original line:

```
results = [run_config(c.strip(), files, args, root) for c in args.configs.split(",") if c.strip()]
```
