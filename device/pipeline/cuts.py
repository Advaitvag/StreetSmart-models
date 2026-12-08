"""End all tracks when the picture jumps.

Edited test videos (the Sudbury tour) have hard cuts between clips. On the board there are
no cuts, but the same reset is needed when frames stop coming: the moving gate closed
(parked), the heat limit paused detection, or the camera reconnected. So the tracker is
reset when either

* ``CutDetector.update`` flags a hard cut: the mean absolute difference of two 96x54 grey
  thumbnails jumps above ``min_mad`` AND above ``ratio`` x the median of the previous
  ``window`` differences (a camera that moves fast has large differences every frame, so
  the jump has to stand out from its own recent past), or
* more than ``max_gap_s`` seconds passed since the last processed frame.

It costs about 0.1 ms per frame, so it runs on every camera frame, not only the sampled ones.
Settings were checked on the Sudbury video against cuts verified by eye (see
StreetSmart_docs/Code/Device_ML_Pipeline.md).
"""

from __future__ import annotations

from collections import deque

import cv2
import numpy as np


class CutDetector:
    def __init__(self, ratio: float = 5.0, min_mad: float = 15.0, window: int = 10):
        self.ratio, self.min_mad = ratio, min_mad
        self.hist: deque[float] = deque(maxlen=window)
        self.prev: np.ndarray | None = None

    def update(self, frame_bgr: np.ndarray) -> bool:
        g = cv2.cvtColor(cv2.resize(frame_bgr, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        g = g.astype(np.float32)
        cut = False
        if self.prev is not None:
            mad = float(np.abs(g - self.prev).mean())
            if len(self.hist) >= 3:
                cut = mad > self.min_mad and mad > self.ratio * (float(np.median(self.hist)) + 1e-3)
            self.hist.append(mad)
            if cut:  # start the new shot with a clean history
                self.hist.clear()
        self.prev = g
        return cut
