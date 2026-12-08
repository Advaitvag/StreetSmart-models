"""Shared helpers for the PC-side tools."""

from __future__ import annotations

import numpy as np

# First frame of each new shot in "Take a pothole tour of Greater Sudbury.mp4" (1920x1080,
# 29.97 fps, 12,784 frames), checked by eye on frame strips: title card -> first clip (216),
# 17 cuts between clips, logo card at the end (12634; frames ~12554-12633 fade to black).
SUDBURY_CUTS = [216, 365, 540, 855, 1412, 2614, 3086, 3737, 4175, 4601, 5163, 6188, 6829, 7346, 7759, 8476,
                9417, 10417, 12634]


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)
