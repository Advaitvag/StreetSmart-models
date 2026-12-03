"""CPU predictions of clean_v2 on (a) every pothole-free train/val image of the
fine-tune split and (b) a sample of 300 pothole train images per source, for the
label audit. Output: runs/data_audit/preds_audit.json {path: [[x1,y1,x2,y2,conf] normalized]}"""
import csv, json, random, torch
from pathlib import Path
from ultralytics import YOLO
torch.set_num_threads(8)
D = Path("datasets/clean_split_v3neg_1280")
rows = list(csv.DictReader(open(D / "sources.csv")))
neg, pos = [], {}
for r in rows:
    if r["split"] not in ("train", "val"):
        continue
    p = D / r["split"] / "images" / r["image"]
    lab = D / r["split"] / "labels" / (p.stem + ".txt")
    if not lab.read_text().strip():
        neg.append(str(p))
    elif r["split"] == "train":
        pos.setdefault(r["source"], []).append(str(p))
random.seed(0)
sample = [p for s in sorted(pos) for p in random.sample(pos[s], min(300, len(pos[s])))]
paths = neg + sample
print(f"pothole-free {len(neg)}, pothole sample {len(sample)}", flush=True)
m = YOLO("runs/clean_v2-yolo26m/weights/best.pt")
out = {}
for i in range(0, len(paths), 32):
    for p, r in zip(paths[i:i + 32], m.predict(paths[i:i + 32], imgsz=640, conf=0.05, iou=0.7, device=0, half=True, verbose=False)):
        out[p] = [[*map(float, xy), float(c)] for xy, c in zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist())]
    if i % 800 == 0:
        print(i, len(paths), flush=True)
json.dump(out, open("runs/data_audit/preds_audit.json", "w"))
print("AUDIT PREDS DONE", len(out), flush=True)
