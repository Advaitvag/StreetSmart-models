"""Sheet 2: the add-on board (16) on the 40-pin header: circuit, external wires and where the strip sits."""
from common import *

W, H = 3200, 2200
P = "photos/"
s, d = [], []

# ---- header pins (drawn as a list: pin 1 at the top, odd pins left, even pins right) ----
ROW0, RH = 330, 64
OX, EX = 1150, 1250           # odd / even pin column centres
SQ = 44


def py(n):
    return ROW0 + RH * ((n - 1) // 2)


NAMES = {
    1: "3.3 V", 2: "5 V", 3: "GPIO0_C0", 4: "5 V", 5: "GPIO0_B7", 6: "GND", 7: "GPIO1_A7", 8: "GPIO0_B5",
    9: "GND", 10: "GPIO0_B6", 11: "GPIO1_A0", 12: "GPIO4_A6", 13: "GPIO1_A1", 14: "GND", 15: "GPIO1_A2",
    16: "GPIO1_A3", 17: "3.3 V", 18: "GPIO1_A4", 19: "GPIO1_B2", 20: "GND", 21: "GPIO1_B1", 22: "GPIO1_B0",
    23: "GPIO1_B3", 24: "GPIO1_B4", 25: "GND", 26: "GPIO1_B5", 27: "GPIO1_B7", 28: "GPIO1_B6", 29: "GPIO3_C1",
    30: "GND", 31: "GPIO3_B5", 32: "GPIO1_D6", 33: "GPIO3_B6", 34: "GND", 35: "GPIO3_C2", 36: "GPIO1_D7",
    37: "GPIO4_A7", 38: "GPIO3_C0", 39: "GND", 40: "GPIO3_B7",
}
# used pins: label written above the wire
USED = {
    2: "5 V → 5 V strip", 4: "5 V → fan +", 6: "GND → fan −",
    26: "GPIO1_B5 → button", 32: "GPIO1_D6 → LED circuit", 34: "GND → LED circuit, button",
    31: "UART3 TX → GPS RX", 33: "UART3 RX ← GPS TX", 35: "GPIO3_C2 ← GPS PPS", 39: "GND → GPS",
}

s.append(text(70, 98, "Design 1 prototype: add-on board on the 40-pin header", 46, 700))
s.append(text(70, 146, "Everything inside the dashed line is soldered on the add-on board (16), which plugs onto "
                       "the whole header. Only wires leave it.", 24))
s.append(legend(2700, 66))

# outline of the add-on board
OL, OR, OT, OB = 700, 2350, 225, 1640
s.append(rect(OL, OT, OR - OL, OB - OT, stroke=INK, sw=2.5, fill="none", dash="16 10"))
s.append(text(OL + 20, OT + 34, "16  Add-on board", 30, 700))

for n in range(1, 41):
    x = OX if n % 2 else EX
    y = py(n)
    used = n in USED
    s.append(rect(x - SQ / 2, y - SQ / 2, SQ, SQ, stroke=INK if used else GREY, sw=2.5 if used else 2,
                  fill="#fff"))
    s.append(text(x, y + 8, n, 21, 700 if used else 400, "middle", INK if used else GREY))
    if not used:
        if n % 2:
            s.append(text(OX - 40, y + 8, NAMES[n], 21, anchor="end", color=GREY))
        else:
            s.append(text(EX + 40, y + 8, NAMES[n], 21, color=GREY))
s.append(text((OX + EX) / 2, py(39) + 70, "header pins 1–40", 22, anchor="middle", color=GREY))

L, R = OX - SQ / 2, EX + SQ / 2         # where wires leave the odd / even pin squares


def even_label(n):
    s.append(text(R + 18, py(n) - 12, USED[n], 22, 700))


def odd_label(n):
    s.append(text(L - 18, py(n) - 12, USED[n], 22, 700, "end"))


# ---- 5 V strip: from pin 2, over the top, to the GPS (left) and the button LED (right) ----
SY, LEDX = 285, 2280
fan_ys = [py(4), py(6)]
s.append(wire([(R, py(2)), (1500, py(2)), (1500, SY)], "v5"))
s.append(wire([(760, SY), (LEDX, SY)], "v5"))
s.append(dot(1500, SY, "v5"))
s.append(text(1700, SY - 12, "5 V strip", 22, 700))
even_label(2)
LED_P, SW_A, LED_N, SW_B = 1034, py(26), 1162, py(34)
s.append(vwire_hops(LEDX, SY - 2.5, LED_P, fan_ys, "v5"))
s.append(wire([(LEDX - 2.5, LED_P), (OR, LED_P)], "v5"))

# ---- fan: pins 4 and 6 ----
s.append(wire([(R, py(4)), (OR, py(4))], "v5"))
s.append(wire([(R, py(6)), (OR, py(6))], "gnd"))
even_label(4)
even_label(6)
FX = 2450
for y, col in ((py(4), "v5"), (py(6), "gnd")):
    s.append(wire([(OR, y), (FX, y)], col))
    s.append(pad(OR, y))
d.append(pbox(FX, 330, 650, 220, "2", "Fan, 5 V", "3010, from the N515 kit",
               "Plug cut off; + to pin 4, − to pin 6: full speed all the time. Not on the board’s fan socket: "
               "the seller says it runs slowly there.",
               P + "fan.jpg", imgh=168, horizontal=True, imgw=200))

# ---- button: switch on pin 26 and GND; LED + from the strip, LED − to Q1 collector ----
s.append(wire([(R, SW_A), (OR, SW_A)], "sig"))
even_label(26)
s.append(wire([(R, SW_B), (OR, SW_B)], "gnd"))
even_label(34)
# LED circuit: pin 32 -> R1 1 kOhm -> base; R2 10 kOhm base -> GND; emitter -> GND; collector -> LED -
B32 = py(32)
s.append(wire([(R, B32), (1600, B32)], "sig"))
s.append(rect(1600, B32 - 18, 150, 36))
s.append(text(1675, B32 - 30, "R1  1 kΩ", 22, 700, "middle"))
s.append(wire([(1750, B32), (2025, B32)], "sig"))
even_label(32)
s.append(dot(1900, B32, "sig"))
s.append(wire([(1900, B32), (1900, B32 + 12)], "sig"))
s.append(rect(1886, B32 + 12, 28, 40))
s.append(wire([(1900, B32 + 52), (1900, SW_B)], "gnd"))
s.append(dot(1900, SW_B, "gnd"))
s.append(text(1874, B32 + 42, "R2  10 kΩ", 22, 700, "end"))
# Q1 2N3904 (NPN)
QX, QR = 2060, 58
s.append(f'<circle cx="{QX}" cy="{B32}" r="{QR}" fill="#fff" stroke="{INK}" stroke-width="2.5"/>')
s.append(wire([(2025, B32 - 34), (2025, B32 + 34)], INK, width=6))
s.append(wire([(2025, B32 - 14), (2090, B32 - 48)], INK))
s.append(wire([(2090, B32 - 48), (2090, LED_N), (OR, LED_N)], "sig"))
s.append(wire([(2025, B32 + 14), (2090, B32 + 48), (2090, SW_B)], INK))
s.append(f'<polygon points="{2090},{B32 + 48} {2066},{B32 + 46} {2078},{B32 + 28}" fill="{INK}"/>')
s.append(dot(2090, SW_B, "gnd"))
s.append(text(QX + QR + 14, B32 + 8, "Q1  2N3904", 22, 700))
s.append(text(2014, B32 - 40, "B", 22, color=GREY, anchor="end"))
s.append(text(2102, LED_N + 34, "C", 22, color=GREY))
s.append(text(2104, SW_B + 32, "E", 22, color=GREY))

BXX = 2450
for y, col in ((LED_P, "v5"), (SW_A, "sig"), (LED_N, "sig"), (SW_B, "gnd")):
    s.append(wire([(OR, y), (BXX, y)], col))
    s.append(pad(OR, y))
s.append(rect(BXX, 900, 650, 520, stroke="#3A3A3A", sw=2))
s.append(text(BXX + 18, 944, "8a  Button with LED", 24, 700))
s.append(text(BXX + 18, 974, "uxcell 12 mm; ring LED rated 3–6 V", 19, color=GREY))
s.append(f'<image href="{P}button0.jpg" x="2860" y="1010" width="220" height="200" preserveAspectRatio="xMidYMid meet"/>')
for y, lab in ((LED_P, "LED +"), (SW_A, "switch"), (LED_N, "LED −"), (SW_B, "switch")):
    s.append(text(BXX + 18, y + 8, lab, 24, 700))
s.append(text(BXX + 18, 1250, "leads: four jumper wires", 22, color=GREY))
s.append(text(BXX + 18, 1280, "with both plugs cut off", 22, color=GREY))

# ---- GPS: odd pins 31, 33, 35, 39 and VCC from the strip ----
GX0, GX1 = 120, 600
VCC = 1226
s.append(wire([(760, SY - 2.5), (760, VCC), (GX1, VCC)], "v5"))
gps = [(VCC, "5  VCC", None, "v5"), (py(31), "4  RX", 31, "sig"), (py(33), "3  TX", 33, "sig"),
       (py(35), "1  PPS", 35, "sig"), (py(39), "2  GND", 39, "gnd")]
for y, lab, n, col in gps:
    if n:
        s.append(wire([(L, y), (GX1, y)], col))
        odd_label(n)
    s.append(pad(OL, y))
s.append(rect(GX0, 720, GX1 - GX0, 940, stroke="#3A3A3A", sw=2))
s.append(f'<image href="{P}gps0.jpg" x="{GX0 + 14}" y="734" width="{GX1 - GX0 - 28}" height="230" preserveAspectRatio="xMidYMid meet"/>')
s.append(text(GX0 + 18, 1004, "6  GPS module", 24, 700))
s.append(text(GX0 + 18, 1034, "Beitian BE-280, u-blox M10", 19, color=GREY))
s.append(lines(GX0 + 18, 1076, ["Plugs cut off its cable; the", "wires are soldered to the", "add-on board. Plug pins:"], 20))
for y, lab, n, col in gps:
    s.append(text(GX1 - 16, y + 8, lab, 24, 700, "end"))
s.append(lines(GX1 - 16, py(39) + 62, ["6  BOOT, not connected:", "cut it short, heat-shrink the end"], 22,
               lh=1.3, anchor="end", color=GREY))

# ---- pin-1 close-up from the board photo (top left) ----
K = 526 / 552                      # shows photo pixels x 760-1312, y 530-837
VX, VY, VW, VH = 97, 237, 526, round(307 * K)
d.append(f'<div class="bx" style="left:80px;top:220px;width:560px;height:460px;padding:0"></div>'
         f'<div class="abs" style="left:{VX}px;top:{VY}px;width:{VW}px;height:{VH}px;overflow:hidden;z-index:3">'
         f'<img src="{P}opi.jpg" style="position:absolute;left:{-760 * K:.1f}px;top:{-530 * K:.1f}px;width:{1312 * K:.1f}px"></div>')
pin1 = (VX + (1125 - 760) * K, VY + (745 - 530) * K)
pin2 = (VX + (1125 - 760) * K, VY + (800 - 530) * K)
ring = ""
for (x, y), t in ((pin1, "pin 1"), (pin2, "pin 2")):
    for col, w_ in (("#fff", 7), (INK, 3)):
        ring += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="17" fill="none" stroke="{col}" stroke-width="{w_}"/>'
                 f'<line x1="{x - 17:.1f}" y1="{y:.1f}" x2="{x - 70:.1f}" y2="{y:.1f}" stroke="{col}" stroke-width="{w_}"/>')
    d.append(label(x - 72, y, t, align="r", boxed=True, size=19, bold=True))
d.append(f'<svg class="abs" style="left:0;top:0;z-index:4" width="{W}" height="{H}">{ring}</svg>')
d.append(f'<div class="abs" style="left:97px;top:{VY + VH + 12}px;width:526px;z-index:4">'
         '<div style="font-size:24px;font-weight:700">Where pin 1 is</div>'
         '<div style="font-size:20px;line-height:1.36;margin-top:4px">Top view of the board. Pins 1 and 2 are at the end of the '
         'header by the fan socket. Odd pins are on the row nearer the chips.</div></div>')

d.append(pbox(1470, 1420, 410, 200, "8b", "2N3904", "Q1, from the Chanzon pack", "", P + "npn1.jpg",
              imgh=168, horizontal=True, imgw=130))
d.append(pbox(1920, 1420, 410, 200, "8c", "Resistors", "R1 1 kΩ and R2 10 kΩ, from the ELEGOO kit", "", P + "res.jpg",
              imgh=168, horizontal=True, imgw=150))

# ---- where the strip sits (top view sketch, mm from the board's top-left corner) ----
SK = 11


def m(x, y):
    return (100 + SK * (x - 12), 1765 + SK * (y - 38))


def mrect(x0, y0, x1, y1, **kw):
    (ax, ay), (bx, by) = m(x0, y0), m(x1, y1)
    return rect(ax, ay, bx - ax, by - ay, **kw)


s.append(text(100, 1730, "Where the strip sits (top view, near the header edge)", 26, 700))
s.append(wire([m(12, 57), m(89, 57), m(89, 38)], INK, width=3.5))
s.append(text(*m(12.5, 59.6), "board edge", 21, color=GREY))
s.append(wire([m(33, 38), m(33, 43.7), m(56, 43.7), m(56, 38)], GREY, width=2.5))
s.append(text(*m(44.5, 41.8), "processor", 21, anchor="middle", color=GREY))
for hx in (23.1, 80.2):
    cx, cy = m(hx, 52.2)
    s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{1.6 * SK:.1f}" fill="#fff" stroke="{GREY}" stroke-width="2.5"/>')
s.append(text(*m(79.0, 56.2), "hole", 19, color=GREY))
s.append(mrect(84, 42.5, 88.5, 47.5, stroke=GREY, sw=2))
s.append(text(*m(88.3, 41.2), "fan socket, not used", 19, anchor="end", color=GREY))
# strip, its holes, and the header pins
s.append(mrect(27.5, 46.6, 78.3, 66.5, stroke=INK, sw=3, fill="none", dash="10 7"))
for k in range(20):
    x = 77.0 - 2.54 * k
    for yy in (55.3, 57.8, 60.4, 62.9):
        cx, cy = m(x, yy)
        s.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="none" stroke="{LIGHT}" stroke-width="2"/>')
    for yy in (50.2, 52.7):
        cx, cy = m(x, yy)
        s.append(rect(cx - 9, cy - 9, 18, 18, stroke=INK, sw=2, fill="#E6E6E6"))
p1, p2 = m(77.0, 50.2), m(77.0, 52.7)
s.append(text(p1[0] + 9, p1[1] - 14, "pin 1", 19, 700, "end"))
s.append(text(p2[0] + 2, m(0, 56.4)[1], "2", 19, 700, "middle"))
# dimensions
a, bb = m(27.5, 68.6), m(78.3, 68.6)
s.append(wire([a, bb], INK, width=2))
s.append(wire([(a[0], a[1] - 10), (a[0], a[1] + 10)], INK, width=2))
s.append(wire([(bb[0], bb[1] - 10), (bb[0], bb[1] + 10)], INK, width=2))
s.append(text((a[0] + bb[0]) / 2, a[1] + 28, "about 51 mm (20 holes)", 21, anchor="middle"))
c1, c2 = m(81.5, 57), m(81.5, 66.5)
s.append(wire([c1, c2], INK, width=2))
s.append(wire([(c1[0] - 10, c1[1]), (c1[0] + 10, c1[1])], INK, width=2))
s.append(wire([(c2[0] - 10, c2[1]), (c2[0] + 10, c2[1])], INK, width=2))
s.append(text(c1[0] + 14, (c1[1] + c2[1]) / 2 + 8, "about 10 mm", 21))
e1, e2 = m(58.5, 43.7), m(58.5, 50.2)
s.append(wire([e1, e2], INK, width=2))
for e in (e1, e2):
    s.append(wire([(e[0] - 10, e[1]), (e[0] + 10, e[1])], INK, width=2))
s.append(text(e1[0] + 16, m(0, 45.9)[1], "about 6–7 mm to the pin row", 19))

# ---- notes ----
d.append(para(1200, 1700, 600,
    "<h3>Build</h3><ol>"
    "<li>Cut a 2 × 8 cm perfboard (16a) to 20 holes.</li>"
    "<li>Solder the 2×20 header (16b) under its two inner columns.</li>"
    "<li>Mark pin 1 on the strip and the board.</li>"
    "<li>Parts and wire ends go in the outer four columns. Pass each wire through a spare hole first.</li>"
    "<li>Meter 5 V to GND for a short before plugging it on.</li></ol>"))
d.append(para(1860, 1700, 620,
    "<h3>GPS</h3><ul>"
    "<li>Cut the 2.54 mm plugs off its cable; the 1.25 mm plug stays at the module. Cut the unused BOOT wire "
    "short and heat-shrink its end, so it can’t touch another wire or pad.</li>"
    "<li>Meter TX and PPS first: above 3.4 V, add 4.7 kΩ in series and 10 kΩ to GND.</li>"
    "<li>VCC takes 3.6–5.5 V: the 5 V strip, never 3.3 V.</li>"
    "<li>UART3 (uart3-m1 overlay): a forum report has a GPS working on it on the 5 Plus; not yet tried on the Max.</li></ul>"))
d.append(para(2540, 1700, 600,
    "<h3>LED and button</h3><ul>"
    "<li>The 3.3 V GPIO switches the 5 V LED through Q1: about 2.6 mA into the base. Measure the LED current on the bench.</li>"
    "<li>R2 keeps the LED off while the GPIO floats at boot.</li>"
    "<li>Button: turn on the internal pull-up on pin 26; it reads low when pressed.</li>"
    "<li>Check Q1’s E-B-C order with the meter’s diode test.</li></ul>"))
s.append(text(62, 2160, "Pin numbers are a suggestion from Orange Pi’s “OrangePi 5 Max v1.1 Pin Definition” chart; the BOM "
                        "doesn’t fix them. Check that the uart3-m1 overlay loads before soldering. Sketch positions are "
                        "estimated from Orange Pi’s photo. Sheet 2 of 2, 2026-12-06.", 19, color=GREY))

open("page2.html", "w").write(page(W, H, "".join(s), "".join(d)))
print("ok")
