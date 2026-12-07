"""Helpers for the Design 1 software-flow sheets. Reuses the wiring sheets' plain style (../wiring_diagram/common.py)."""
import math
import re
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wiring_diagram"))
from common import INK, GREY, LIGHT, esc, nb, text, lines, rect, wire, dot, group, label, para, page, pbox  # noqa: E402,F401

P = "../wiring_diagram/photos/"

F = {
    "frame": "#1F5FBF",  # video frames
    "gps": "#2E7D32",    # GPS position, speed and time
    "rec": "#D9822B",    # detections, records and logs
    "ctl": "#C62828",    # control: button, heat, LED
    "net": "#6B6B6B",    # upload over Wi-Fi
    "seq": INK,          # next step
}

FLEGEND = [("seq", "Next step"), ("frame", "Video frames"), ("gps", "GPS position, speed and time"),
           ("rec", "Detections, records and logs"), ("ctl", "Control: button, heat, LED"),
           ("net", "Upload over Wi-Fi")]


def nbx(s):
    """common.nb plus the units these sheets use (2 s, 3 mph, 5 fps, 1 min, 2 h, 640 px...)."""
    s = nb(s)
    s = re.sub(r"(\d) (s|h|min|mph|fps|px|ms|Mbps|TOPS)(?![\w])", "\\1&nbsp;\\2", s)
    return re.sub(r"\b(limit|core|row|sheet|pin|Core|Limit) (\d)", "\\1&nbsp;\\2", s)


def col(k):
    return F.get(k, k)


def flegend(x, y):
    out = []
    for i, (k, lab) in enumerate(FLEGEND):
        yy = y + i * 38
        out.append(arrow([(x, yy), (x + 70, yy)], k, head=14))
        out.append(text(x + 90, yy + 8, lab, 22))
    return "".join(out)


def _head(p0, p1, color, head):
    (x1, y1), (x2, y2) = p0, p1
    L = math.hypot(x2 - x1, y2 - y1) or 1
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    bx, by = x2 - ux * head, y2 - uy * head
    px, py = -uy, ux
    hw = head * 0.55
    tri = (f'<polygon points="{x2:.1f},{y2:.1f} {bx + px * hw:.1f},{by + py * hw:.1f} '
           f'{bx - px * hw:.1f},{by - py * hw:.1f}" fill="{color}"/>')
    return tri, (bx, by)


def arrow(pts, color, width=4, dash=None, head=18, both=False):
    """Square-cornered line ending in a filled arrowhead (both=True: a head at each end)."""
    c = col(color)
    pts = list(pts)
    tri, end = _head(pts[-2], pts[-1], c, head)
    body = pts[:-1] + [end]
    out = tri
    if both:
        tri2, start = _head(pts[1], pts[0], c, head)
        body = [start] + body[1:]
        out += tri2
    return wire(body, c, width, dash) + out


def hop_v(x, y1, y2, hops, color, width=4, r=11, head=18):
    """Vertical arrow from y1 to y2 that hops over horizontal lines at the given y values."""
    c = col(color)
    up = y2 < y1
    d = f"M{x:.1f},{y1:.1f}"
    for y in sorted(hops, reverse=up):
        a, b = (y + r, y - r) if up else (y - r, y + r)
        d += f" L{x:.1f},{a:.1f} A{r},{r} 0 0 {0 if up else 1} {x:.1f},{b:.1f}"
    yh = y2 + head if up else y2 - head
    d += f" L{x:.1f},{yh:.1f}"
    tri, _ = _head((x, y1), (x, y2), c, head)
    return f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{width}"/>' + tri


def box(x, y, w, h, title, note="", dashed=False, size=19, tsize=23):
    """A step: bold title, then plain text. dashed=True: not on the unit, or not decided."""
    st = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px;padding:12px 14px"
    if dashed:
        st += ";border-style:dashed;border-color:#8A8A8A"
    t = f'<div style="font-size:{tsize}px;font-weight:700;line-height:1.15">{esc(title)}</div>' if title else ""
    n = (f'<div style="font-size:{size}px;line-height:1.34;margin-top:{6 if title else 0}px">{nbx(note)}</div>'
         if note else "")
    return f'<div class="bx" style="{st}">{t}{n}</div>'


def diamond(cx, cy, w, h, s, size=19):
    """Decision: SVG outline plus wrapped HTML text in the middle. Returns (svg, html)."""
    pts = f"{cx:.1f},{cy - h / 2:.1f} {cx + w / 2:.1f},{cy:.1f} {cx:.1f},{cy + h / 2:.1f} {cx - w / 2:.1f},{cy:.1f}"
    svg = f'<polygon points="{pts}" fill="#fff" stroke="#3A3A3A" stroke-width="2"/>'
    tw = w * 0.6
    html = (f'<div class="abs" style="left:{cx - tw / 2:.1f}px;top:{cy:.1f}px;width:{tw:.1f}px;'
            f'transform:translateY(-50%);text-align:center;font-size:{size}px;font-weight:700;'
            f'line-height:1.22;z-index:5">{nbx(esc(s))}</div>')
    return svg, html


def note(x, y, w, s, size=18, align="left", color=INK):
    """Wrapped plain text, top-left at (x, y)."""
    return (f'<div class="abs" style="left:{x:.1f}px;top:{y:.1f}px;width:{w:.1f}px;font-size:{size}px;'
            f'line-height:1.3;text-align:{align};color:{color};z-index:5">{nbx(esc(s))}</div>')


def hwbox(x, y, w, h, num, title, sub, img=None, imgw=130, dashed=False, extra=""):
    """A hardware part at the start of a row: photo left, '<number>  <name>' and a short line right."""
    ph = (f'<div class="ph" style="height:{h - 28}px;width:{imgw}px;flex:none"><img src="{P + img}"></div>'
          if img else "")
    head = f'{esc(num)}&nbsp;&nbsp;{esc(title)}' if num else esc(title)
    txt = (f'<div class="t" style="font-size:22px">{head}</div>'
           + (f'<div class="s" style="font-size:18px">{nbx(esc(sub))}</div>' if sub else "")
           + (f'<div style="font-size:18px;line-height:1.3;margin-top:6px">{nbx(esc(extra))}</div>' if extra else ""))
    st = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px;gap:12px"
    if dashed:
        st += ";border-style:dashed;border-color:#8A8A8A"
    return f'<div class="bx h" style="{st}">{ph}<div style="flex:1;min-width:0">{txt}</div></div>'
