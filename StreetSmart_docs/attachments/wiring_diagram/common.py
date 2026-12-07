"""Shared helpers for the Design 1 wiring sheets: part boxes with photos, square-cornered wires, plain text."""
import html
import re

INK = "#1A1A1A"
GREY = "#6B6B6B"
LIGHT = "#C8C8C8"

C = {
    "v20": "#D9822B",   # 20 V from the power bank
    "v5": "#C62828",    # 5 V
    "gnd": "#1A1A1A",   # ground
    "sig": "#1F5FBF",   # signal (UART, GPIO, PPS)
    "cable": "#6B6B6B", # other leads and multi-wire cables
}

LEGEND = [("v20", "20 V"), ("v5", "5 V"), ("gnd", "Ground"), ("sig", "Signal"),
          ("cable", "Other lead or cable")]

CSS = f"""
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0;background:#fff}}
body{{font-family:'Noto Sans',sans-serif;color:{INK};position:relative;overflow:hidden}}
.abs{{position:absolute}}
.p{{position:absolute;font-size:22px;line-height:1.38}}
.p h3{{margin:0 0 8px 0;font-size:26px}}
.p ol,.p ul{{margin:0;padding-left:28px}}
.p li{{margin-bottom:6px}}
.bx{{position:absolute;background:#fff;border:2px solid #3A3A3A;padding:14px;z-index:3}}
.bx.h{{display:flex;gap:16px;align-items:flex-start}}
.bx .ph{{display:flex;align-items:center;justify-content:center;overflow:hidden}}
.bx .ph img{{max-width:100%;max-height:100%;object-fit:contain}}
.bx .t{{font-size:24px;font-weight:700;line-height:1.15;margin-top:10px}}
.bx.h .t{{margin-top:0}}
.bx .s{{font-size:19px;color:{GREY};margin-top:4px;line-height:1.3}}
.bx .n{{font-size:20px;line-height:1.36;margin-top:8px}}
.grp{{position:absolute;border:2px dashed #8A8A8A;z-index:1}}
.glab{{position:absolute;background:#fff;padding:0 10px;font-size:21px;font-weight:700;color:#3A3A3A;z-index:4;white-space:nowrap}}
.lb{{position:absolute;font-size:20px;white-space:nowrap;z-index:5;line-height:1.2}}
.lb.b{{background:#fff;border:1.5px solid #3A3A3A;padding:2px 8px}}
"""


def nb(s):
    """Keep a number and its unit on one line (5 V, 2.6 mA, 1 kΩ, 6 ft...)."""
    return re.sub(r"(\d) (V|A|W|mA|kΩ|Ω|ft|mm|GB|Hz|fps|m|in)(?![\w])", "\\1&nbsp;\\2", s)


def esc(s):
    return html.escape(str(s), quote=False)


# ---------- SVG ----------

def text(x, y, s, size=22, weight=400, anchor="start", color=INK):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}" fill="{color}">{esc(s)}</text>')


def lines(x, y, rows, size=22, lh=1.35, weight=400, anchor="start", color=INK):
    return "".join(text(x, y + i * size * lh, r, size, weight, anchor, color) for i, r in enumerate(rows))


def rect(x, y, w, h, stroke=INK, sw=2.5, fill="#fff", dash=None):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{sw}"{da}/>')


def wire(points, color, width=5, dash=None, under=False):
    """Straight, square-cornered wire. under=True draws a white line beneath it, for wires over a photo."""
    col = C.get(color, color)
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    da = f' stroke-dasharray="{dash}"' if dash else ""
    out = ""
    if under:
        out += (f'<polyline points="{pts}" fill="none" stroke="#fff" stroke-width="{width + 5}" '
                f'stroke-linejoin="miter" stroke-linecap="butt"/>')
    return out + (f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{width}" '
                  f'stroke-linejoin="miter" stroke-linecap="butt"{da}/>')


def vwire_hops(x, y1, y2, hops, color, width=5, r=12):
    """Vertical wire from y1 down to y2 that hops over the horizontal wires at the given y values."""
    col = C.get(color, color)
    d = f"M{x:.1f},{y1:.1f}"
    for y in sorted(hops):
        d += f" L{x:.1f},{y - r:.1f} A{r},{r} 0 0 1 {x:.1f},{y + r:.1f}"
    d += f" L{x:.1f},{y2:.1f}"
    return f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{width}"/>'


def dot(x, y, color, r=8):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{C.get(color, color)}"/>'


def pad(x, y, r=9):
    """Where an external wire is soldered to the add-on board: open circle."""
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff" stroke="{INK}" stroke-width="2.5"/>'


def legend(x, y):
    out = []
    for i, (k, label) in enumerate(LEGEND):
        yy = y + i * 40
        out.append(wire([(x, yy), (x + 70, yy)], k))
        out.append(text(x + 90, yy + 8, label, 22))
    return "".join(out)


# ---------- HTML ----------

def pbox(x, y, w, h, num, title, sub, note, img=None, imgh=150, horizontal=False, imgw=220, dashed=False):
    """A part: photo, then '<number>  <name>', the product line, and how it connects."""
    ph = (f'<div class="ph" style="height:{imgh}px;{"width:%dpx;flex:none" % imgw if horizontal else ""}">'
          f'<img src="{img}"></div>') if img else ""
    head = f'{esc(num)}&nbsp;&nbsp;{esc(title)}' if num else esc(title)
    txt = (f'<div class="t">{head}</div>' + (f'<div class="s">{nb(esc(sub))}</div>' if sub else "")
           + (f'<div class="n">{nb(note)}</div>' if note else ""))
    st = f"left:{x}px;top:{y}px;width:{w}px;height:{h}px" + (";border-style:dashed;border-color:#8A8A8A" if dashed else "")
    if horizontal:
        return f'<div class="bx h" style="{st}">{ph}<div style="flex:1;min-width:0">{txt}</div></div>'
    return f'<div class="bx" style="{st}">{ph}{txt}</div>'


def group(x, y, w, h, label):
    return (f'<div class="grp" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px"></div>'
            f'<div class="glab" style="left:{x + 16}px;top:{y - 16}px">{esc(label)}</div>')


def label(x, y, s, align="c", boxed=False, size=None, bold=False):
    """Text at (x, y): align c/l/r is which part of the text sits at x; y is its middle."""
    tx = {"c": "-50%", "l": "0", "r": "-100%"}[align]
    st = f"left:{x:.1f}px;top:{y:.1f}px;transform:translate({tx},-50%)"
    if size:
        st += f";font-size:{size}px"
    if bold:
        st += ";font-weight:700"
    return f'<div class="lb{" b" if boxed else ""}" style="{st}">{nb(esc(s))}</div>'


def para(x, y, w, inner):
    return f'<div class="p" style="left:{x}px;top:{y}px;width:{w}px">{inner}</div>'


def page(w, h, svg, over="", under=""):
    """under: HTML drawn below the wires (photos); over: HTML drawn above them (boxes, labels, notes)."""
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}'
            f'body{{width:{w}px;height:{h}px}}</style></head><body>{under}'
            f'<svg class="abs" style="left:0;top:0;z-index:2" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="Noto Sans, sans-serif">{svg}</svg>{over}</body></html>')
