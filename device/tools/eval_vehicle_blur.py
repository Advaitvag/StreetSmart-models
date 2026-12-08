#!/usr/bin/env python3
"""Would blurring whole vehicles (and people) be simpler than finding plates (and faces)?

For every saved record of a run_video.py run, takes the original (unblurred) best frame from the
video, runs a COCO detector at 384x640 (car, motorcycle, bus, truck; person) and compares with
the blur boxes the record actually got (plate YOLO11s and YuNet on the full 1080p frame):

- plates covered: share of each plate box inside the union of vehicle boxes (whole box, or only
  its lower half), split by plate width;
- faces covered: the same with person boxes;
- what more blur costs: share of the frame, of the saved crop and of the pothole box under blur,
  for the current boxes (with the 0.25 blur margin) and for the vehicle/person boxes.

Montages for checking by eye: plates no vehicle box covers, and records whose pothole box ends up
mostly under vehicle blur.

    .venv/bin/python device/tools/eval_vehicle_blur.py --video ".../Sudbury.mp4" --weights yolo26n.pt
"""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
VEHICLE = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
PERSON = 0


def grow(b, m):
    w, h = b[2] - b[0], b[3] - b[1]
    return [b[0] - m * w, b[1] - m * h, b[2] + m * w, b[3] + m * h]


def union_mask(boxes, H, W):
    m = np.zeros((H, W), bool)
    for b in boxes:
        x1, y1, x2, y2 = (int(round(v)) for v in b[:4])
        m[max(0, y1):max(0, min(H, y2)), max(0, x1):max(0, min(W, x2))] = True
    return m


def share(mask, b):
    x1, y1, x2, y2 = (int(round(v)) for v in b[:4])
    H, W = mask.shape
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    return float(mask[y1:y2, x1:x2].mean())


def tile(img, b, others, label, size=(256, 160)):
    """Crop around box b (3x its size, at least 160 px), others drawn in red, b in yellow."""
    H, W = img.shape[:2]
    cxy = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    s = max(160.0, 3 * max(b[2] - b[0], b[3] - b[1]))
    x1, y1 = int(max(0, cxy[0] - s * 0.8)), int(max(0, cxy[1] - s / 2))
    x2, y2 = int(min(W, cxy[0] + s * 0.8)), int(min(H, cxy[1] + s / 2))
    v = img.copy()
    for o in others:
        cv2.rectangle(v, (int(o[0]), int(o[1])), (int(o[2]), int(o[3])), (0, 0, 255), 2)
    cv2.rectangle(v, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 255, 255), 2)
    v = cv2.resize(v[y1:y2, x1:x2], size)
    cv2.putText(v, label, (3, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 255), 1)
    return v


def montage(tiles, cols=6, size=(256, 160)):
    if not tiles:
        return None
    rows = []
    for i in range(0, len(tiles), cols):
        r = tiles[i:i + cols]
        r += [np.zeros((size[1], size[0], 3), np.uint8)] * (cols - len(r))
        rows.append(np.concatenate(r, 1))
    return np.concatenate(rows, 0)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--run", default="runs/device/sudbury_full")
    ap.add_argument("--weights", default="yolo26n.pt", help="COCO-pretrained Ultralytics weights")
    ap.add_argument("--imgsz", type=int, default=640, help="long side; a 1080p frame letterboxes to 384x640")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--margin", type=float, default=0.25, help="blur margin of the current plate/face boxes")
    ap.add_argument("--out", default="runs/device/vehicle_blur")
    a = ap.parse_args()
    from ultralytics import YOLO

    model = YOLO(str(ROOT / a.weights))
    stem = Path(a.weights).stem
    out = ROOT / a.out / stem
    out.mkdir(parents=True, exist_ok=True)
    recs = sorted((json.load(open(f)) for f in glob.glob(str(ROOT / a.run / "records" / "*.json"))),
                  key=lambda r: r["frame"])
    cap = cv2.VideoCapture(a.video)
    plates, faces, per_rec = [], [], []
    miss_tiles, pothole_tiles = [], []
    for r in recs:
        if not r.get("blurred"):
            continue
        cap.set(cv2.CAP_PROP_POS_FRAMES, r["frame"])
        ok, f = cap.read()
        if not ok:
            continue
        H, W = f.shape[:2]
        res = model.predict(f, imgsz=a.imgsz, conf=a.conf, classes=[PERSON, *VEHICLE], verbose=False)[0]
        xyxy = res.boxes.xyxy.cpu().numpy()
        cls = res.boxes.cls.cpu().numpy().astype(int)
        veh = [b.tolist() for b, c in zip(xyxy, cls) if c in VEHICLE]
        per = [b.tolist() for b, c in zip(xyxy, cls) if c == PERSON]
        veh_low = [[b[0], b[1] + 0.5 * (b[3] - b[1]), b[2], b[3]] for b in veh]
        m_veh, m_low, m_per = union_mask(veh, H, W), union_mask(veh_low, H, W), union_mask(per, H, W)
        for p in r["blurred"]["plates"]:
            c_full, c_low = share(m_veh, p), share(m_low, p)
            plates.append({"frame": r["frame"], "score": p[4], "w": p[2] - p[0], "in_vehicle": c_full, "in_lower_half": c_low})
            if c_full < 0.8 and len(miss_tiles) < 48:
                miss_tiles.append(tile(f, p, veh, f"p {p[4]:.2f} w{p[2] - p[0]:.0f} f{r['frame']}"))
        for q in r["blurred"]["faces"]:
            faces.append({"frame": r["frame"], "score": q[4], "h": q[3] - q[1], "in_person": share(m_per, q)})
        cur = [grow(b, a.margin) for b in r["blurred"]["plates"] + r["blurred"]["faces"]]
        m_cur = union_mask(cur, H, W)
        crop = r.get("crop_xyxy")
        row = {"frame": r["frame"], "n_vehicles": len(veh), "n_persons": len(per)}
        for name, m in (("current", m_cur), ("vehicles_people", m_veh | m_per), ("vehicle_lower_half_people", m_low | m_per)):
            row[name] = {"frame": float(m.mean()), "pothole_box": share(m, r["box_xyxy"]),
                         "crop": share(m, crop) if crop else None}
        per_rec.append(row)
        if row["vehicles_people"]["pothole_box"] > 0.5 and len(pothole_tiles) < 36:
            pothole_tiles.append(tile(f, r["box_xyxy"], veh + per,
                                      f"pothole {r['best_score']:.2f} {row['vehicles_people']['pothole_box']:.0%} f{r['frame']}"))

    def frac(xs, cond):
        return f"{sum(cond(x) for x in xs)} of {len(xs)}"

    def stats(key, part):
        v = np.array([x[key][part] for x in per_rec if x[key][part] is not None])
        return {"mean": round(float(v.mean()), 4), "p90": round(float(np.percentile(v, 90)), 4),
                "records_over_50pct": int((v > 0.5).sum()), "records_over_10pct": int((v > 0.1).sum())}

    summary = {"weights": a.weights, "records": len(per_rec),
               "plates": {"all": frac(plates, lambda x: x["in_vehicle"] >= 0.8),
                          "score_ge_0.5": frac([x for x in plates if x["score"] >= 0.5], lambda x: x["in_vehicle"] >= 0.8),
                          "width_ge_30px": frac([x for x in plates if x["w"] >= 30], lambda x: x["in_vehicle"] >= 0.8),
                          "lower_half_all": frac(plates, lambda x: x["in_lower_half"] >= 0.8),
                          "lower_half_width_ge_30px": frac([x for x in plates if x["w"] >= 30], lambda x: x["in_lower_half"] >= 0.8)},
               "faces_in_person_box": frac(faces, lambda x: x["in_person"] >= 0.8),
               "blurred_share": {k: {p: stats(k, p) for p in ("frame", "crop", "pothole_box")}
                                 for k in ("current", "vehicles_people", "vehicle_lower_half_people")},
               "records_with_a_vehicle": sum(x["n_vehicles"] > 0 for x in per_rec),
               "records_with_a_person": sum(x["n_persons"] > 0 for x in per_rec)}
    (out / "summary.json").write_text(json.dumps({"summary": summary, "settings": vars(a), "plates": plates,
                                                  "faces": faces, "records": per_rec}, indent=1))
    for name, t in (("plates_not_in_vehicle.jpg", miss_tiles), ("potholes_under_vehicle_blur.jpg", pothole_tiles)):
        m = montage(t)
        if m is not None:
            cv2.imwrite(str(out / name), m, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
