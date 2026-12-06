#!/usr/bin/env python3
"""Stage-1 predictions on datasets/eval_negatives_v3 for every config that
``eval_report_ratio.py`` compares, with the same code and settings as the cached
val/test predictions (``eval_false_alarms.predict``: conf 0.001, NMS 0.7,
max_det 300, half; TTA = ``eval_stage1_budget.union_nms`` of 640 and 1280).

Writes ``--out/<config>_<split>.json`` ({"weights", "imgsz", "preds"}).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_false_alarms import predict  # noqa: E402
from eval_stage1_budget import union_nms  # noqa: E402

CONFIGS = {  # name: (weights, imgsz)
    "ms_budget_640": ("runs/stage1_ms_budget-yolo26m/weights/best.pt", 640),
    "ms_budget_960": ("runs/stage1_ms_budget-yolo26m/weights/best.pt", 960),
    "ms_budget_1280": ("runs/stage1_ms_budget-yolo26m/weights/best.pt", 1280),
    "clean_v2_m640": ("runs/clean_v2-yolo26m/weights/best.pt", 640),
    "clean_v2_1280_s": ("runs/clean_v2_1280-yolo26s/weights/best.pt", 1280),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--negs", default="datasets/eval_negatives_v3")
    ap.add_argument("--out", default="runs/report_ratio/evalneg_preds")
    ap.add_argument("--device", default="0")
    a = ap.parse_args()
    negs, out = Path(a.negs).resolve(), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(negs / "negatives.csv")))
    for split in ("val", "test"):
        paths = [negs / split / "images" / r["image"] for r in rows if r["split"] == split]
        for name, (w, s) in CONFIGS.items():
            f = out / f"{name}_{split}.json"
            if f.exists():
                continue
            print(f"{name} {split}: {len(paths)} images", flush=True)
            f.write_text(json.dumps({"weights": w, "imgsz": s, "preds": predict(w, paths, s, a.device)}))
        f = out / f"ms_budget_tta_{split}.json"
        if not f.exists():
            p640 = json.loads((out / f"ms_budget_640_{split}.json").read_text())["preds"]
            p1280 = json.loads((out / f"ms_budget_1280_{split}.json").read_text())["preds"]
            f.write_text(json.dumps({"config": "ms_budget TTA 640+1280", "preds": union_nms([p640, p1280])}))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
