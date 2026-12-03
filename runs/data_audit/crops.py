"""Zoomed crops around the highest-confidence predicted box of each image, with
label boxes (green) and predicted boxes (red) drawn.

    python crops.py out.jpg cols tile preds.json key n [skip]
key = list name in audit_lists.json (e.g. "neg BharatPotHole empty"); takes the top n.
"""
import json, sys
from pathlib import Path
import cv2
import numpy as np

out, cols, tile, pj, key, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5], int(sys.argv[6])
skip = int(sys.argv[7]) if len(sys.argv) > 7 else 0
P = json.load(open(pj))
L = json.load(open(Path(pj).parent / "audit_lists.json"))[key][skip:skip + n]
tiles = []
for conf, p in L:
    im = cv2.imread(p)
    h, w = im.shape[:2]
    lab = Path(p).parent.parent / "labels" / (Path(p).stem + ".txt")
    for line in lab.read_text().splitlines():
        v = line.split()
        if len(v) == 5:
            _, cx, cy, bw, bh = map(float, v)
            cv2.rectangle(im, (int((cx - bw / 2) * w), int((cy - bh / 2) * h)), (int((cx + bw / 2) * w), int((cy + bh / 2) * h)), (0, 255, 0), 2)
    d = sorted(P[p], key=lambda b: -b[4])
    x1, y1, x2, y2, c = d[0]
    for b in d:
        if b[4] >= 0.3:
            cv2.rectangle(im, (int(b[0] * w), int(b[1] * h)), (int(b[2] * w), int(b[3] * h)), (0, 0, 255), 2)
    cx, cy = (x1 + x2) / 2 * w, (y1 + y2) / 2 * h
    side = max(160, 2.5 * max((x2 - x1) * w, (y2 - y1) * h))
    a, b_ = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
    crop = im[b_:int(min(h, cy + side / 2)), a:int(min(w, cx + side / 2))]
    crop = cv2.resize(crop, (tile, tile))
    bar = np.full((20, tile, 3), 255, np.uint8)
    cv2.putText(bar, f"{c:.2f} {Path(p).stem[:30]}", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1)
    tiles.append(np.vstack([bar, crop]))
while len(tiles) % cols:
    tiles.append(np.full_like(tiles[0], 255))
grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
cv2.imwrite(out, grid, [cv2.IMWRITE_JPEG_QUALITY, 88])
print(out, grid.shape)
