"""Page 2: suggested 40-pin header wiring for the GPS, fan, status LED and button."""
from common import *

W, H = 3200, 2200
P = "photos/"

ROW0, RH = 420, 66
OX, EX = 1560, 1660                    # odd / even pin columns
def py(n):
    return ROW0 + RH * ((n - 1) // 2)
def px(n):
    return OX if n % 2 else EX

NAMES = {
    1: "3.3 V", 2: "5 V", 3: "GPIO0_C0", 4: "5 V", 5: "GPIO0_B7", 6: "GND", 7: "GPIO1_A7", 8: "GPIO0_B5",
    9: "GND", 10: "GPIO0_B6", 11: "GPIO1_A0", 12: "GPIO4_A6", 13: "GPIO1_A1", 14: "GND", 15: "GPIO1_A2",
    16: "GPIO1_A3", 17: "3.3 V", 18: "GPIO1_A4", 19: "GPIO1_B2", 20: "GND", 21: "GPIO1_B1", 22: "GPIO1_B0",
    23: "GPIO1_B3", 24: "GPIO1_B4", 25: "GND", 26: "GPIO1_B5", 27: "GPIO1_B7", 28: "GPIO1_B6", 29: "GPIO3_C1",
    30: "GND", 31: "GPIO3_B5", 32: "GPIO1_D6", 33: "GPIO3_B6", 34: "GND", 35: "GPIO3_C2", 36: "GPIO1_D7",
    37: "GPIO4_A7", 38: "GPIO3_C0", 39: "GND", 40: "GPIO3_B7",
}
# pin -> (wire colour, label shown on the wire)
USED = {
    2: ("v5", "5 V → splice"),
    4: ("v5", "5 V → fan +"),
    6: ("gnd", "GND → fan −"),
    26: ("gpio", "GPIO1_B5 → button"),
    30: ("gnd", "GND → button"),
    31: ("uart", "UART3 TX (GPIO3_B5)"),
    32: ("gpio", "GPIO1_D6 → LED"),
    33: ("uart", "UART3 RX (GPIO3_B6)"),
    34: ("gnd", "GND → LED circuit"),
    35: ("gpio", "PPS in (GPIO3_C2)"),
    39: ("gnd", "GND → GPS"),
}

body, svg = [], [svg_open(W, H)]
body.append('<h1 style="left:70px;top:52px">40-pin header and status LED, pin by pin</h1>')
body.append('<div class="lede" style="left:72px;top:134px;width:2000px">Suggested pins: the BOM doesn’t fix pin numbers, so these come from Orange Pi’s '
            '5 Max v1.1 pin chart. Check that the <b>uart3-m1</b> overlay loads on the board before soldering anything.</div>')
body.append(legend(2150, 62))

# ---- the header ----
top, bot = ROW0 - 40, py(39) + 40
svg.append(f'<rect x="{OX - 48}" y="{top}" width="{EX - OX + 96}" height="{bot - top}" rx="16" fill="#23282F"/>')
body.append(f'<div class="glabel" style="left:{OX - 52}px;top:{top - 84}px;background:none">40-pin header</div>')
for n in range(1, 41):
    x, y = px(n), py(n)
    nm = NAMES[n]
    if n in USED:
        col, lab = USED[n]
        out = 1080 if n % 2 else None
        if n % 2:
            body.append(f'<div class="abs" style="left:{x - 62}px;top:{y - 38}px;transform:translateX(-100%);font-size:19px;font-weight:700;'
                        f'color:{C[col]};white-space:nowrap;z-index:4">{esc(lab)}</div>')
        else:
            body.append(f'<div class="abs" style="left:{x + 62}px;top:{y - 38}px;font-size:19px;font-weight:700;'
                        f'color:{C[col]};white-space:nowrap;z-index:4">{esc(lab)}</div>')
    else:
        colr = {"5 V": C["v5"], "3.3 V": C["v20"], "GND": C["gnd"]}.get(nm, "#8C94A0")
        wgt = 700 if nm in ("5 V", "3.3 V", "GND") else 400
        if n % 2:
            body.append(f'<div class="abs mono" style="left:{x - 62}px;top:{y - 13}px;transform:translateX(-100%);font-size:18px;'
                        f'font-weight:{wgt};color:{colr};white-space:nowrap;z-index:4">{esc(nm)}</div>')
        else:
            body.append(f'<div class="abs mono" style="left:{x + 62}px;top:{y - 13}px;font-size:18px;font-weight:{wgt};color:{colr};white-space:nowrap;z-index:4">{esc(nm)}</div>')

# pin circles drawn after the wires (appended at the end)
pins_svg = []
for n in range(1, 41):
    x, y = px(n), py(n)
    ring = C[USED[n][0]] if n in USED else "#C9A54E"
    sw = 5 if n in USED else 2
    shape = (f'<rect x="{x - 16}" y="{y - 16}" width="32" height="32" rx="4"' if n == 1 else f'<circle cx="{x}" cy="{y}" r="16"')
    pins_svg.append(f'{shape} fill="#E9D9A6" stroke="{ring}" stroke-width="{sw}"/>'
                    f'<text x="{x}" y="{y + 6}" text-anchor="middle" font-size="15" font-weight="700" font-family="Noto Sans" fill="#23282F">{n}</text>')

# ---- pin-1 inset (top left) ----
body.append(f'<div class="card" style="left:80px;top:300px;width:760px;height:520px">'
            f'<div style="position:relative;width:726px;height:366px;overflow:hidden;border-radius:10px">'
            f'<img src="{P}opi.jpg" style="position:absolute;left:{-760 * 1.315}px;top:{-560 * 1.315}px;width:{1312 * 1.315}px"></div>'
            '<div class="ttl"><b>Where pin 1 is</b></div>'
            '<div class="note" style="margin-top:6px">Top view of the board. Pins 1 and 2 are at the end of the header by the fan socket '
            'and the board’s own 5 V / GND pads. Odd pins are on the row nearer the chips.</div></div>')
ix, iy = 80 + 16, 300 + 16
def inset(pxx, pyy):
    return (ix + (pxx - 760) * 1.315, iy + (pyy - 560) * 1.315)
p1, p2 = inset(1125, 745), inset(1125, 800)
top_svg = []
for (x, y), t, dx in ((p1, "pin 1", -120), (p2, "pin 2", -120)):
    top_svg.append(f'<line x1="{x - 18}" y1="{y}" x2="{x + dx + 30}" y2="{y + (-60 if t == "pin 1" else 50)}" stroke="#fff" stroke-width="8"/>'
               f'<line x1="{x - 18}" y1="{y}" x2="{x + dx + 30}" y2="{y + (-60 if t == "pin 1" else 50)}" stroke="{NAVY}" stroke-width="4"/>'
               f'<circle cx="{x}" cy="{y}" r="19" fill="none" stroke="#fff" stroke-width="8"/><circle cx="{x}" cy="{y}" r="19" fill="none" stroke="{NAVY}" stroke-width="4"/>')
    body.append(pill(x + dx, y + (-60 if t == "pin 1" else 50), t, NAVY, size=18))
svg_inset_z = True

# ---- 5 V splice: pin 2 feeds the GPS and the button LED ----
SX, SY = 1990, 352
svg.append(wire([(EX, py(2)), (SX, py(2)), (SX, SY)], "v5", width=7, end_dot=False))
LEDX = 2800
svg.append(wire([(SX, SY), (1190, SY), (1190, py(25) + 0), (1100, py(25))], "v5", width=7, end_dot=False))
svg.append(wire([(SX, SY), (LEDX, SY), (LEDX, 905)], "v5", width=7, end_dot=False))
svg.append(f'<circle cx="{SX}" cy="{SY}" r="11" fill="{C["v5"]}" stroke="#fff" stroke-width="4"/>')
body.append(tag(SX, SY - 40, "15"))
body.append(pill(SX + 30, SY - 40, "5 V splice, under heat shrink", C["v5"], align="l", size=18))

# ---- GPS (left) ----
GT_X = 900   # GPS cable terminal strip
term = [(py(25), "5 · VCC", "v5"), (py(31), "4 · RX", "uart"), (py(33), "3 · TX", "uart"), (py(35), "1 · PPS", "gpio"),
        (py(39), "2 · GND", "gnd"), (py(39) + RH, "6 · BOOT (no connection)", "chg")]
body.append(f'<div class="glabel" style="left:{GT_X - 4}px;top:{py(25) - 76}px;background:none;font-size:16px">GPS cable · plug pin</div>')
for y, t, col in term:
    wdt = 200 if "BOOT" not in t else 290
    body.append(f'<div class="abs" style="left:{GT_X}px;top:{y - 22}px;width:{wdt}px;height:44px;background:#fff;border:1px solid #DDD8CF;'
                f'border-left:8px solid {C[col]};border-radius:8px;font-size:19px;font-weight:700;display:flex;align-items:center;padding-left:12px;'
                f'z-index:4;white-space:nowrap;color:{INK}">{esc(t)}</div>')
for n in (31, 33, 35, 39):
    col = USED[n][0]
    svg.append(wire([(OX, py(n)), (GT_X + 200, py(n))], col, width=7, end_dot=False))
body.append(card(300, 1110, 560, 480, "6", "GPS module", "Beitian BE-280, u-blox M10",
                 "Use the cable that ends in 2.54 mm plugs. Cross the data lines: GPS <em>TX → board RX</em>, GPS RX ← board TX.",
                 P + "gps0.jpg", imgh=250))

# ---- fan (top right) ----
body.append(card(2070, 410, 560, 210, "2", "5 V fan", "3010, from the N515 kit",
                 "One 2-pin plug spans <em>pins 4 and 6</em>.", P + "fan.jpg", imgh=176, horizontal=True, imgw=200))
svg.append(wire([(EX, py(4)), (2070, py(4))], "v5", width=7, end_dot=False))
svg.append(wire([(EX, py(6)), (2070, py(6))], "gnd", width=7, end_dot=False))

# ---- status LED + button schematic (right) ----
BOXL, BOXT, BOXR, BOXB = 2300, 820, 2900, 1090
body.append(f'<div class="group" style="left:{BOXL}px;top:{BOXT}px;width:{BOXR - BOXL}px;height:{BOXB - BOXT}px;z-index:1"></div>')
body.append(f'<div class="glabel" style="left:{BOXL + 20}px;top:{BOXT - 14}px">8a Button: LED + switch in one part</div>')
sch = []
INKS = "#23282F"
# LED: anode at top
ax, a_y = LEDX, 905
sch.append(f'<path d="M{ax - 30},{a_y + 10} L{ax + 30},{a_y + 10} L{ax},{a_y + 62} Z" fill="#9CC0F5" stroke="{INKS}" stroke-width="4" stroke-linejoin="round"/>'
           f'<line x1="{ax - 30}" y1="{a_y + 62}" x2="{ax + 30}" y2="{a_y + 62}" stroke="{INKS}" stroke-width="5"/>'
           f'<line x1="{ax}" y1="{a_y}" x2="{ax}" y2="{a_y + 10}" stroke="{INKS}" stroke-width="4"/>')
for k in (0, 1):
    x0, y0 = ax + 38, a_y + 22 + k * 22
    sch.append(f'<line x1="{x0}" y1="{y0}" x2="{x0 + 28}" y2="{y0 - 14}" stroke="{C["usb"]}" stroke-width="3.5" marker-end="url(#ar-usb)"/>')
body.append(f'<div class="abs" style="left:{ax - 210}px;top:{a_y + 14}px;font-size:19px;font-weight:700;width:170px;text-align:right">blue ring LED<br>'
            '<span style="font-weight:400;color:#5A6474;font-size:17px">+ top, − bottom</span></div>')
# switch
s1, s2, sy = 2400, 2560, 1020
sch.append(f'<circle cx="{s1}" cy="{sy}" r="8" fill="#fff" stroke="{INKS}" stroke-width="4"/>'
           f'<circle cx="{s2}" cy="{sy}" r="8" fill="#fff" stroke="{INKS}" stroke-width="4"/>'
           f'<line x1="{s1 - 6}" y1="{sy - 28}" x2="{s2 + 6}" y2="{sy - 28}" stroke="{INKS}" stroke-width="5" stroke-linecap="round"/>'
           f'<line x1="{(s1 + s2) / 2}" y1="{sy - 28}" x2="{(s1 + s2) / 2}" y2="{sy - 58}" stroke="{INKS}" stroke-width="4"/>'
           f'<line x1="{(s1 + s2) / 2 - 18}" y1="{sy - 58}" x2="{(s1 + s2) / 2 + 18}" y2="{sy - 58}" stroke="{INKS}" stroke-width="4" stroke-linecap="round"/>')
body.append(f'<div class="abs" style="left:{s1 - 10}px;top:{sy - 112}px;font-size:19px;font-weight:700">push switch</div>')
# transistor
TX_, TY = 2775, py(32)
BAR = TX_ - 24
sch.append(f'<circle cx="{TX_}" cy="{TY}" r="48" fill="#fff" stroke="{INKS}" stroke-width="4"/>'
           f'<line x1="{BAR}" y1="{TY - 28}" x2="{BAR}" y2="{TY + 28}" stroke="{INKS}" stroke-width="6"/>'
           f'<line x1="{BAR}" y1="{TY - 12}" x2="{LEDX}" y2="{TY - 36}" stroke="{INKS}" stroke-width="4"/>'
           f'<line x1="{BAR}" y1="{TY + 12}" x2="{LEDX}" y2="{TY + 36}" stroke="{INKS}" stroke-width="4" marker-end="url(#ar-gnd)"/>')
for t, x, y in (("C", LEDX + 12, TY - 62), ("B", BAR - 40, TY - 44), ("E", LEDX + 12, TY + 52)):
    body.append(f'<div class="abs" style="left:{x}px;top:{y}px;font-size:18px;font-weight:700;color:#5A6474;z-index:4">{t}</div>')
# LED cathode -> collector, emitter -> GND bus
svg.append(wire([(ax, a_y + 62), (ax, TY - 36)], "gnd", width=6, end_dot=False, halo=False))
svg.append(wire([(LEDX, TY + 36), (LEDX, py(34)), (EX, py(34))], "gnd", width=7, end_dot=False))
body.append(pill(LEDX + 14, (a_y + 62 + TY - 36) / 2 + 30, "LED (−) to collector", C["gnd"], align="l", size=17))
# GPIO -> 1k -> base ; 10k base -> GND
R1L, R1R = 2050, 2190
BN = 2620
svg.append(wire([(EX, py(32)), (R1L, py(32))], "gpio", width=7, end_dot=False))
svg.append(wire([(R1R, py(32)), (BAR, py(32))], "gpio", width=7, end_dot=False))
sch.append(f'<rect x="{R1L}" y="{py(32) - 17}" width="{R1R - R1L}" height="34" rx="6" fill="#F3E6C8" stroke="{INKS}" stroke-width="4"/>')
body.append(f'<div class="abs" style="left:{(R1L + R1R) / 2}px;top:{py(32) - 50}px;transform:translateX(-50%);font-size:19px;font-weight:700;z-index:4">1 kΩ</div>')
sch.append(f'<rect x="{BN - 13}" y="{py(32) + 12}" width="26" height="42" rx="5" fill="#F3E6C8" stroke="{INKS}" stroke-width="4"/>'
           f'<line x1="{BN}" y1="{py(32)}" x2="{BN}" y2="{py(32) + 12}" stroke="{C["gpio"]}" stroke-width="5"/>'
           f'<line x1="{BN}" y1="{py(32) + 54}" x2="{BN}" y2="{py(34)}" stroke="{C["gnd"]}" stroke-width="5"/>'
           f'<circle cx="{BN}" cy="{py(32)}" r="8" fill="{C["gpio"]}" stroke="#fff" stroke-width="3"/>'
           f'<circle cx="{BN}" cy="{py(34)}" r="8" fill="{C["gnd"]}" stroke="#fff" stroke-width="3"/>')
body.append(f'<div class="abs" style="left:{BN - 22}px;top:{py(32) + 20}px;transform:translateX(-100%);font-size:19px;font-weight:700;z-index:4">10 kΩ</div>')
# button wires
svg.append(wire([(EX, py(26)), (s1, py(26)), (s1, sy + 8)], "gpio", width=7, end_dot=False))
svg.append(wire([(EX, py(30)), (s2, py(30)), (s2, sy + 8)], "gnd", width=7, end_dot=False))

# photos of the LED-circuit parts
body.append(card(2950, 820, 210, 270, "8a", "", "", "", P + "button0.jpg", imgh=180))
body.append(card(2890, py(32) - 120, 270, 250, "8b", "2N3904", "", "", P + "npn1.jpg", imgh=150))
body.append(card(1990, py(34) + 50, 420, 210, "8c", "Resistors", "1 kΩ and 10 kΩ", "", P + "res.jpg", imgh=110))

# ---- notes ----
gps_notes = [
    "Meter TX and PPS before wiring: above 3.4 V, add a divider (4.7 kΩ in series, 10 kΩ to GND).",
    "PPS on pin 35 feeds chrony through a pps-gpio overlay. The software sets 10 Hz at every boot.",
    "Why UART3: a forum report has a serial GPS working on uart3-m1 on the Orange Pi 5 Plus, a sibling RK3588 board. Not yet tried on the Max.",
    "VCC takes 3.6–5.5 V, so it runs from the 5 V splice, never 3.3 V.",
]
led_notes = [
    "The LED is rated 3–6 V, so it runs from 5 V and the 3.3 V GPIO switches it through the 2N3904. About 2.6 mA into the base turns it fully on up to about 25 mA; measure it on the bench.",
    "The 10 kΩ keeps the LED off while the GPIO floats at boot.",
    "Button: turn on the internal pull-up on pin 26; it reads low when pressed.",
    "Check the 2N3904 pin order with the meter’s diode test (usually E, B, C with the flat face toward you).",
    "Leads: female-female jumpers cut in half, soldered to the part under heat shrink, plugged on the header.",
]
def notes(x, y, w, h, title, items, accent):
    lis = "".join(f'<li style="margin-bottom:10px">{nb(esc(t))}</li>' for t in items)
    return (f'<div class="card" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;padding:24px 28px;border-left:8px solid {accent}">'
            f'<div style="font-size:26px;font-weight:800;color:{NAVY}">{esc(title)}</div>'
            f'<ul style="margin:14px 0 0 0;padding-left:24px;font-size:20px;line-height:1.38;color:#2B3442">{lis}</ul></div>')
body.append(notes(80, 1800, 1300, 330, "GPS wiring", gps_notes, C["uart"]))
body.append(notes(2470, 1640, 690, 490, "LED and button", led_notes, C["gpio"]))


rows = [
    ("2", "5 V", "splice: GPS VCC + LED +", "v5"), ("4", "5 V", "fan +", "v5"), ("6", "GND", "fan −", "gnd"),
    ("31", "UART3 TX", "GPS RX", "uart"), ("33", "UART3 RX", "GPS TX", "uart"), ("35", "GPIO3_C2", "GPS PPS", "gpio"),
    ("39", "GND", "GPS GND", "gnd"), ("26", "GPIO1_B5", "button (pull-up on)", "gpio"), ("30", "GND", "button", "gnd"),
    ("32", "GPIO1_D6", "1 kΩ → 2N3904 base", "gpio"), ("34", "GND", "emitter + 10 kΩ", "gnd"),
]
def row(p, n, t, col):
    return (f'<div style="display:flex;align-items:center;gap:12px;height:40px;font-size:19px;white-space:nowrap">'
            f'<span style="flex:none;width:44px;height:30px;border-radius:7px;background:#E9D9A6;border:3px solid {C[col]};'
            f'display:flex;align-items:center;justify-content:center;font-weight:700;font-size:16px">{p}</span>'
            f'<span class="mono" style="width:118px;color:{C[col]};font-weight:700;font-size:17px">{esc(n)}</span>'
            f'<span>→ {esc(t)}</span></div>')
colA = "".join(row(*r) for r in rows[:6])
colB = "".join(row(*r) for r in rows[6:])
body.append(f'<div class="card" style="left:1440px;top:1810px;width:980px;height:320px;padding:20px 26px">'
            f'<div style="font-size:24px;font-weight:800;color:{NAVY};margin-bottom:8px">Pins used</div>'
            f'<div style="display:flex;gap:30px"><div>{colA}</div><div>{colB}</div></div></div>')
body.append(f'<div class="foot" style="left:1440px;top:{py(39) + 70}px;width:980px">Pin names from Orange Pi’s “OrangePi 5 Max v1.1 Pin Definition” chart '
            '(on the 16 GB Amazon listing). Pins 2 and 4 are the only 5 V pins: the fan takes pin 4, and the GPS and LED share pin 2 through the splice, as the BOM plans.</div>')

svg.extend(sch)
svg.extend(pins_svg)
svg.append("</svg>")
svg.append(f'<svg class="abs" style="left:0;top:0;z-index:5" width="{W}" height="{H}">' + "".join(top_svg) + "</svg>")
open("page2.html", "w").write(page(W, H, "\n".join(body) + "\n".join(svg)))
print("ok")
