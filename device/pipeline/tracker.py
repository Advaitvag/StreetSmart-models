"""One track per pothole: links the detector's boxes across sampled frames.

ByteTrack-style two-stage association, adapted to a camera moving over a flat road:

1. Predict every open track's box in the new frame with the road-plane homography from
   ``motion.RoadMotion`` (or, when that failed, constant velocity from the last two
   sightings). A track whose predicted box has left the picture (below ``bottom``, which
   is the hood line on the windshield unit) ends at once: the car has passed it.
2. Match boxes scoring >= ``start`` to tracks, greedily by buffered IoU (both boxes grown by
   ``buffer`` x their size on every side, C-BIoU style, so small fast boxes still overlap).
3. Match the remaining tracks to the low boxes (``floor`` <= score < ``start``). Low
   boxes only extend tracks, they never open one: this is what lets the detector run at a
   very low threshold without opening a track on every speck.
4. A box >= ``start`` left unmatched opens a new track. A track unmatched for more than
   ``max_misses`` sampled frames ends.

Ended tracks with at least ``min_hits`` sightings become records (``records.py``).
``flush()`` ends every track: call it at a cut, a time gap, or shutdown.

Each track keeps a reference to the frame of its best (highest-score) sighting so far, so
the record's image can be blurred and cropped when the track ends.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .motion import warp_boxes


@dataclass
class Sighting:
    frame: int
    t: float
    box: np.ndarray
    score: float
    road: float


@dataclass
class Track:
    id: int
    box: np.ndarray  # current (predicted or matched) box in the latest frame
    sightings: list[Sighting] = field(default_factory=list)
    misses: int = 0
    best: int = 0  # index into sightings
    best_frame: np.ndarray | None = None
    end_reason: str = ""

    @property
    def hits(self) -> int:
        return len(self.sightings)

    @property
    def max_score(self) -> float:
        return self.sightings[self.best].score

    @property
    def mean_score(self) -> float:
        return float(np.mean([s.score for s in self.sightings]))


def biou(a: np.ndarray, b: np.ndarray, buffer: float) -> np.ndarray:
    """Buffered IoU matrix between xyxy boxes a (N) and b (M)."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)), np.float32)

    def grow(x):
        w, h = x[:, 2] - x[:, 0], x[:, 3] - x[:, 1]
        return np.stack([x[:, 0] - buffer * w, x[:, 1] - buffer * h, x[:, 2] + buffer * w, x[:, 3] + buffer * h], 1)

    a, b = grow(a), grow(b)
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)


def greedy_match(m: np.ndarray, thr: float) -> list[tuple[int, int]]:
    pairs = []
    if m.size == 0:
        return pairs
    m = m.copy()
    while True:
        i, j = np.unravel_index(np.argmax(m), m.shape)
        if m[i, j] < thr:
            return pairs
        pairs.append((int(i), int(j)))
        m[i, :] = -1
        m[:, j] = -1


class Tracker:
    def __init__(self, start: float = 0.25, floor: float = 0.005, match: float = 0.2, buffer: float = 0.3,
                 max_misses: int = 2, min_hits: int = 2, frame_hw: tuple[int, int] = (1080, 1920),
                 bottom: float | None = None, keep_frames: bool = True):
        self.start, self.floor, self.match, self.buffer = start, floor, match, buffer
        self.max_misses, self.min_hits = max_misses, min_hits
        self.H, self.W = frame_hw
        self.bottom = bottom if bottom is not None else self.H
        self.keep_frames = keep_frames
        self.open: list[Track] = []
        self.next_id = 1
        self.last_assign: dict[int, int] = {}  # detection index -> track id, from the last step

    def _predict(self, H: np.ndarray | None) -> list[Track]:
        ended = []
        if not self.open:
            return ended
        boxes = np.stack([t.box for t in self.open])
        if H is not None:
            boxes = warp_boxes(boxes, H)
        else:  # constant velocity in centre and size, from the last two sightings
            for k, t in enumerate(self.open):
                if t.hits >= 2 and t.misses == 0:
                    a, b = t.sightings[-2], t.sightings[-1]
                    df = max(1, b.frame - a.frame)
                    boxes[k] = b.box + (b.box - a.box) / df * 1.0
        keep = []
        for t, b in zip(self.open, boxes):
            gone = b[1] >= self.bottom or b[0] >= self.W or b[2] <= 0
            if gone:
                t.end_reason = "left view"
                ended.append(t)
            else:
                t.box = b
                keep.append(t)
        self.open = keep
        return ended

    def step(self, frame_idx: int, t: float, dets: np.ndarray, H: np.ndarray | None,
             frame: np.ndarray | None = None, road: np.ndarray | None = None) -> list[Track]:
        """dets: (N, >=5) x1 y1 x2 y2 score, already >= floor (indices in ``last_assign`` refer to
        this array). Returns the tracks that ended at this step."""
        ended = self._predict(H)
        self.last_assign = {}
        dets = dets[dets[:, 4] >= self.floor] if len(dets) else dets
        road = road if road is not None else np.full(len(dets), np.nan, np.float32)
        hi = np.nonzero(dets[:, 4] >= self.start)[0] if len(dets) else np.zeros(0, int)
        lo = np.nonzero(dets[:, 4] < self.start)[0] if len(dets) else np.zeros(0, int)
        tb = np.stack([tr.box for tr in self.open]) if self.open else np.zeros((0, 4), np.float32)
        matched_t, used_d = set(), set()

        def take(ti: int, di: int) -> None:
            tr = self.open[ti]
            tr.box = dets[di, :4].astype(np.float32).copy()
            tr.misses = 0
            tr.sightings.append(Sighting(frame_idx, t, tr.box.copy(), float(dets[di, 4]), float(road[di])))
            if tr.sightings[-1].score >= tr.sightings[tr.best].score:
                tr.best = len(tr.sightings) - 1
                if self.keep_frames:
                    tr.best_frame = frame
            matched_t.add(ti)
            used_d.add(di)
            self.last_assign[di] = tr.id

        for ti, k in greedy_match(biou(tb, dets[hi, :4], self.buffer), self.match):
            take(ti, int(hi[k]))
        rest = [i for i in range(len(self.open)) if i not in matched_t]
        if rest and len(lo):
            for k, j in greedy_match(biou(tb[rest], dets[lo, :4], self.buffer), self.match):
                take(rest[k], int(lo[j]))
        keep = []
        for i, tr in enumerate(self.open):
            if i not in matched_t:
                tr.misses += 1
                if tr.misses > self.max_misses:
                    tr.end_reason = "not seen"
                    ended.append(tr)
                    continue
            keep.append(tr)
        self.open = keep
        for di in hi:
            if int(di) in used_d:
                continue
            tr = Track(self.next_id, dets[di, :4].astype(np.float32).copy())
            self.next_id += 1
            tr.sightings.append(Sighting(frame_idx, t, tr.box.copy(), float(dets[di, 4]), float(road[di])))
            tr.best_frame = frame if self.keep_frames else None
            self.open.append(tr)
            self.last_assign[int(di)] = tr.id
        return ended

    def flush(self, reason: str = "reset") -> list[Track]:
        ended = self.open
        for tr in ended:
            tr.end_reason = reason
        self.open = []
        return ended
