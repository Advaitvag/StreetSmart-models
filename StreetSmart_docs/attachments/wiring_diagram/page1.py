"""Page 1: the whole prototype, every BOM part (except the printed housing) and where it connects."""
from common import *

W, H = 3200, 2200
P = "photos/"

# ---- board placement (photo is 1312 x 837, top view) ----
S = 1000 / 1312
PR_Y, PR_H = 250, 452            # power row
CW, GAP, X0 = 262, 60, 320       # power card width, gap, first card x
centers = [X0 + i * (CW + GAP) + CW / 2 for i in range(6)]
BX = centers[5] - S * 470        # board x so the last power card sits over the USB-C port
BY = 842


def f(px, py):
    return (BX + S * px, BY + S * py)


def pin(n):
    c = (n - 1) // 2
    x = BX + S * (1125 - 35.26 * c)
    y = BY + S * (745 if n % 2 else 800)
    return (x, y)


dc = f(470, 4)
usb = f(8, 445)
rtc = f(342, 506)
rtc_route_y = f(0, 322)[1]
wifi = f(290, 797)
sd = f(1300, 640)
soc = f(800, 430)
hdr_tl, hdr_br = f(440, 712), f(1146, 832)
board_bottom = BY + S * 837

body = []
svg = [svg_open(W, H)]

# ---- header ----
body.append('<h1 style="left:70px;top:52px">StreetSmart Design 1 prototype: how every part connects</h1>')
body.append('<div class="lede" style="left:72px;top:134px;width:1950px">Windshield unit on a USB-C power bank, Wi-Fi only. '
            'Numbers match the items in the Prototype BOM (checked 2026-12-05). The 3D-printed housing is left out.</div>')
body.append(legend(2150, 62))

# ---- power row ----
body.append(f'<div class="group" style="left:{X0 + 2 * (CW + GAP) - 22}px;top:{PR_Y - 26}px;width:{4 * CW + 3 * GAP + 44}px;height:{PR_H + 62}px"></div>')
body.append(f'<div class="glabel" style="left:{X0 + 2 * (CW + GAP) + 6}px;top:{PR_Y - 39}px">13 Converter kit + 14 fuse · inside the housing · 20 V in, 5 V at up to 5 A out</div>')

body.append(f'<div class="ghost" style="left:60px;top:{PR_Y + 70}px;width:{X0 - 60 - 60}px;height:290px">'
            '<div style="font-size:24px;font-weight:700;color:#3d4653;line-height:1.2">Car’s USB-C port</div>'
            '<div style="font-size:19px;margin-top:10px;line-height:1.38">or 12 V socket + USB-C car charger. Charges the bank while driving. Not on this BOM.</div></div>')

pw = [
    ("11", "Power bank", "UGREEN Nexode 25,000 mAh, 145 W",
     "Gives <em>20 V</em> over USB-C PD. Sits by the car’s port, out of the sun; comes inside after each shift.", "bank0.jpg"),
    ("12", "USB-C cable", "Anker 240 W, 6 ft, right-angle",
     "Bank → trigger board at 20 V, under 1 A. Taped along the dash and windshield edge.", "cable0.jpg"),
    ("13a", "Trigger board", "AITRIP USB-C PD, set to 20 V",
     "Asks the bank for 20 V. Socket at the housing wall; out on a <em>VBUS / GND</em> screw terminal.", "trigger4.jpg"),
    ("14", "2 A fuse", "VANSIHO holder + Bussmann ATM-2",
     "+ side only: trigger VBUS → converter’s <em>red</em> input. Keep the 3 A fuses for LTE.", "fuseholder0.jpg"),
    ("13b", "Buck converter", "PlusRoc 8–32 V → 5 V, 5 A",
     "In: red +, black −. Out: <em>yellow +</em>, black − (per its label). No reverse-polarity protection.", "buck.jpg"),
    ("13c", "USB-C lead", "18 AWG, 6 A, 1 ft",
     "Soldered to the converter’s output; plugs into the board’s <em>USB-C power port</em> (5 V only).", "lead1.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(pw):
    x = X0 + i * (CW + GAP)
    body.append(card(x, PR_Y, CW, PR_H, n, t, s_, note, P + img, imgh=150))

ay = PR_Y + 16 + 75   # arrow height: middle of the photos
svg.append(wire([(X0 - 60 + 4, ay), (X0 - 4, ay)], "chg", width=6, dash="2 10", arrow=True, halo=False))
arrow_cols = ["v20", "v20", "v20", "v20", "v5"]
for i, col in enumerate(arrow_cols):
    x1 = X0 + i * (CW + GAP) + CW + 4
    svg.append(wire([(x1, ay), (x1 + GAP - 8, ay)], col, width=8, arrow=True))
body.append(pill(X0 + CW + GAP / 2, ay + 44, "20 V", C["v20"], size=17))
body.append(pill(X0 + 2 * CW + GAP * 1.5, ay + 44, "20 V", C["v20"], size=17))
body.append(pill(X0 + 5 * CW + GAP * 4.5, ay + 44, "5 V", C["v5"], size=17))
# heat-shrink joints: fuse lead -> converter input, converter output -> USB-C lead
body.append(tag(X0 + 4 * CW + GAP * 3.5, ay - 38, "15"))
body.append(tag(X0 + 5 * CW + GAP * 4.5, ay - 38, "15"))
# ground skips the fuse
gx1 = X0 + 2 * (CW + GAP) + CW * 0.72
gx2 = X0 + 4 * (CW + GAP) + CW * 0.28
gy = PR_Y + PR_H + 16
svg.append(wire([(gx1, PR_Y + PR_H - 2), (gx1, gy), (gx2, gy), (gx2, PR_Y + PR_H - 2)], "gnd", width=6, end_dot=False))
body.append(pill((gx1 + gx2) / 2, gy, "GND, not fused", C["gnd"], size=16))
# lead into the board's USB-C port
lx = centers[5]
svg.append(wire([(lx, PR_Y + PR_H - 2), (lx, dc[1] + 6)], "v5", width=9))
body.append(pill(lx - 16, (PR_Y + PR_H + BY) / 2 + 14, "5 V, up to 5 A", C["v5"], align="r", size=18))

# ---- board ----
body.append(f'<img class="abs" src="{P}opi.jpg" style="left:{BX}px;top:{BY}px;width:1000px;z-index:1;border-radius:10px;'
            'box-shadow:0 12px 36px rgba(20,30,50,.18)">')
body.append(f'<div class="abs" style="left:{BX + 1000}px;top:{BY - 66}px;transform:translateX(-100%);z-index:4;display:flex;align-items:center;gap:12px;'
            f'background:{NAVY};color:#fff;border-radius:999px;padding:8px 22px 8px 8px;white-space:nowrap">'
            f'<span class="badge" style="background:#fff;color:{NAVY}">1</span>'
            '<span style="font-size:25px;font-weight:700">Orange Pi 5 Max, 6 GB (RK3588)</span></div>')
# header outline
svg.append(f'<rect x="{hdr_tl[0]:.1f}" y="{hdr_tl[1]:.1f}" width="{hdr_br[0] - hdr_tl[0]:.1f}" height="{hdr_br[1] - hdr_tl[1]:.1f}" rx="10" '
           f'fill="none" stroke="#fff" stroke-width="9"/><rect x="{hdr_tl[0]:.1f}" y="{hdr_tl[1]:.1f}" width="{hdr_br[0] - hdr_tl[0]:.1f}" '
           f'height="{hdr_br[1] - hdr_tl[1]:.1f}" rx="10" fill="none" stroke="{NAVY}" stroke-width="4" stroke-dasharray="12 7"/>')
body.append(pill((hdr_tl[0] + hdr_br[0]) / 2, hdr_tl[1] - 26, "40-pin header · pin-by-pin wiring on page 2", NAVY, size=17))

# ---- checklist (left column) ----
LC_Y = BY - 10
checks = [
    "<b>Trigger board:</b> set 20 V on its switches and meter the output before wiring the converter.",
    "<b>Converter:</b> meter 5.0–5.25 V and check polarity before the board goes on. Never wire 20 V to the board.",
    "<b>Screw terminal:</b> clamp the converter’s input wires bare, twisted and untinned.",
    "<b>RTC battery:</b> check which socket pin is +; the listing says the leads may be reversed.",
    "<b>GPS:</b> TX and PPS should read 3.3 V. Above 3.4 V, add a 4.7 kΩ / 10 kΩ divider.",
    "<b>Wi-Fi socket:</b> confirm it takes u.FL (IPEX-1) before sticking the antenna down.",
    "<b>2N3904:</b> check E-B-C order with the meter’s diode test before soldering.",
    "<b>Bench:</b> boots and runs an hour on the 2 A fuse without blowing it.",
]
lis = "".join(f'<li style="margin:0 0 13px 0">{nb(c)}</li>' for c in checks)
body.append(f'<div class="card" style="left:60px;top:{LC_Y}px;width:720px;height:700px;padding:26px 30px;border-left:8px solid {C["v20"]}">'
            f'<div style="font-size:28px;font-weight:800;color:{NAVY}">Before the first power-up</div>'
            f'<ol style="margin:16px 0 0 0;padding-left:30px;font-size:20.5px;line-height:1.38;color:#2B3442">{lis}</ol></div>')

# ---- left cards: RTC, camera, Wi-Fi ----
LX, LW, LH = 840, 740, 220
y_rtc, y_cam, y_wifi = LC_Y, LC_Y + 240, LC_Y + 480
body.append(card(LX, y_rtc, LW, LH, "4", "RTC battery", "CR2032 with Molex 51021 plug",
                 "Plugs into the board’s <em>RTC socket</em> (3 V, 2-pin 1.25 mm). Keeps the clock running while the unit is off.",
                 P + "rtc.jpg", imgh=186, horizontal=True, imgw=200))
body.append(card(LX, y_cam, LW, LH, "5", "USB camera", "Arducam 12 MP (B0433), 110° lens",
                 "Its 1 m cable plugs into a <em>USB-A port</em>; coil the spare. 1080p at 30 fps through the housing’s front window.",
                 P + "cam0.jpg", imgh=186, horizontal=True, imgw=230))
body.append(card(LX, y_wifi, LW, LH, "7", "Wi-Fi antenna", "Tenmory dual-band, u.FL (pair)",
                 "Clips onto the board’s <em>Wi-Fi 6E antenna socket</em>, stuck inside the housing. The second one is a spare.",
                 P + "wifi0.jpg", imgh=186, horizontal=True, imgw=230))
ex = LX + LW
r1 = y_rtc + 110
svg.append(wire([(ex, r1), (ex + 40, r1), (ex + 40, rtc_route_y), (rtc[0], rtc_route_y), (rtc[0], rtc[1] - 4)], "bat", width=7))
body.append(pill((ex + 40 + rtc[0]) / 2 + 20, rtc_route_y, "RTC socket", C["bat"], size=17))
svg.append(wire([(ex, usb[1]), (usb[0] + 4, usb[1])], "usb", width=9))
body.append(pill(ex + 58, usb[1], "USB-A", C["usb"], size=17))
wy = y_wifi + LH - 40
svg.append(wire([(ex, wy), (wifi[0], wy), (wifi[0], wifi[1] + 4)], "rf", width=7, dash="12 8"))
body.append(pill((ex + wifi[0]) / 2 + 10, wy, "Wi-Fi antenna socket", C["rf"], size=17))

# ---- right column: heatsinks, microSD ----
RX, RW = 2790, 370
body.append(card(RX, LC_Y, RW, 330, "2", "Heatsinks", "eleUniverse N515 kit",
                 "Three stick-on heatsinks go on the chips; the kit’s chart shows which ones on the Max.",
                 P + "heatsinks.jpg", imgh=120))
body.append(card(RX, LC_Y + 355, RW, 345, "3", "microSD card", "SanDisk High Endurance 128 GB",
                 "Goes in the slot on the <em>underside</em> of the board, at this edge. OS, video and upload queue.",
                 P + "sd0.jpg", imgh=110))
svg.append(wire([(RX, LC_Y + 120), soc], "ptr", width=4, dash="3 9", arrow=True, halo=True, r=0))
svg.append(wire([(RX, sd[1]), (sd[0] - 2, sd[1])], "ptr", width=7, dash="2 10"))

# ---- bottom row ----
BR_Y = board_bottom + 215
BR_H = 410
body.append(f'<div class="glabel" style="left:60px;top:{BR_Y - 40}px">Supplies used along the wiring</div>')
sup = [
    ("9", "VHB tape", "3M 5952, 1 in × 15 ft", "Sticks the mount plate to the windshield.", "vhb0.jpg"),
    ("10", "Jumper wires", "ELEGOO, 120 pieces",
     "LED and button leads: cut a female-female jumper in half, solder the cut end to the part, plug the other end on the header.", "jumper2.jpg"),
    ("15", "Heat shrink", "MILAPEAK, adhesive-lined",
     "Over every solder joint: fuse and lead joins, the 5 V splice, the LED transistor and resistors.", "shrink0.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(sup):
    body.append(card(60 + i * 340, BR_Y, 320, BR_H, n, t, s_, note, P + img, imgh=120))

GPSX, GPSW = 1120, 400
GX = 1580
FANX, FANW = 2640, 510
body.append(card(GPSX, BR_Y, GPSW, BR_H, "6", "GPS module", "Beitian BE-280, u-blox M10",
                 "On the housing roof, antenna up. Its cable ends in 2.54 mm plugs for the header; 5 V is shared with the LED.",
                 P + "gps0.jpg", imgh=150))
body.append(f'<div class="group" style="left:{GX - 18}px;top:{BR_Y - 22}px;width:{3 * 320 + 2 * 20 + 36}px;height:{BR_H + 40}px"></div>')
body.append(f'<div class="glabel" style="left:{GX + 4}px;top:{BR_Y - 40}px">8 Status LED + shutdown button</div>')
led = [
    ("8a", "Button with LED", "uxcell 12 mm, 3–6 V blue LED",
     "Press for a safe shutdown. The ring LED shows recording, GPS fix and upload state.", "button0.jpg"),
    ("8b", "2N3904 transistor", "Chanzon, 100-pack",
     "Lets a 3.3 V GPIO switch the 5 V LED: LED − to collector, emitter to GND.", "npn1.jpg"),
    ("8c", "Resistors", "ELEGOO kit, 1/4 W 1%",
     "1 kΩ from the GPIO to the base. 10 kΩ base to GND keeps the LED off at boot.", "res.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(led):
    body.append(card(GX + i * 340, BR_Y, 320, BR_H, n, t, s_, note, P + img, imgh=120))
body.append(card(FANX, BR_Y, FANW, BR_H, "2", "5 V fan", "3010 fan from the same N515 kit",
                 "Its plug goes on header <em>pins 4 (5 V) and 6 (GND)</em>, where it runs at full speed all the time.",
                 P + "fan.jpg", imgh=150))

hb = hdr_br[1]
gps_land = pin(35)[0]          # GPS uses pins 31-39 (odd row); 5 V comes from pin 2 through the splice
led_land = pin(30)[0]          # LED + button use pins 26-34 (even row)
ya, yb = BR_Y - 128, BR_Y - 76
gpx = GPSX + GPSW / 2
svg.append(bundle([(gpx, BR_Y), (gpx, ya), (gps_land, ya), (gps_land, hb + 2)], ["v5", "gnd", "uart", "uart", "gpio"], gap=10, width=5, end_dot=False))
body.append(pill((gpx + gps_land) / 2, ya, "5 V · GND · TX/RX · PPS", C["uart"], size=17))
lbx = GX + 500
svg.append(bundle([(lbx, BR_Y - 22), (lbx, yb), (led_land, yb), (led_land, hb + 2)], ["v5", "gnd", "gpio", "gpio", "gnd"], gap=10, width=5, end_dot=False))
body.append(pill((lbx + led_land) / 2, yb, "5 V · GND · 2 GPIO", C["gpio"], size=17))
p4, p6 = pin(4), pin(6)
fx = FANX + 70
svg.append(wire([(fx + 14, BR_Y), (fx + 14, BR_Y - 44), (p4[0], BR_Y - 44), (p4[0], p4[1])], "v5", width=6, dot_r=6))
svg.append(wire([(fx, BR_Y), (fx, BR_Y - 58), (p6[0], BR_Y - 58), (p6[0], p6[1])], "gnd", width=6, dot_r=6))
body.append(pill((fx + p4[0]) / 2 + 6, BR_Y - 51, "pins 4 + 6", C["v5"], size=17))

# ---- footer ----
body.append(f'<div class="foot" style="left:62px;top:{BR_Y + BR_H + 34}px;width:3080px">'
            'Photos are from each part’s Amazon listing; the board photo is from Orange Pi’s official listing of the same board. '
            'Wiring follows Design_1_Hardware_BOM.md. Page 2 has the pin-by-pin header wiring and the LED circuit.</div>')

svg.append("</svg>")
open("page1.html", "w").write(page(W, H, "\n".join(body) + "\n".join(svg)))
print("ok", BX, BY, board_bottom, BR_Y)
