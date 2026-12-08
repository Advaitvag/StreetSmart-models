"""The record saved once per pothole when its track ends (software flow, sheet 2).

The best frame is blurred (faces, plates) BEFORE anything is written. Then the record JSON,
the blurred full frame and a blurred crop go to the queue directory in one step: images
first, JSON last (written to a temp name and renamed), so a power cut never leaves a JSON
that points at missing images.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np

from .tracker import Track


def crop_box(box: np.ndarray, frame_hw: tuple[int, int], margin: float = 0.6, min_side: int = 192) -> tuple[int, int, int, int]:
    H, W = frame_hw
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    w = max((x2 - x1) * (1 + 2 * margin), min_side)
    h = max((y2 - y1) * (1 + 2 * margin), min_side * 0.75)
    a, b = int(max(0, cx - w / 2)), int(max(0, cy - h / 2))
    c, d = int(min(W, cx + w / 2)), int(min(H, cy + h / 2))
    return a, b, c, d


def build_record(tr: Track, *, model_version: str, fps: float, video: str | None, gps: dict | None = None) -> dict:
    best = tr.sightings[tr.best]
    return {
        "track_id": tr.id,
        "time_s": round(best.t, 3),
        "frame": best.frame,
        "first_frame": tr.sightings[0].frame,
        "last_frame": tr.sightings[-1].frame,
        "frames_seen": tr.hits,
        "best_score": round(best.score, 4),
        "mean_score": round(tr.mean_score, 4),
        "box_xyxy": [round(float(v), 1) for v in best.box],
        "road_share_best": None if np.isnan(best.road) else round(best.road, 3),
        "road_share_mean": None if all(np.isnan(s.road) for s in tr.sightings)
        else round(float(np.nanmean([s.road for s in tr.sightings])), 3),
        "end_reason": tr.end_reason,
        "model_version": model_version,
        "video": video,
        "clip_s": [round(max(0.0, best.t - 5), 2), round(best.t + 5, 2)],
        "gps": gps,  # on the board: position pushed ahead to the pothole, speed, heading, fix
    }


def save_record(out_dir: Path, rec: dict, blurred_frame: np.ndarray | None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"rec_{rec['track_id']:06d}"
    if blurred_frame is not None:
        H, W = blurred_frame.shape[:2]
        a, b, c, d = crop_box(np.array(rec["box_xyxy"]), (H, W))
        cv2.imwrite(str(out_dir / f"{stem}_crop.jpg"), blurred_frame[b:d, a:c], [cv2.IMWRITE_JPEG_QUALITY, 90])
        cv2.imwrite(str(out_dir / f"{stem}_frame.jpg"), blurred_frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        rec = dict(rec, crop_xyxy=[a, b, c, d], images=[f"{stem}_crop.jpg", f"{stem}_frame.jpg"])
    else:
        rec = dict(rec, images=[])
    tmp = out_dir / f".{stem}.json.tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, out_dir / f"{stem}.json")
