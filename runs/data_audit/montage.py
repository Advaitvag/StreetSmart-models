"""Tile images with their label boxes (green) and optional predicted boxes (red, with conf).

    python montage.py out.jpg cols tile_w item [item ...]
    item = image_path[|caption]   (labels are looked up at .../labels/<stem>.txt)
Predicted boxes: set PREDS=path.json (normalized xyxy+conf per image path) and PRED_MIN=0.3.
"""
import json, os, sys
from pathlib import Path
import cv2
import numpy as np

out, cols, tw = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
items = sys.argv[4:]
preds = json.load(open(os.environ["PREDS"])) if os.environ.get("PREDS") else {}
pmin = float(os.environ.get("PRED_MIN", "0.3"))
tiles = []
for it in items:
    path, _, cap = it.partition("|")
    im = cv2.imread(path)
    if im is None:
        continue
    h, w = im.shape[:2]
    lab = Path(path).parent.parent / "labels" / (Path(path).stem + ".txt")
    t = max(2, round(w / 500))
    if lab.exists():
        for line in lab.read_text().splitlines():
            v = line.split()
            if len(v) == 5:
                _, cx, cy, bw, bh = map(float, v)
                cv2.rectangle(im, (int((cx - bw / 2) * w), int((cy - bh / 2) * h)),
                              (int((cx + bw / 2) * w), int((cy + bh / 2) * h)), (0, 255, 0), t)
    for x1, y1, x2, y2, c in preds.get(path, []):
        if c >= pmin:
            cv2.rectangle(im, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), (0, 0, 255), t)
            cv2.putText(im, f"{c:.2f}", (int(x1 * w), max(15, int(y1 * h) - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                        w / 1000, (0, 0, 255), t)
    s = tw / w
    im = cv2.resize(im, (tw, int(h * s)))
    bar = np.full((22, tw, 3), 255, np.uint8)
    cv2.putText(bar, (cap or Path(path).name)[:70], (3, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
    tiles.append(np.vstack([bar, im]))
th = max(t.shape[0] for t in tiles)
tiles = [np.vstack([t, np.full((th - t.shape[0], tw, 3), 255, np.uint8)]) for t in tiles]
while len(tiles) % cols:
    tiles.append(np.full((th, tw, 3), 255, np.uint8))
grid = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
cv2.imwrite(out, grid, [cv2.IMWRITE_JPEG_QUALITY, 85])
print(out, grid.shape)
