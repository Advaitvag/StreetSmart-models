#!/usr/bin/env python3
"""Build animation of the add-on board (16): the female header soldered under the perfboard strip, the strip plugged
onto the Orange Pi, then the LED circuit (R1, R2, Q1) and the button's four wires. An illustration, not to scale:
the hole positions are one workable layout, not a fixed one. Pins follow wiring sheet 2.

Usage: python3 make_video.py <frames_dir> <out.mp4>     (needs rsvg-convert and ffmpeg)
"""
import html
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

W, H, FPS = 1920, 1080, 24
INK, GREY = "#1A1A1A", "#6B6B6B"
BOARD, BOARD_EDGE = "#2F7D3A", "#1E5A27"
PAD, HOLE = "#C9A15A", "#163A1C"
SOLDER, SOLDER_EDGE = "#C9CED3", "#7E858C"
PI_BLUE, GOLD = "#23508F", "#D2A637"
RES_BODY, RES_EDGE = "#86B6E8", "#4A7BAF"
WIRE = {"red": "#D32F2F", "black": "#2B2B2B", "blue": "#1F5FBF", "yellow": "#E8B90C"}


def esc(s):
    return html.escape(str(s), quote=False)


def text(x, y, s, size=22, weight=400, anchor="start", color=INK):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" '
            f'fill="{color}">{esc(s)}</text>')


def g(op, inner):
    return f'<g opacity="{op:.3f}">{inner}</g>' if op < 0.999 else f"<g>{inner}</g>"


def ease(t):
    return t * t * (3 - 2 * t)


# ------------------------------------------------------------------ side view (end-on cross-section)
def sx(mm):
    return 360 + (mm - 33) * 26


def sy(h):
    return 860 - h * 26


def srect(x0, x1, h0, h1, fill, stroke=None, sw=2):
    st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    return (f'<rect x="{sx(x0):.1f}" y="{sy(h1):.1f}" width="{sx(x1) - sx(x0):.1f}" height="{sy(h0) - sy(h1):.1f}" '
            f'fill="{fill}"{st}/>')


ROWS = (50.2, 52.7)                       # header rows, mm from the board's top edge (photo estimate)
HOLES = (50.2, 52.7, 55.3, 57.8, 60.4, 62.9)


def side(hoff, solder, pi, elev, lab1, lab2, lab3):
    o = []
    # Orange Pi, its processor and its own male pins
    pi_g = [srect(33, 57, -1.6, 0, PI_BLUE),
            srect(33, 43.7, 0, 1.4, "#3A3A3A"), srect(33.6, 43.1, 1.4, 6.0, "#A3A9AF", "#7E858C", 1.5),
            text(sx(38.35), sy(6.0) - 12, "processor + heatsink", 19, anchor="middle", color=GREY),
            srect(49.0, 54.0, 0, 2.5, "#202020")]
    for m in ROWS:
        pi_g.append(srect(m - 0.32, m + 0.32, -3.0, 8.5, GOLD))
    pi_g.append(text(sx(33), sy(-1.6) + 34, "Orange Pi 5 Max. Its own 2×20 pins plug into the sockets.", 21))
    o.append(g(pi, "".join(pi_g)))
    # female header (16b), upside down: sockets face the Orange Pi, legs point up
    b0, b1 = 2.5 + elev + hoff, 11.0 + elev + hoff
    hd = [srect(49.0, 54.0, b0, b1, "#1E1E1E")]
    for m in ROWS:
        hd.append(srect(m - 0.45, m + 0.45, b0, b0 + 6.5, "#4A4A4A"))
        hd.append(srect(m - 0.25, m + 0.25, b1, b1 + 3.0, "#B9BEC3"))
    o.append("".join(hd))
    # perfboard strip (16a)
    h0, h1 = 11.0 + elev, 12.6 + elev
    o.append(srect(46.6, 66.5, h0, h1, BOARD, BOARD_EDGE, 1.5))
    for m in HOLES:
        o.append(srect(m - 0.62, m + 0.62, h0, h1, PAD))
        o.append(srect(m - 0.45, m + 0.45, h0 + 0.05, h1 - 0.05, "#FFFFFF"))
        o.append(srect(m - 0.9, m + 0.9, h1, h1 + 0.1, PAD))
    for m in ROWS:   # legs again, so they show through the holes
        if b1 + 3.0 > h0:
            o.append(srect(m - 0.25, m + 0.25, max(b1, h0), b1 + 3.0, "#B9BEC3"))
    # solder on top
    cones = ""
    for m in ROWS:
        pts = [(m - 0.95, h1), (m - 0.3, h1 + 1.25), (m + 0.3, h1 + 1.25), (m + 0.95, h1)]
        cones += ('<polygon points="' + " ".join(f"{sx(a):.1f},{sy(b):.1f}" for a, b in pts) +
                  f'" fill="{SOLDER}" stroke="{SOLDER_EDGE}" stroke-width="1.5"/>')
    o.append(g(solder, cones))
    # labels
    l1 = (text(sx(67.4), sy((h0 + h1) / 2) + 8, "16a  perfboard strip, 6 holes wide", 22, 700) +
          text(sx(55.0), sy((b0 + b1) / 2) - 4, "16b  female header,", 22, 700) +
          text(sx(55.0), sy((b0 + b1) / 2) + 24, "sockets facing down", 22) +
          text(sx(46.0), sy(h1 + 2.2), "its legs come up through", 21, anchor="end") +
          text(sx(46.0), sy(h1 + 2.2) + 26, "the two inner rows", 21, anchor="end"))
    o.append(g(lab1, l1))
    o.append(g(lab2, text(sx(55.0), sy(h1 + 1.7), "solder on top", 22, 700)))
    dim = 14.6
    l3 = (f'<line x1="{sx(57):.1f}" y1="{sy(-1.6):.1f}" x2="{sx(57):.1f}" y2="{sy(dim + 1):.1f}" stroke="{GREY}" '
          f'stroke-width="2" stroke-dasharray="8 6"/>' +
          text(sx(57) + 8, sy(-1.6) - 10, "board edge", 19, color=GREY) +
          f'<line x1="{sx(57):.1f}" y1="{sy(dim):.1f}" x2="{sx(66.5):.1f}" y2="{sy(dim):.1f}" stroke="{INK}" stroke-width="2"/>' +
          f'<line x1="{sx(66.5):.1f}" y1="{sy(dim) - 10:.1f}" x2="{sx(66.5):.1f}" y2="{sy(dim) + 10:.1f}" stroke="{INK}" stroke-width="2"/>' +
          text(sx(57) + 8, sy(dim) - 12, "about 10 mm past the edge", 21) +
          text(sx(43.7), sy(dim + 1.2), "processor side", 20, anchor="end", color=GREY))
    o.append(g(lab3, l3))
    return "".join(o)


# ------------------------------------------------------------------ top view of the strip
P, X0, Y0 = 60, 390, 230                  # hole pitch on screen; centre of hole (c0, row A)


def hx(c):
    return X0 + P * c


def hy(r):
    return Y0 + P * r


def wire(points, colour, width=9):
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return (f'<polyline points="{pts}" fill="none" stroke="#000" stroke-opacity="0.55" stroke-width="{width + 3}" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
            f'<polyline points="{pts}" fill="none" stroke="{WIRE.get(colour, colour)}" stroke-width="{width}" '
            f'stroke-linejoin="round" stroke-linecap="round"/>')


def curve(d, colour, width=9):
    return (f'<path d="{d}" fill="none" stroke="#000" stroke-opacity="0.55" stroke-width="{width + 3}" stroke-linecap="round"/>'
            f'<path d="{d}" fill="none" stroke="{WIRE.get(colour, colour)}" stroke-width="{width}" stroke-linecap="round"/>')


def joint(x, y, r=9):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{SOLDER}" stroke="{SOLDER_EDGE}" stroke-width="2"/>'


def under(a, b):
    """A joint made on the underside, drawn as a dashed line (hidden line)."""
    return (f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#FFFFFF" stroke-width="5" '
            f'stroke-dasharray="9 6"/>')


def resistor(x0, x1, y, bands):
    """Lying flat, leads in holes at x0 and x1."""
    bx0, bx1 = x0 + 62, x1 - 62
    o = (f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="#9AA0A6" stroke-width="4"/>'
         f'<rect x="{bx0}" y="{y - 15}" width="{bx1 - bx0}" height="30" rx="13" fill="{RES_BODY}" stroke="{RES_EDGE}" stroke-width="2"/>')
    for i, col in enumerate(bands):
        bx = bx0 + 14 + i * 16 + (12 if i == len(bands) - 1 else 0)
        o += f'<rect x="{bx}" y="{y - 14}" width="8" height="28" fill="{col}"/>'
    o += "".join(f'<circle cx="{x}" cy="{y}" r="4" fill="#5B6167"/>' for x in (x0, x1))
    return o


BROWN, BLACK, RED = "#6B3E1E", "#111111", "#C62828"


def top(parts, links, button, final):
    o = []
    # strip and holes
    o.append(f'<rect x="{hx(0) - 30}" y="{hy(0) - 30}" width="{20 * P}" height="{6 * P}" fill="{BOARD}" stroke="{BOARD_EDGE}" stroke-width="3"/>')
    for c in range(20):
        for r in range(2, 6):
            o.append(f'<circle cx="{hx(c)}" cy="{hy(r)}" r="12" fill="{PAD}"/><circle cx="{hx(c)}" cy="{hy(r)}" r="5" fill="{HOLE}"/>')
        for r in (0, 1):
            o.append(f'<circle cx="{hx(c)}" cy="{hy(r)}" r="14" fill="{SOLDER}" stroke="{SOLDER_EDGE}" stroke-width="2"/>'
                     f'<rect x="{hx(c) - 3.5}" y="{hy(r) - 3.5}" width="7" height="7" fill="#8E959C"/>')
    # orientation
    o.append(text(960, hy(0) - 48, "processor side", 20, anchor="middle", color=GREY))
    o.append(text(hx(0) - 30, hy(5) + 62, "outer edge (hangs past the board)", 20, color=GREY))
    ye = hy(2) + 40
    for xa, xb in ((300, hx(0) - 34), (hx(19) + 34, 1620)):
        o.append(f'<line x1="{xa}" y1="{ye}" x2="{xb}" y2="{ye}" stroke="{GREY}" stroke-width="2" stroke-dasharray="8 6"/>')
    o.append(text(296, ye + 7, "board edge under here", 18, anchor="end", color=GREY))
    o.append(text(hx(19) + 40, hy(0) + 7, "pin 1", 20, 700))
    o.append(text(hx(19) + 40, hy(1) + 7, "pin 2", 20, 700))
    o.append(text(hx(0) - 40, hy(0) + 7, "39", 20, anchor="end"))
    o.append(text(hx(0) - 40, hy(1) + 7, "40", 20, anchor="end"))
    o.append(f'<circle cx="{hx(19)}" cy="{hy(0) - 26}" r="5" fill="#FFFFFF"/>')        # pin-1 mark

    # parts: R1 flat in row D, Q1 in row E with its outer legs bent out, R2 stood upright in row F
    pr = [resistor(hx(9), hx(13), hy(3), [BROWN, BLACK, BLACK, BROWN, BROWN]),
          text((hx(9) + hx(13)) / 2, hy(3) - 24, "R1  1 kΩ", 18, 700, "middle", "#FFFFFF")]
    qx, qy = hx(13), hy(4)
    pr.append("".join(f'<line x1="{qx + d * 40}" y1="{qy + 18}" x2="{hx(12 + i)}" y2="{qy}" stroke="#9AA0A6" stroke-width="4"/>'
                      for i, d in enumerate((-1, 0, 1))))
    pr.append(f'<path d="M{qx - 57},{qy + 45} L{qx + 57},{qy + 45} L{qx + 57},{qy} A57,45 0 0 0 {qx - 57},{qy} Z" fill="#1C1C1C"/>')
    for i, t in enumerate("EBC"):
        pr.append(text(qx - 44 + 44 * i, qy + 36, t, 16, 700, "middle", "#FFFFFF"))
    pr.append(text(qx, qy - 8, "Q1", 18, 700, "middle", "#FFFFFF"))
    pr.append(text(hx(14) + 22, hy(4) - 30, "2N3904", 18, 700, color="#FFFFFF"))
    rx, ry = hx(12), hy(5)
    pr.append(f'<line x1="{rx}" y1="{ry}" x2="{hx(13)}" y2="{ry}" stroke="#9AA0A6" stroke-width="4"/>'
              f'<circle cx="{hx(13)}" cy="{ry}" r="4" fill="#5B6167"/>'
              f'<circle cx="{rx}" cy="{ry}" r="17" fill="{RES_BODY}" stroke="{RES_EDGE}" stroke-width="2"/>'
              f'<circle cx="{rx}" cy="{ry}" r="9" fill="none" stroke="{BROWN}" stroke-width="4"/>'
              f'<circle cx="{rx}" cy="{ry}" r="3.5" fill="#9AA0A6"/>')
    pr.append(text(rx, hy(5) + 62, "R2 10 kΩ", 19, 700, "middle"))
    o.append(g(parts, "".join(pr)))

    # links: pin 32 -> R1, pin 34 (GND) -> emitter; underside joints dashed
    lk = [wire([(hx(4), hy(1)), (hx(4), 330), (hx(9), 330), (hx(9), hy(2))], "blue"), joint(hx(9), hy(2)),
          wire([(hx(3), hy(1)), (hx(3), 440), (hx(11), 440), (hx(11), hy(4))], "black"), joint(hx(11), hy(4)),
          joint(hx(4), hy(1), 10), joint(hx(3), hy(1), 10),
          under((hx(9), hy(2)), (hx(9), hy(3))), under((hx(13), hy(3)), (hx(13), hy(4))),
          under((hx(11), hy(4)), (hx(12), hy(4))), under((hx(12), hy(4)), (hx(12), hy(5))),
          under((hx(13), hy(4)), (hx(13), hy(5))),
          text(hx(3) + 30, hy(0) + 32, "34", 16, 700, "middle", "#FFFFFF"),
          text(hx(4) + 30, hy(0) + 32, "32", 16, 700, "middle", "#FFFFFF")]
    o.append(g(links, "".join(lk)))

    # button (8a), seen from the back, and its four wires
    bx, by = 1170, 800
    bt = [f'<circle cx="{bx}" cy="{by}" r="78" fill="#B5BABF" stroke="#6E7378" stroke-width="3"/>'
          f'<circle cx="{bx}" cy="{by}" r="50" fill="#8F959A" stroke="#6E7378" stroke-width="2"/>']
    lugs = {"sw_gnd": (bx - 28, by - 22), "sw_26": (bx + 28, by - 22), "led_m": (bx - 28, by + 22), "led_p": (bx + 28, by + 22)}
    ends = {   # where each wire lands on the strip, and the route it takes over the top
        "sw_gnd": ("black", [(hx(11), 600), (hx(11), hy(5))]),
        "led_m": ("yellow", [(hx(14), 600), (hx(14), hy(5))]),
        "sw_26": ("blue", [(hx(16), 600), (hx(16), 312), (hx(7), 312), (hx(7), hy(1))]),
        "led_p": ("red", [(1500, 600), (1500, 320), (hx(19), 320), (hx(19), hy(1))]),
    }
    for k, (lx, ly) in lugs.items():
        col, route = ends[k]
        x1, y1 = route[0]
        bt.append(curve(f"M{lx},{ly} C{lx},{ly - 90} {x1},{y1 + 90} {x1},{y1}", col))
        bt.append(wire(route, col))
        bt.append(joint(*route[-1], 10 if route[-1][1] < hy(2) else 9))
    for k, (lx, ly) in lugs.items():
        bt.append(f'<rect x="{lx - 9}" y="{ly - 16}" width="18" height="32" fill="#555B61" stroke="#2F3336" stroke-width="1.5"/>')
    bt.append(under((hx(11), hy(5)), (hx(11), hy(4))))
    bt.append(under((hx(14), hy(5)), (hx(14), hy(4))))
    bt.append(text(bx - 92, by - 18, "switch → GND", 20, 700, "end"))
    bt.append(text(bx + 92, by - 18, "switch → pin 26", 20, 700))
    bt.append(text(bx - 92, by + 30, "LED − → Q1 collector", 20, 700, "end"))
    bt.append(text(bx + 92, by + 30, "LED + → pin 2 (5 V)", 20, 700))
    bt.append(text(bx, by + 112, "8a  button, back view (its lugs are marked on the part; check which is which)", 19, anchor="middle", color=GREY))
    bt.append(text(hx(7) + 30, hy(0) + 32, "26", 16, 700, "middle", "#FFFFFF"))
    o.append(g(button, "".join(bt)))

    # GPS and fan pins
    fn = []
    for c, r, col in ((0, 0, "black"), (2, 0, "blue"), (3, 0, "blue"), (4, 0, "blue"), (17, 1, "black"), (18, 1, "red")):
        fn.append(f'<circle cx="{hx(c)}" cy="{hy(r)}" r="20" fill="none" stroke="{WIRE[col]}" stroke-width="5"/>')
    for c, s in ((0, "39"), (2, "35"), (3, "33"), (4, "31")):
        fn.append(text(hx(c), hy(0) - 30, s, 18, 700, "middle"))
    fn.append(text(hx(17) + 30, hy(0) + 32, "6", 16, 700, "middle", "#FFFFFF"))
    fn.append(text(hx(18) + 30, hy(0) + 32, "4", 16, 700, "middle", "#FFFFFF"))
    fn.append(text(hx(2), hy(0) - 58, "GPS", 20, 700, "middle"))
    fn.append(text(hx(17) + 30, hy(0) - 58, "fan", 20, 700, "middle"))
    o.append(g(final, "".join(fn)))
    return "".join(o)


# ------------------------------------------------------------------ frames
CAPTIONS = {
    1: ["The female header (16b) goes under the perfboard strip, sockets facing down.",
        "Its legs come up through the strip's two inner rows of holes."],
    2: ["Solder all 40 legs on the top side.",
        "This end-on view shows one pair; the other 19 pairs are behind it."],
    3: ["The board's own pins plug into the sockets. Nothing is soldered to the Orange Pi,",
        "so the add-on board pulls off in one piece. The outer rows hang about 10 mm past the edge."],
    4: ["From above: 40 joints in the two inner rows, and four outer rows free for parts.",
        "Mark pin 1 on the strip and on the board so it always goes on the same way."],
    5: ["Fit the LED circuit in the outer rows: R1 (1 kΩ) flat, Q1 (2N3904) with its outer legs bent out",
        "to fit the holes, R2 (10 kΩ) stood upright. Their legs are soldered underneath."],
    6: ["Join them: pin 32 → R1 → Q1's base; R2 from base to emitter; pin 34 (GND) → emitter.",
        "Dashed white lines are joints made on the underside with solder or a bit of bare wire."],
    7: ["The button's four wires: one switch lug to pin 26, the other to GND; LED + to pin 2; LED − to Q1's collector.",
        "Pressing the button pulls pin 26 to GND. Pin 32 high turns Q1 on, which lights the LED."],
    8: ["The GPS (pins 39, 35, 33, 31, plus 5 V from pin 2) and the fan (pins 4 and 6) wires solder on the same way.",
        "Before plugging it on: meter 5 V to GND for a short, and line up pin 1."],
}


def compose(step, inner):
    cap = CAPTIONS[step]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
            f'font-family="Noto Sans, sans-serif"><rect width="{W}" height="{H}" fill="#FFFFFF"/>'
            + text(60, 70, "Add-on board (16): how it goes together", 34, 700)
            + text(60, 106, "Illustration, not to scale. Parts as in Design_1_Prototype_BOM.pdf; pins as on wiring sheet 2; "
                            "hole positions are one workable layout.", 19, color=GREY)
            + inner
            + f'<line x1="60" y1="960" x2="{W - 60}" y2="960" stroke="#D0D0D0" stroke-width="2"/>'
            + text(60, 1004, f"Step {step} of 8", 24, 700)
            + text(220, 1004, cap[0], 24) + text(220, 1040, cap[1], 24) + "</svg>")


def build():
    fr = []

    def add(step, inner, dur):
        fr.append((compose(step, inner), dur))

    def tween(step, fn, n):
        for i in range(n):
            add(step, fn(ease((i + 1) / n)), 1 / FPS)

    E = 12
    add(1, side(-16, 0, 0, E, 1, 0, 0), 1.2)
    tween(1, lambda t: side(-16 * (1 - t), 0, 0, E, 1, 0, 0), 36)
    add(1, side(0, 0, 0, E, 1, 0, 0), 2.8)
    tween(2, lambda t: side(0, t, 0, E, 1, t, 0), 12)
    add(2, side(0, 1, 0, E, 1, 1, 0), 3.2)
    tween(3, lambda t: side(0, 1, t, E, 1 - t, 1 - t, 0), 12)
    tween(3, lambda t: side(0, 1, 1, E * (1 - t), 0, 0, 0), 36)
    tween(3, lambda t: side(0, 1, 1, 0, 0, 0, t), 12)
    add(3, side(0, 1, 1, 0, 0, 0, 1), 5.0)
    tween(4, lambda t: g(1 - t, side(0, 1, 1, 0, 0, 0, 1)) + g(t, top(0, 0, 0, 0)), 14)
    add(4, top(0, 0, 0, 0), 4.0)
    tween(5, lambda t: top(t, 0, 0, 0), 14)
    add(5, top(1, 0, 0, 0), 4.5)
    tween(6, lambda t: top(1, t, 0, 0), 14)
    add(6, top(1, 1, 0, 0), 5.5)
    tween(7, lambda t: top(1, 1, t, 0), 14)
    add(7, top(1, 1, 1, 0), 6.5)
    tween(8, lambda t: top(1, 1, 1, t), 14)
    add(8, top(1, 1, 1, 1), 6.5)
    return fr


def main():
    out_dir, out_mp4 = sys.argv[1], sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    frames = build()

    def render(i):
        svg = os.path.join(out_dir, f"f{i:04d}.svg")
        png = os.path.join(out_dir, f"f{i:04d}.png")
        with open(svg, "w") as f:
            f.write(frames[i][0])
        subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-o", png, svg], check=True)
        return png

    with ThreadPoolExecutor(max_workers=8) as ex:
        pngs = list(ex.map(render, range(len(frames))))
    lst = os.path.join(out_dir, "list.txt")
    with open(lst, "w") as f:
        for png, (_, dur) in zip(pngs, frames):
            f.write(f"file '{png}'\nduration {dur:.4f}\n")
        f.write(f"file '{pngs[-1]}'\n")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-vf", f"fps={FPS},format=yuv420p", "-c:v", "libx264", "-crf", "20", "-movflags", "+faststart",
                    out_mp4], check=True)
    print("frames", len(frames), "->", out_mp4)


if __name__ == "__main__":
    main()
