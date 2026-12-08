"""Where does a pothole move between two sampled frames?

Potholes lie on the road, and the image of a plane in two views is related by a
homography. So one 3x3 matrix H maps every road point of the previous sampled frame to
the current one, however fast the car goes, and the tracker can predict where each open
track's box has moved before matching it. Without this, at 5 fps a pothole 10 m ahead
moves tens of pixels and grows ~1.5x between samples, and plain IoU matching fails.

``RoadMotion`` estimates H from the images: corners on the road (inside the road mask
when there is one, else the lower half of the frame) are followed with pyramidal
Lucas-Kanade on 480x270 grey frames, and RANSAC fits H. On the board, H can also be built
from the GPS speed and heading and the lens calibration (camera height and tilt); the
image estimate needs no calibration and is what the Sudbury tests use.
"""

from __future__ import annotations

import time

import cv2
import numpy as np


def warp_boxes(boxes: np.ndarray, H: np.ndarray) -> np.ndarray:
    """Map xyxy boxes with homography H; returns the axis-aligned box around the 4 warped corners."""
    if len(boxes) == 0:
        return boxes.copy()
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    pts = np.stack([np.stack([x1, y1], 1), np.stack([x2, y1], 1), np.stack([x2, y2], 1), np.stack([x1, y2], 1)], 1)
    p = cv2.perspectiveTransform(pts.reshape(-1, 1, 2).astype(np.float64), H).reshape(-1, 4, 2)
    return np.concatenate([p.min(1), p.max(1)], 1).astype(np.float32)


class RoadMotion:
    def __init__(self, width: int = 480, max_corners: int = 300, min_inliers: int = 25, quality: float = 0.01,
                 ransac_px: float = 2.0, win: int = 21, top: float = 0.5):
        """``quality``: goodFeaturesToTrack quality level (asphalt has weak corners, so low values
        find more). ``ransac_px``: inlier distance at ``width``. ``win``: LK window. ``top``: without a
        road mask, use the frame below this fraction of its height."""
        self.width = width
        self.max_corners = max_corners
        self.min_inliers = min_inliers
        self.quality, self.ransac_px, self.win, self.top = quality, ransac_px, win, top
        self.prev: np.ndarray | None = None
        self.prev_mask: np.ndarray | None = None
        self.scale = 1.0
        self.last: dict = {}

    def reset(self) -> None:
        self.prev = None

    def update(self, frame_bgr: np.ndarray, road_mask: np.ndarray | None = None) -> np.ndarray | None:
        """Homography from the previous call's frame to this one, in full-frame pixels, or None."""
        t0 = time.perf_counter()
        H0, W0 = frame_bgr.shape[:2]
        self.scale = self.width / W0
        sh = int(round(H0 * self.scale))
        g = cv2.cvtColor(cv2.resize(frame_bgr, (self.width, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        if road_mask is not None:
            m = cv2.resize(road_mask, (self.width, sh), interpolation=cv2.INTER_NEAREST)
            m = cv2.erode(m, np.ones((5, 5), np.uint8))
        else:
            m = np.zeros((sh, self.width), np.uint8)
            m[int(sh * self.top):] = 1
        H = None
        info = {"ok": False}
        if self.prev is not None:
            pts = cv2.goodFeaturesToTrack(self.prev, self.max_corners, self.quality, 6, mask=self.prev_mask * 255)
            if pts is not None and len(pts) >= self.min_inliers:
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(self.prev, g, pts, None, winSize=(self.win, self.win), maxLevel=4)
                ok = st.ravel() == 1
                if ok.sum() >= self.min_inliers:
                    Hs, inl = cv2.findHomography(pts[ok], nxt[ok], cv2.RANSAC, self.ransac_px)
                    n_in = int(inl.sum()) if inl is not None else 0
                    info = {"ok": False, "tracked": int(ok.sum()), "inliers": n_in}
                    if Hs is not None and n_in >= self.min_inliers:
                        S = np.diag([self.scale, self.scale, 1.0])
                        H = np.linalg.inv(S) @ Hs @ S
                        H /= H[2, 2]
                        info["ok"] = True
        self.prev, self.prev_mask = g, m
        info["ms"] = (time.perf_counter() - t0) * 1e3
        self.last = info
        return H


class ChainedMotion:
    """Road homography between two processed (5 fps) frames, built from small steps.

    Between two samples 0.2 s apart, asphalt moves too far and looks too uniform for LK to
    follow, and the direct estimate barely beats assuming no motion (tools/eval_motion.py on
    Sudbury). Following the road over the camera frames in between, and multiplying the
    step homographies, works far better. Call ``step(frame)`` on every camera frame (it only
    does work every ``stride`` frames) and ``take()`` on each processed frame. A failed step
    counts as no motion. ``reset()`` at a cut or a time gap; ``take()`` then returns None until
    a full interval has been followed again. ``stride`` must divide the processing stride so the
    processed frames are always steps.
    """

    def __init__(self, stride: int = 1, **kw):
        self.stride = stride
        self.est = RoadMotion(**kw)
        self.acc: np.ndarray | None = None
        self.steps = 0
        self.ok_steps = 0
        self.ms: list[float] = []

    def reset(self) -> None:
        self.est.reset()
        self.acc = None

    def step(self, frame_bgr: np.ndarray, frame_idx: int) -> None:
        if frame_idx % self.stride:
            return
        first = self.est.prev is None
        H = self.est.update(frame_bgr)
        self.ms.append(self.est.last["ms"])
        if first:
            return
        self.steps += 1
        self.ok_steps += int(H is not None)
        if self.acc is not None:
            self.acc = (H if H is not None else np.eye(3)) @ self.acc

    def take(self) -> np.ndarray | None:
        """H from the previous ``take()`` to now (None after a reset), and start a new interval."""
        H, self.acc = self.acc, np.eye(3)
        return H
