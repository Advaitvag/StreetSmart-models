"""Shared helpers for the StreetSmart wiring pages: cards, wires, labels."""
import html

NAVY = "#1F3A5F"
INK = "#1B2430"
MUTED = "#5A6474"
PAPER = "#F4F2EE"

C = {
    "v20": "#E07A1F",   # 20 V USB-C PD
    "v5": "#D62839",    # 5 V
    "gnd": "#2A2F36",   # ground
    "usb": "#2F6FDB",   # USB data
    "uart": "#14946A",  # serial
    "gpio": "#7A4FD6",  # GPIO / PPS
    "rf": "#C4920E",    # antenna
    "bat": "#B5179E",   # 3 V RTC battery
    "chg": "#8A94A3",   # charging (context)
    "ptr": "#59626F",   # pointer
}

LEGEND = [
    ("v20", "20 V (USB-C PD)", None), ("v5", "5 V", None), ("gnd", "Ground", None),
    ("usb", "USB data", None), ("uart", "Serial (UART)", None), ("gpio", "GPIO / PPS", None),
    ("rf", "Wi-Fi antenna", "10 8"), ("bat", "RTC battery (3 V)", None),
]

CSS = f"""
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0}}
body{{background:{PAPER};font-family:'Noto Sans',sans-serif;color:{INK};position:relative;overflow:hidden}}
.abs{{position:absolute}}
.card{{position:absolute;background:#fff;border:1px solid #E1DDD5;border-radius:18px;
  box-shadow:0 1px 2px rgba(20,30,50,.05),0 10px 28px rgba(20,30,50,.07);padding:16px;z-index:3}}
.card .ph{{display:flex;align-items:center;justify-content:center;background:#fff;border-radius:10px;overflow:hidden}}
.card .ph img{{max-width:100%;max-height:100%;object-fit:contain}}
.card.h{{display:flex;gap:18px;align-items:flex-start}}
.badge{{display:inline-flex;align-items:center;justify-content:center;min-width:40px;height:40px;padding:0 10px;
  border-radius:999px;background:{NAVY};color:#fff;font-weight:700;font-size:20px;letter-spacing:.2px;flex:none}}
.ttl{{display:flex;align-items:center;gap:10px;margin-top:12px}}
.card.h .ttl{{margin-top:0}}
.ttl b{{font-size:25px;line-height:1.15;font-weight:700;color:{INK}}}
.sub{{font-size:19px;color:{MUTED};margin-top:6px;line-height:1.3}}
.note{{font-size:20px;line-height:1.38;margin-top:10px;color:#2B3442}}
.note em{{font-style:normal;font-weight:700}}
.ghost{{position:absolute;border:2px dashed #A9B0BA;border-radius:18px;padding:16px;color:{MUTED};background:rgba(255,255,255,.35);z-index:3}}
.group{{position:absolute;border:2px dashed {NAVY};border-radius:24px;z-index:1;background:rgba(31,58,95,.035)}}
.glabel{{position:absolute;font-size:18px;font-weight:700;letter-spacing:1.6px;color:{NAVY};text-transform:uppercase;
  background:{PAPER};padding:0 12px;z-index:4;white-space:nowrap}}
.pill{{position:absolute;transform:translate(-50%,-50%);background:#fff;border:2.5px solid #333;border-radius:999px;
  padding:4px 14px;font-size:19px;font-weight:700;white-space:nowrap;z-index:5;color:{INK}}}
.pill.l{{transform:translate(0,-50%)}}
.pill.r{{transform:translate(-100%,-50%)}}
.tag{{position:absolute;transform:translate(-50%,-50%);width:34px;height:34px;border-radius:50%;background:#111;color:#fff;
  font-size:15px;font-weight:700;display:flex;align-items:center;justify-content:center;z-index:6;border:2.5px solid #fff}}
h1{{position:absolute;margin:0;font-size:58px;line-height:1.1;font-weight:800;color:{NAVY};letter-spacing:-.5px}}
.lede{{position:absolute;font-size:25px;color:{MUTED};line-height:1.4}}
.legend{{position:absolute;display:grid;grid-template-columns:repeat(4,auto);gap:12px 30px;font-size:20px;color:{INK};z-index:4}}
.legend div{{display:flex;align-items:center;gap:10px;white-space:nowrap}}
.foot{{position:absolute;font-size:18px;color:{MUTED};line-height:1.5}}
.mono{{font-family:'JetBrainsMono Nerd Font','DejaVu Sans Mono',monospace}}
"""


import re


def nb(s):
    """Keep a number and its unit on one line (5 V, 2.6 mA, 1 kΩ, 6 ft...)."""
    return re.sub(r"(\d) (V|A|W|mA|kΩ|Ω|ft|mm|GB|Hz|fps|m)(?![\w])", "\\1&nbsp;\\2", s)


def esc(s):
    return html.escape(s, quote=False)


def card(x, y, w, h, num, title, sub, note, img, imgh=170, horizontal=False, imgw=230, extra_cls=""):
    """A part card: photo, numbered badge, name, maker line, connection note (note may hold <em>)."""
    note = nb(note)
    ph = f'<div class="ph" style="height:{imgh}px;{"width:%dpx;flex:none" % imgw if horizontal else ""}"><img src="{img}"></div>' if img else ""
    badge = f'<span class="badge">{esc(num)}</span>' if num else ""
    text = (f'<div class="ttl">{badge}<b>{esc(title)}</b></div>'
            f'<div class="sub">{nb(esc(sub))}</div><div class="note">{note}</div>')
    if horizontal:
        return (f'<div class="card h {extra_cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
                f'{ph}<div style="flex:1;min-width:0">{text}</div></div>')
    return (f'<div class="card {extra_cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
            f'{ph}{text}</div>')


def pill(x, y, text, color, align="c", size=None):
    cls = {"c": "pill", "l": "pill l", "r": "pill r"}[align]
    st = f"left:{x}px;top:{y}px;border-color:{color}"
    if size:
        st += f";font-size:{size}px"
    return f'<div class="{cls}" style="{st}">{text}</div>'


def tag(x, y, text):
    return f'<div class="tag" style="left:{x}px;top:{y}px">{esc(text)}</div>'


# ---------- SVG wires ----------

def _offset(points, d):
    """Shift an axis-aligned polyline sideways by d (left-hand normal), keeping corners square."""
    if d == 0:
        return list(points)
    segs = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        L = (dx * dx + dy * dy) ** 0.5 or 1
        segs.append((-dy / L, dx / L))
    out = []
    for i, (x, y) in enumerate(points):
        if i == 0:
            nx, ny = segs[0]
        elif i == len(points) - 1:
            nx, ny = segs[-1]
        else:
            ax, ay = segs[i - 1]
            bx, by = segs[i]
            nx, ny = ax + bx, ay + by
        out.append((x + nx * d, y + ny * d))
    return out


def _path(points, r=18):
    if len(points) == 2:
        (x1, y1), (x2, y2) = points
        return f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}"
    d = f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    for i in range(1, len(points) - 1):
        px, py = points[i - 1]
        cx, cy = points[i]
        nx, ny = points[i + 1]
        l1 = ((cx - px) ** 2 + (cy - py) ** 2) ** 0.5 or 1
        l2 = ((nx - cx) ** 2 + (ny - cy) ** 2) ** 0.5 or 1
        rr = min(r, l1 / 2, l2 / 2)
        bx, by = cx - (cx - px) / l1 * rr, cy - (cy - py) / l1 * rr
        ax, ay = cx + (nx - cx) / l2 * rr, cy + (ny - cy) / l2 * rr
        d += f" L{bx:.1f},{by:.1f} Q{cx:.1f},{cy:.1f} {ax:.1f},{ay:.1f}"
    d += f" L{points[-1][0]:.1f},{points[-1][1]:.1f}"
    return d


def wire(points, color, width=7, dash=None, offset=0, start_dot=False, end_dot=True, arrow=False, halo=True, r=18, dot_r=8):
    pts = _offset(points, offset)
    p = _path(pts, r)
    col = C.get(color, color)
    out = []
    if halo:
        out.append(f'<path d="{p}" fill="none" stroke="#fff" stroke-width="{width + 6}" stroke-linecap="round" stroke-linejoin="round"/>')
    da = f' stroke-dasharray="{dash}"' if dash else ""
    mk = f' marker-end="url(#ar-{color})"' if arrow else ""
    out.append(f'<path d="{p}" fill="none" stroke="{col}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{da}{mk}/>')
    for flag, (x, y) in ((start_dot, pts[0]), (end_dot and not arrow, pts[-1])):
        if flag:
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{dot_r}" fill="{col}" stroke="#fff" stroke-width="3"/>')
    return "\n".join(out)


def bundle(points, colors, gap=9, width=5, **kw):
    """Several parallel wires along one route, like a small cable."""
    n = len(colors)
    out = []
    for i, c in enumerate(colors):
        d = (i - (n - 1) / 2) * gap
        out.append(wire(points, c, width=width, offset=d, halo=False, dot_r=6, **kw))
    halo_w = gap * (n - 1) + width + 10
    h = f'<path d="{_path(points)}" fill="none" stroke="#fff" stroke-width="{halo_w}" stroke-linecap="butt" stroke-linejoin="round"/>'
    return h + "\n" + "\n".join(out)


def svg_open(w, h):
    markers = "".join(
        f'<marker id="ar-{k}" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{v}"/></marker>' for k, v in C.items())
    return f'<svg class="abs" style="left:0;top:0;z-index:2" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><defs>{markers}</defs>'


def legend(x, y):
    items = []
    for k, label, dash in LEGEND:
        da = f' stroke-dasharray="{dash}"' if dash else ""
        items.append(f'<div><svg width="54" height="14"><line x1="4" y1="7" x2="50" y2="7" stroke="{C[k]}" stroke-width="7" stroke-linecap="round"{da}/></svg>{esc(label)}</div>')
    return f'<div class="legend" style="left:{x}px;top:{y}px">{"".join(items)}</div>'


def page(w, h, body):
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}'
            f'body{{width:{w}px;height:{h}px}}</style></head><body>{body}</body></html>')
