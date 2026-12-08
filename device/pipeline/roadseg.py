"""Road mask from a semantic-segmentation model, and the road share of each pothole box.

The whole frame is stretched to the model input (no letterbox), so a box maps to the mask
by scaling x and y separately. The mask stays at the model's output resolution (1/8 or
1/4 of the input): road share only needs a coarse mask, and it saves CPU on the board.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from .backends import Model


class RoadSeg:
    def __init__(self, model: Model):
        self.model = model
        self.road = np.asarray(model.meta.get("road_classes", [0]))
        self.timing: dict[str, float] = {}

    def __call__(self, frame_bgr: np.ndarray) -> np.ndarray:
        """uint8 mask (1 = road) at the model's output resolution."""
        t0 = time.perf_counter()
        img = cv2.resize(frame_bgr, (self.model.w, self.model.h), interpolation=cv2.INTER_AREA)
        if self.model.color == "RGB":
            img = img[:, :, ::-1]
        t1 = time.perf_counter()
        logits = self.model.run(np.ascontiguousarray(img))[0][0]  # [C, h, w]
        t2 = time.perf_counter()
        mask = np.isin(logits.argmax(0), self.road).astype(np.uint8)
        self.timing = {"pre_ms": (t1 - t0) * 1e3, "npu_ms": (t2 - t1) * 1e3, "post_ms": (time.perf_counter() - t2) * 1e3}
        return mask


def road_share(mask: np.ndarray, boxes: np.ndarray, frame_hw: tuple[int, int]) -> np.ndarray:
    """Share of each box (x1, y1, x2, y2 in frame pixels) that lies on road, 0..1.
    Uses an integral image, so it costs the same for 1 or 300 boxes."""
    if len(boxes) == 0:
        return np.zeros(0, np.float32)
    mh, mw = mask.shape
    H, W = frame_hw
    ii = cv2.integral(mask)  # (mh+1, mw+1)
    x1 = np.clip(np.floor(boxes[:, 0] * mw / W), 0, mw - 1).astype(int)
    y1 = np.clip(np.floor(boxes[:, 1] * mh / H), 0, mh - 1).astype(int)
    x2 = np.clip(np.ceil(boxes[:, 2] * mw / W), x1 + 1, mw).astype(int)
    y2 = np.clip(np.ceil(boxes[:, 3] * mh / H), y1 + 1, mh).astype(int)
    s = ii[y2, x2] - ii[y1, x2] - ii[y2, x1] + ii[y1, x1]
    return (s / ((x2 - x1) * (y2 - y1))).astype(np.float32)
