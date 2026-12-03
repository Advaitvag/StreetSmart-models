# Weight-space merges (2026-11-29)

Made by scripts/run_merge_v4.sh (scripts/merge_weights.py, scripts/eval_val_selection.py).
Ingredients all start from runs/clean_v2-yolo26m/weights/best.pt.
ft_v3neg was stopped at epoch 11/30; its best.pt (epoch 9) is copied to
ingredients/ft_v3neg_ep9_best.pt because resuming that run overwrites the original.

Selection (rule fixed before results): highest val AP50 among merges whose
pothole-free val flag rate @0.25 <= halfway between clean_v2 and ft_v4 -> soup3
(1/3 clean_v2 + 1/3 ft_v4 + 1/3 ft_v3neg_ep9). Val: val_selection.json.
Test (scored once): runs/eval_false_alarms/merge_soup3.json.
Undo: delete this folder (inputs were only read).
