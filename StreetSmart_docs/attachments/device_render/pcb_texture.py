"""Procedural PCB artwork for the Orange Pi board: copper traces and pours under the solder mask, vias and white
silkscreen marks. Not the real layout, just enough detail that the board reads as a board between the modelled parts.

make_pcb_image(...) returns a Blender image whose channels are masks, 0..1:
  R  copper under the mask (traces, pours, via rings), which shows as lighter mask and a slight bump
  G  silkscreen (outlines, reference marks)
  B  bare metal (via centres and test pads)
The image is laid out like the board seen from above: u along the board's length, v down from its top edge.
"""
import math
import random

import numpy as np


class Canvas:
    def __init__(self, w_mm, h_mm, ppm):
        self.ppm = ppm
        self.w, self.h = int(round(w_mm * ppm)), int(round(h_mm * ppm))
        self.ch = np.zeros((3, self.h, self.w), dtype=np.float32)

    def _window(self, x0, y0, x1, y1):
        p = self.ppm
        i0, i1 = max(int(math.floor(y0 * p)) - 1, 0), min(int(math.ceil(y1 * p)) + 1, self.h)
        j0, j1 = max(int(math.floor(x0 * p)) - 1, 0), min(int(math.ceil(x1 * p)) + 1, self.w)
        if i0 >= i1 or j0 >= j1:
            return None
        ys = (np.arange(i0, i1, dtype=np.float32) + 0.5) / p
        xs = (np.arange(j0, j1, dtype=np.float32) + 0.5) / p
        return i0, i1, j0, j1, xs[None, :], ys[:, None]

    def _put(self, c, win, cov, value):
        i0, i1, j0, j1 = win[:4]
        region = self.ch[c, i0:i1, j0:j1]
        np.maximum(region, cov * value, out=region)

    def segment(self, c, a, b, width, value=1.0):
        r = width / 2
        win = self._window(min(a[0], b[0]) - r, min(a[1], b[1]) - r, max(a[0], b[0]) + r, max(a[1], b[1]) + r)
        if win is None:
            return
        _, _, _, _, X, Y = win
        dx, dy = b[0] - a[0], b[1] - a[1]
        ll = dx * dx + dy * dy
        t = np.clip(((X - a[0]) * dx + (Y - a[1]) * dy) / ll, 0, 1) if ll > 0 else 0
        d = np.hypot(X - (a[0] + t * dx), Y - (a[1] + t * dy))
        cov = np.clip((r - d) * self.ppm + 0.5, 0, 1)   # one-pixel antialiased edge
        self._put(c, win, cov, value)

    def disc(self, c, centre, r, value=1.0, inner=0.0):
        win = self._window(centre[0] - r, centre[1] - r, centre[0] + r, centre[1] + r)
        if win is None:
            return
        _, _, _, _, X, Y = win
        d = np.hypot(X - centre[0], Y - centre[1])
        cov = np.clip((r - d) * self.ppm + 0.5, 0, 1)
        if inner > 0:
            cov = cov * np.clip((d - inner) * self.ppm + 0.5, 0, 1)
        self._put(c, win, cov, value)

    def rect(self, c, x0, y0, x1, y1, value=1.0):
        win = self._window(x0, y0, x1, y1)
        if win is None:
            return
        _, _, _, _, X, Y = win
        cov = (np.clip((X - x0) * self.ppm + 0.5, 0, 1) * np.clip((x1 - X) * self.ppm + 0.5, 0, 1)
               * np.clip((Y - y0) * self.ppm + 0.5, 0, 1) * np.clip((y1 - Y) * self.ppm + 0.5, 0, 1))
        self._put(c, win, cov, value)

    def outline(self, c, x0, y0, x1, y1, width, value=1.0):
        for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            self.segment(c, a, b, width, value)


DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def route(cv, rnd, start, w_mm, h_mm, width, turns, step):
    """A trace from `start` that runs straight and turns by 45 degrees, the way routed boards look."""
    x, y = start
    d = rnd.randrange(8)
    pts = [(x, y)]
    for _ in range(turns):
        dx, dy = DIRS[d]
        n = math.hypot(dx, dy)
        length = rnd.uniform(*step)
        nx, ny = x + dx / n * length, y + dy / n * length
        nx, ny = min(max(nx, 1.2), w_mm - 1.2), min(max(ny, 1.2), h_mm - 1.2)
        pts.append((nx, ny))
        x, y = nx, ny
        d = (d + rnd.choice((-1, 1))) % 8
    for a, b in zip(pts, pts[1:]):
        cv.segment(0, a, b, width)
    return pts


def make_pcb_image(bpy, name, w_mm, h_mm, ppm=24, seed=11, keepout=()):
    """Draw the artwork and return a packed, non-colour Blender image. `keepout` lists (x0, y0, x1, y1) boxes in
    board mm (v measured down) where no silkscreen goes (big parts cover them anyway)."""
    rnd = random.Random(seed)
    cv = Canvas(w_mm, h_mm, ppm)

    # copper pours: large faint areas (ground and power planes seen through the mask)
    for _ in range(7):
        x0, y0 = rnd.uniform(0, w_mm * 0.8), rnd.uniform(0, h_mm * 0.8)
        cv.rect(0, x0, y0, x0 + rnd.uniform(8, 22), y0 + rnd.uniform(5, 14), 0.38)

    # buses: groups of parallel traces, the most recognisable pattern on a dense board
    for _ in range(26):
        n, pitch, width = rnd.randint(4, 10), rnd.uniform(0.32, 0.5), rnd.uniform(0.12, 0.16)
        x, y = rnd.uniform(3, w_mm - 3), rnd.uniform(3, h_mm - 3)
        d = rnd.choice((0, 2, 4, 6))
        dx, dy = DIRS[d]
        px, py = -dy, dx
        length1, length2 = rnd.uniform(3, 14), rnd.uniform(2, 9)
        turn = rnd.choice((-1, 1))
        dx2, dy2 = DIRS[(d + turn) % 8]
        n2 = math.hypot(dx2, dy2)
        for k in range(n):
            ox, oy = x + px * k * pitch, y + py * k * pitch
            a = (ox, oy)
            b = (ox + dx * (length1 + k * pitch * 0.42 * turn), oy + dy * (length1 + k * pitch * 0.42 * turn))
            c = (b[0] + dx2 / n2 * length2, b[1] + dy2 / n2 * length2)
            cv.segment(0, a, b, width)
            cv.segment(0, b, c, width)

    # single routed traces, with vias at their ends
    vias = []
    for _ in range(170):
        width = rnd.choice((0.13, 0.15, 0.18, 0.25, 0.4))
        pts = route(cv, rnd, (rnd.uniform(2, w_mm - 2), rnd.uniform(2, h_mm - 2)), w_mm, h_mm, width,
                    rnd.randint(1, 4), (1.0, 9.0))
        if rnd.random() < 0.6:
            vias.append(pts[-1])
        if rnd.random() < 0.3:
            vias.append(pts[0])
    for _ in range(140):
        vias.append((rnd.uniform(1.5, w_mm - 1.5), rnd.uniform(1.5, h_mm - 1.5)))
    for v in vias:
        cv.disc(0, v, 0.32)
        cv.disc(2, v, 0.14, 0.7)

    # silkscreen: part outlines and reference marks, kept off the big parts
    def clear(x0, y0, x1, y1):
        return all(x1 < k[0] or x0 > k[2] or y1 < k[1] or y0 > k[3] for k in keepout)

    placed = 0
    for _ in range(400):
        if placed >= 36:
            break
        w, h = rnd.uniform(1.2, 6.0), rnd.uniform(1.0, 4.0)
        x0, y0 = rnd.uniform(1.5, w_mm - w - 1.5), rnd.uniform(1.5, h_mm - h - 1.5)
        if not clear(x0 - 1.5, y0 - 1.5, x0 + w + 1.5, y0 + h + 1.5):
            continue
        cv.outline(1, x0, y0, x0 + w, y0 + h, 0.13)
        # a reference designator: a short run of character-sized marks beside the outline
        tx, ty = x0, y0 - 1.1 if y0 > 3 else y0 + h + 0.4
        for k in range(rnd.randint(2, 4)):
            cx = tx + k * 0.62
            cv.segment(1, (cx, ty), (cx, ty + 0.7), 0.11)
            if rnd.random() < 0.6:
                cv.segment(1, (cx, ty), (cx + 0.38, ty), 0.11)
            if rnd.random() < 0.5:
                cv.segment(1, (cx, ty + 0.7), (cx + 0.38, ty + 0.7), 0.11)
            if rnd.random() < 0.4:
                cv.segment(1, (cx + 0.38, ty), (cx + 0.38, ty + 0.7), 0.11)
        placed += 1
    # test pads (bare tinned metal)
    for _ in range(40):
        cv.disc(2, (rnd.uniform(2, w_mm - 2), rnd.uniform(2, h_mm - 2)), 0.45, 1.0)

    # Blender images start at the bottom row; the canvas starts at the board's top edge
    rgba = np.ones((cv.h, cv.w, 4), dtype=np.float32)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = cv.ch[0], cv.ch[1], cv.ch[2]
    rgba = rgba[::-1]
    img = bpy.data.images.new(name, cv.w, cv.h, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.ravel())
    img.pack()
    return img
