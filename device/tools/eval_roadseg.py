#!/usr/bin/env python3
"""Score road-segmentation candidates on the comma10k sample (datasets/comma10k_val150, MIT)
and draw them on test-video frames. Run with the project ``.venv``.

Ground truth road = comma10k "road" (#402020) + "lane markings" (#ff0000), which is what
Cityscapes calls road. The car's own hood ("my car", #cc00ff) is reported separately:
the windshield camera sees the hood, and road share is wrong if the hood counts as road.

    .venv/bin/python device/tools/eval_roadseg.py --models runs/device/models/roadseg_*.onnx \
        --video ".../Take a pothole tour of Greater Sudbury.mp4"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.backends import Model  # noqa: E402
from pipeline.roadseg import RoadSeg  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ROAD = [(64, 32, 32), (255, 0, 0)]  # RGB
MYCAR = (204, 0, 255)


class SimOutputs:
    """Stands in for a Model: returns the saved simulator outputs for each comma10k image in turn."""

    def __init__(self, model, npz, image_paths):
        self.__dict__.update({k: getattr(model, k) for k in ("meta", "h", "w", "color")})
        z = np.load(npz, allow_pickle=True)
        names = [Path(str(p)).name for p in z["paths"]]
        assert names == [Path(p).name for p in image_paths], "simulator list order != comma10k pairs"
        self.z, self.i, self.last_ms = z, 0, float("nan")

    def run(self, img):
        out = [self.z[f"{self.i}_0"]]
        self.i += 1
        return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--data", default="datasets/comma10k_val150")
    ap.add_argument("--video", default=None)
    ap.add_argument("--video-frames", nargs="*", type=int, default=[1500, 3300, 4400, 5900, 7000, 8200, 9800, 11500])
    ap.add_argument("--out", default="runs/device/roadseg")
    ap.add_argument("--sim", nargs="*", default=None,
                    help="one npz per model from to_rknn.py --sim on the comma10k list (scores the RKNN simulator "
                         "outputs instead of running the ONNX; the list must be the sorted comma10k images)")
    ap.add_argument("--report-name", default="comma10k_val150.json")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    data = ROOT / a.data
    pairs = sorted((data / "imgs").glob("*.png"))
    gts = []
    for p in pairs:
        m = cv2.imread(str(data / "masks" / p.name), cv2.IMREAD_COLOR)[:, :, ::-1]
        road = np.zeros(m.shape[:2], bool)
        for c in ROAD:
            road |= np.all(m == c, -1)
        gts.append((road, np.all(m == MYCAR, -1)))
    frames = []
    if a.video:
        cap = cv2.VideoCapture(a.video)
        for fi in a.video_frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, fi)
            ok, f = cap.read()
            if ok:
                frames.append(f)
    report = {}
    rows = []
    for mi, mp in enumerate(a.models):
        seg = RoadSeg(Model(mp))
        name = Path(mp).stem
        if a.sim:
            seg.model = SimOutputs(seg.model, ROOT / a.sim[mi], pairs)
            name += "_" + Path(a.sim[mi]).stem.replace(".sim", "")
        inter = union = tp = fp = fn = hood_road = hood = 0
        inter_nh = union_nh = 0
        per_img, ms = [], []
        for p, (g, car) in zip(pairs, gts):
            img = cv2.imread(str(p), cv2.IMREAD_COLOR)
            m = seg(img)
            ms.append(seg.timing["npu_ms"])
            pm = cv2.resize(m, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
            i_, u_ = (pm & g).sum(), (pm | g).sum()
            inter += i_; union += u_
            tp += i_; fp += (pm & ~g).sum(); fn += (~pm & g).sum()
            hood_road += (pm & car).sum(); hood += car.sum()
            keep = ~car  # as if a static hood mask from the install calibration were applied
            inter_nh += (pm & g & keep).sum(); union_nh += ((pm | g) & keep).sum()
            per_img.append(i_ / max(u_, 1))
        report[name] = {"images": len(pairs), "road_iou": round(inter / union, 4),
                        "road_iou_hood_excluded": round(inter_nh / union_nh, 4),
                        "road_precision": round(tp / (tp + fp), 4), "road_recall": round(tp / (tp + fn), 4),
                        "per_image_iou_median": round(float(np.median(per_img)), 4),
                        "per_image_iou_p10": round(float(np.percentile(per_img, 10)), 4),
                        "hood_pixels_called_road": round(hood_road / max(hood, 1), 4),
                        "pc_cpu_ms_median": round(float(np.median(ms)), 1),
                        "licence": seg.model.meta.get("licence")}
        print(name, json.dumps(report[name]))
        row = []
        for f in (frames if not a.sim else []):
            m = seg(f)
            mm = cv2.resize(m, (f.shape[1], f.shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
            v = f.copy()
            v[mm] = (0.55 * v[mm] + 0.45 * np.array([0, 200, 0])).astype(np.uint8)
            v = cv2.resize(v, (384, 216))
            cv2.putText(v, name.replace("roadseg_", ""), (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
            row.append(v)
        if row:
            rows.append(np.concatenate(row, 1))
    (out / a.report_name).write_text(json.dumps(report, indent=2))
    if rows:
        cv2.imwrite(str(out / "video_overlays.jpg"), np.concatenate(rows, 0), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
