"""Sheet 1: the whole prototype, every BOM part (except the printed housing) and where it connects."""
from common import *

W, H = 3200, 2200
P = "photos/"
svg, over, under = [], [], []

# ---- board photo (Orange Pi's top view, 1312 x 837 px); f() turns photo pixels into page pixels ----
S = 1000 / 1312
PR_Y, PR_H = 250, 452            # power row
CW, GAP, X0 = 262, 60, 320       # power box width, gap, first box x
centers = [X0 + i * (CW + GAP) + CW / 2 for i in range(6)]
BX = centers[5] - S * 470        # board x, so the last power box sits over the USB-C port
BY = 842


def f(px, py):
    return (BX + S * px, BY + S * py)


dc = f(470, 4)
usb = f(8, 445)
rtc = f(342, 506)
wifi = f(290, 797)
sd = f(1300, 640)
soc = f(800, 430)
board_bottom = BY + S * 837
# add-on board (16): over the header's 20 columns (pin pitch 35.3 photo px = 2.54 mm), from just above
# the header to about 10 mm (139 photo px) past the board's edge, which is the photo's bottom edge
st_l, st_t = f(437, 700)
st_r, st_b = f(1143, 837 + 139)

# ---- title ----
svg.append(text(70, 98, "Design 1 prototype: wiring overview", 46, 700))
svg.append(text(70, 146, "Windshield unit on a USB-C power bank, Wi-Fi only. Numbers are items in "
                         "Design_1_Prototype_BOM.pdf. The 3D-printed housing is left out.", 24))
svg.append(legend(2700, 66))

# ---- power row ----
over.append(group(X0 + 2 * (CW + GAP) - 22, PR_Y - 26, 4 * CW + 3 * GAP + 44, PR_H + 92,
                  "13  Converter kit and 14  fuse, inside the housing: 20 V in, 5 V at up to 5 A out"))
over.append(pbox(60, PR_Y + 70, X0 - 120, 290, "", "Car’s USB-C port", "",
                 "or 12 V socket + USB-C car charger. Charges the bank while driving. Not on this BOM.", dashed=True))
pw = [
    ("11", "Power bank", "UGREEN Nexode 25,000 mAh, 145 W",
     "Gives 20 V over USB-C PD. Sits by the car’s port, out of the sun; comes inside after each shift.", "bank0.jpg"),
    ("12", "USB-C cable", "Anker 240 W, 6 ft, right-angle",
     "Bank → trigger board at 20 V, under 1 A. Taped along the dash and windshield edge.", "cable0.jpg"),
    ("13a", "Trigger board", "AITRIP USB-C PD, set to 20 V",
     "Asks the bank for 20 V. Socket at the housing wall; out on a VBUS / GND screw terminal.", "trigger4.jpg"),
    ("14", "2 A fuse", "VANSIHO holder + Bussmann ATM-2",
     "+ side only: trigger VBUS → converter’s red input. Keep the 3 A fuses for LTE.", "fuseholder0.jpg"),
    ("13b", "Buck converter", "PlusRoc 8–32 V → 5 V, 5 A",
     "In: red +, black −. Out: yellow +, black − (per its label). No reverse-polarity protection.", "buck.jpg"),
    ("13c", "USB-C lead", "18 AWG, 6 A, 1 ft",
     "Soldered to the converter’s output; plugs into the board’s USB-C power port (5 V only).", "lead1.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(pw):
    over.append(pbox(X0 + i * (CW + GAP), PR_Y, CW, PR_H, n, t, s_, note, P + img, imgh=150))

ay = PR_Y + 16 + 75   # middle of the photos
svg.append(wire([(X0 - 60, ay), (X0, ay)], "cable", dash="10 8"))
for i, col in enumerate(["v20", "v20", "v20", "v20", "v5"]):
    x1 = X0 + i * (CW + GAP) + CW
    svg.append(wire([(x1, ay), (x1 + GAP, ay)], col, width=6))
for i, t in ((1, "20 V"), (5, "5 V")):
    over.append(label(X0 + i * (CW + GAP) - GAP / 2, ay + 34, t, size=19))
# ground skips the fuse
gx1 = X0 + 2 * (CW + GAP) + CW * 0.72
gx2 = X0 + 4 * (CW + GAP) + CW * 0.28
gy = PR_Y + PR_H + 18
svg.append(wire([(gx1, PR_Y + PR_H), (gx1, gy), (gx2, gy), (gx2, PR_Y + PR_H)], "gnd", width=6))
over.append(label((gx1 + gx2) / 2, gy + 24, "GND, not fused", size=19))
# lead into the board's USB-C port
lx = centers[5]
svg.append(wire([(lx, PR_Y + PR_H), (lx, dc[1] + 6)], "v5", width=7, under=True))
over.append(label(lx - 16, (PR_Y + PR_H + BY) / 2 + 14, "5 V, up to 5 A", align="r", size=19))

# ---- board ----
under.append(f'<img class="abs" src="{P}opi.jpg" style="left:{BX}px;top:{BY}px;width:1000px">')
svg.append(text(BX + 1000, BY - 18, "1  Orange Pi 5 Max, 6 GB (RK3588)", 26, 700, "end"))
for col, w_ in (("#fff", 7), (INK, 3)):
    svg.append(rect(st_l, st_t, st_r - st_l, st_b - st_t, stroke=col, sw=w_, fill="none",
                    dash=None if col == "#fff" else "12 7"))
over.append(label((st_l + st_r) / 2, st_t - 22, "16  Add-on board on the 40-pin header (sheet 2)", boxed=True, size=19, bold=True))
over.append(label((st_l + st_r) / 2, (board_bottom + st_b) / 2, "hangs about 10 mm past the edge", size=19))

# ---- checklist (left column) ----
LC_Y = BY - 10
checks = [
    "Trigger board: set 20 V on its switches and meter the output before wiring the converter.",
    "Converter: meter 5.0–5.25 V and check polarity before the board goes on. Never wire 20 V to the board.",
    "Screw terminal: clamp the converter’s input wires bare, twisted and untinned.",
    "RTC battery: check which socket pin is +; the listing says the leads may be reversed.",
    "GPS: TX and PPS should read 3.3 V. Above 3.4 V, add a 4.7 kΩ / 10 kΩ divider.",
    "Wi-Fi socket: confirm it takes u.FL (IPEX-1) before sticking the antenna down.",
    "2N3904: check E-B-C order with the meter’s diode test before soldering.",
    "Add-on board: meter 5 V to GND for a short and line up pin 1 before plugging it on.",
    "Bench: boots and runs an hour on the 2 A fuse without blowing it.",
]
lis = "".join(f"<li>{nb(esc(c))}</li>" for c in checks)
over.append(f'<div class="bx" style="left:60px;top:{LC_Y}px;width:720px;height:700px;padding:22px 26px">'
            f'<div style="font-size:26px;font-weight:700">Before the first power-up</div>'
            f'<ol style="margin:14px 0 0 0;padding-left:28px;font-size:20.5px;line-height:1.38">'
            f'{lis.replace("<li>", "<li style=margin-bottom:11px>")}</ol></div>')

# ---- left column: RTC battery, camera, Wi-Fi antenna ----
LX, LW, LH = 840, 740, 220
y_rtc, y_cam, y_wifi = LC_Y, LC_Y + 240, LC_Y + 480
over.append(pbox(LX, y_rtc, LW, LH, "4", "RTC battery", "CR2032 with Molex 51021 plug",
                 "Plugs into the board’s RTC socket (3 V, 2-pin 1.25 mm). Keeps the clock running while the unit is off.",
                 P + "rtc.jpg", imgh=186, horizontal=True, imgw=200))
over.append(pbox(LX, y_cam, LW, LH, "5", "USB camera", "Arducam 12 MP (B0433), 110° lens",
                 "Its 1 m cable plugs into a USB-A port; coil the spare. 1080p at 30 fps through the housing’s front window.",
                 P + "cam0.jpg", imgh=186, horizontal=True, imgw=230))
over.append(pbox(LX, y_wifi, LW, LH, "7", "Wi-Fi antenna", "Tenmory dual-band, u.FL (pair)",
                 "Clips onto the board’s Wi-Fi 6E antenna socket, stuck inside the housing. The second one is a spare.",
                 P + "wifi0.jpg", imgh=186, horizontal=True, imgw=230))
ex = LX + LW
rtc_y = f(0, 322)[1]
svg.append(wire([(ex, y_rtc + 110), (ex + 40, y_rtc + 110), (ex + 40, rtc_y), (rtc[0], rtc_y), (rtc[0], rtc[1] - 4)],
                "cable", width=5, under=True))
over.append(label(rtc[0] + 14, rtc_y - 30, "RTC socket", align="l", boxed=True, size=19))
svg.append(wire([(ex, usb[1]), (usb[0] + 4, usb[1])], "cable", width=5, under=True))
over.append(label((ex + BX) / 2, usb[1] - 20, "USB-A", size=19))
wy = y_wifi + LH - 40
svg.append(wire([(ex, wy), (wifi[0], wy), (wifi[0], wifi[1] + 4)], "cable", width=5, under=True))
over.append(label((ex + wifi[0]) / 2, wy + 22, "Wi-Fi antenna socket", size=19))

# ---- right column: heatsinks, microSD ----
RX, RW = 2790, 370
over.append(pbox(RX, LC_Y, RW, 330, "2", "Heatsinks", "eleUniverse N515 kit",
                 "Three stick-on heatsinks go on the chips; the kit’s chart shows which ones on the Max.",
                 P + "heatsinks.jpg", imgh=120))
over.append(pbox(RX, LC_Y + 355, RW, 345, "3", "microSD card", "SanDisk High Endurance 128 GB",
                 "Goes in the slot on the underside of the board, at this edge. OS, video and upload queue.",
                 P + "sd0.jpg", imgh=110))
svg.append(wire([(RX, LC_Y + 120), soc], INK, width=2.5, under=True))
svg.append(dot(*soc, INK, r=6))
svg.append(wire([(RX, sd[1]), (sd[0], sd[1])], INK, width=2.5, under=True))

# ---- bottom row ----
BR_Y, BR_H = 1730, 380
over.append(f'<div class="glab" style="left:44px;top:{BR_Y - 44}px">Supplies used along the wiring</div>')
sup = [
    ("16", "Add-on board", "ELEGOO perfboard + ZDE 2×20 header",
     "Plugs onto the whole header; every wire here and the LED circuit solder to it.", "addon0.jpg"),
    ("10", "Jumper wires", "ELEGOO, 120 pieces",
     "Bench only. With both plugs cut off, four make the button’s leads.", "jumper2.jpg"),
    ("15", "Heat shrink", "MILAPEAK, adhesive-lined",
     "Over the fuse and lead joins and the wire joints at the button.", "shrink0.jpg"),
    ("9a", "Suction cup", "RAM Twist-Lock, RAP-224-1U",
     "The housing’s mount plate screws onto it. Twist to fix or release; no adhesive.", "ram0.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(sup):
    over.append(pbox(60 + i * 258, BR_Y, 242, BR_H, n, t, s_, note, P + img, imgh=110))

GPSX, GPSW = 1120, 400
GX = 1580
FANX, FANW = 2640, 510
over.append(pbox(GPSX, BR_Y, GPSW, BR_H, "6", "GPS module", "Beitian BE-280, u-blox M10",
                 "On the housing roof, antenna up. Its cable’s far end is soldered to the add-on board.",
                 P + "gps0.jpg", imgh=140))
over.append(group(GX - 18, BR_Y - 22, 3 * 320 + 2 * 20 + 36, BR_H + 40, "8  Status LED and shutdown button"))
led = [
    ("8b", "2N3904 transistor", "Chanzon, 100-pack",
     "On the add-on board. Lets a 3.3 V GPIO switch the 5 V LED: LED − to collector.", "npn1.jpg"),
    ("8c", "Resistors", "ELEGOO kit, 1/4 W 1%",
     "On the add-on board. 1 kΩ GPIO to base; 10 kΩ base to GND keeps the LED off at boot.", "res.jpg"),
    ("8a", "Button with LED", "uxcell 12 mm, 3–6 V blue LED",
     "Press for a safe shutdown. The ring LED shows recording, GPS fix and upload state.", "button0.jpg"),
]
for i, (n, t, s_, note, img) in enumerate(led):
    over.append(pbox(GX + i * 340, BR_Y, 320, BR_H, n, t, s_, note, P + img, imgh=110))
over.append(pbox(FANX, BR_Y, FANW, BR_H, "2", "5 V fan", "3010 fan from the same N515 kit",
                 "In the lid. The seller says it runs slowly on the board’s own fan socket, so its plug is cut off and "
                 "the wires soldered to the add-on board at pins 4 (5 V) and 6 (GND): full speed all the time.",
                 P + "fan.jpg", imgh=140))

# cables from the add-on board down to the parts
gps_x, btn_x, fan_x = st_l + 50, GX + 2 * 340 + 160, st_r - 40
svg.append(wire([(gps_x, st_b), (gps_x, 1650), (GPSX + GPSW / 2, 1650), (GPSX + GPSW / 2, BR_Y)], "cable", width=7))
over.append(label(GPSX + GPSW / 2 + 16, 1628, "5 wires: 5 V, GND, TX, RX, PPS", align="l", size=19))
svg.append(wire([(btn_x, st_b), (btn_x, BR_Y)], "cable", width=7))
over.append(label(btn_x + 14, BR_Y - 60, "4 wires", align="l", size=19))
svg.append(wire([(fan_x, st_b), (fan_x, 1660), (FANX + 200, 1660), (FANX + 200, BR_Y)], "cable", width=7))
over.append(label(FANX + 214, 1690, "2 wires", align="l", size=19))

# ---- footer ----
svg.append(text(62, 2160, "Photos are from each part’s Amazon listing; the board photo is from Orange Pi’s official listing "
                          "of the same board. Positions on it are approximate. Sheet 1 of 2, 2026-12-06.", 19, color=GREY))

open("page1.html", "w").write(page(W, H, "".join(svg), "".join(over), "".join(under)))
print("ok", round(BX), BY, round(board_bottom), round(st_l), round(st_r), round(st_b), btn_x)
