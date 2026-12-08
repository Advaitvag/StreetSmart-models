"""Sheet 1: the whole unit's software, power-on to shutdown, as six rows that run side by side."""
from flow_common import *

W, H = 3200, 2200
svg, over = [], []

LX, LW = 60, 380                 # left column: the hardware part each row starts from
X0, CW, GAP = 500, 320, 40       # six step columns
RX, RW = 2680, 470               # right column: microSD, antenna, server
BH = 170                         # step height
LANE = 235


def cx(i):
    return X0 + i * (CW + GAP)


def span(i, j):
    """x and width of a box covering columns i..j."""
    return cx(i), cx(j) + CW - cx(i)


def yt(k):
    return 470 + k * LANE


def by(k):
    return yt(k) + 44


def my(k):
    return by(k) + BH / 2


def bb(k):
    return by(k) + BH


def mid(i):
    return cx(i) + CW / 2


def chain(k, cols, color, y=None):
    """Arrows between neighbouring boxes of one row."""
    y = my(k) if y is None else y
    return "".join(arrow([(cx(a) + CW, y), (cx(b), y)], color) for a, b in zip(cols, cols[1:]))


def row_title(k, s):
    svg.append(text(LX, yt(k) + 32, s, 24, 700))


# ---- title ----
svg.append(text(70, 98, "Design 1 prototype: software flow", 46, 700))
svg.append(text(70, 146, "What the code on the Orange Pi 5 Max (1) does, from power-on to shutdown. Rows 1–6 run "
                         "side by side during the shift. Numbers are items in Design_1_Prototype_BOM.pdf. "
                         "Sheet 2 shows row 2 in detail.", 24))
svg.append(flegend(2700, 52))

# ---- at power-on ----
SY, SH = 286, 140
svg.append(text(LX, 266, "At power-on", 26, 700))
over.append(box(LX, SY, LW, SH, "Power on", "The bank’s cable is plugged in (11–13). The board starts by itself."))
start = [
    ("Boot Linux", "From the microSD card (3)."),
    ("Set the clock", "From the RTC battery (4), until the GPS gives time (row 3)."),
    ("Self-check", "Camera, GPS, free space. A failure goes in the health log and shows on the LED."),
    ("Load the models", "One .rknn file per NPU core. A new model is used only if its checksum matches."),
    ("Start rows 1–6", "They run side by side until shutdown (bottom row)."),
]
for i, (t, n) in enumerate(start):
    over.append(box(cx(i), SY, CW, SH, t, n))
svg.append(arrow([(LX + LW, SY + SH / 2), (cx(0), SY + SH / 2)], "seq"))
svg.append(chain(None, range(5), "seq", SY + SH / 2))

over.append(box(cx(5), SY, RX + RW - cx(5), SH, "How the rows run",
                "Each row is its own Linux service (systemd). One that crashes is restarted on its own and the "
                "crash goes in the health log; the others keep running."))

# ---- right column: microSD (rows 1-2), antenna (row 5), server (row 6) ----
SD_Y, SD_B = by(0), bb(1)
over.append(pbox(RX, SD_Y, RW, SD_B - SD_Y, "3", "microSD card", "SanDisk High Endurance 128 GB",
                 "Video files (about 1.8 GB/h; 128 GB holds about 6 shifts), the GPS log, the record queue "
                 "and the health log. Records are written so a power cut can’t corrupt them. Old video is deleted only once "
                 "uploaded or past the retention limit.",
                 P + "sd0.jpg", imgh=120))

# ---- row 1: camera and recording ----
row_title(0, "1  Camera and recording")
over.append(hwbox(LX, by(0), LW, BH, "5", "USB camera", "Arducam B0433, 110° lens", "cam0.jpg"))
cam = [
    ("Read the camera", "MJPEG, 1920×1080, 30 fps, over USB (V4L2)."),
    ("Decode", "JPEG to raw frames on the RK3588’s hardware decoder."),
    ("Frame buffer", "The last few frames in RAM, each stamped with the clock (GPS time, row 3)."),
    ("Encode", "H.265 at about 4 Mbps on the hardware encoder, with a keyframe every second."),
    ("Write video files", "Fragmented MP4: 1-minute files written in 1 s chunks, each flushed to the card (fsync)."),
]
for i, (t, n) in enumerate(cam):
    over.append(box(cx(i), by(0), CW, BH, t, n))
svg.append(arrow([(LX + LW, my(0)), (cx(0), my(0))], "frame"))
svg.append(chain(0, range(5), "frame"))
svg.append(arrow([(cx(4) + CW, my(0)), (RX, my(0))], "frame"))
# frame buffer -> gate
fy = yt(1) + 20
svg.append(arrow([(cx(2) + 80, bb(0)), (cx(2) + 80, fy), (mid(0), fy), (mid(0), by(1))], "frame"))
over.append(label((mid(0) + cx(2) + 80) / 2, fy - 16, "1 frame in 6", size=18))

# ---- row 2: detection ----
row_title(1, "2  Detection (sheet 2)")
over.append(hwbox(LX, by(1), LW, BH, "1", "NPU in the RK3588", "3 cores, 6 TOPS INT8",
                  extra="Core 0: potholes. Core 1: road. Core 2: faces and vehicles."))
det = {
    0: ("Gate", "Only while moving (GPS speed ≥ 3 mph) and below heat limit 2 (row 4). About 5 fps."),
    1: ("Find potholes", "YOLO26 boxes on core 0, from every frame the gate lets through."),
    2: ("Follow each pothole", "A tracker links boxes across frames, so one pothole makes one record."),
    4: ("Road share, then blur", "Best frame only. Core 1: road share of the pothole. Core 2: faces and vehicles; "
                                 "if that fails twice, no images."),
    5: ("Place and save", "Position pushed ahead to the pothole. Record, blurred crop and frame go in the queue."),
}
for i, (t, n) in det.items():
    over.append(box(cx(i), by(1), CW, BH, t, n))
s_, h_ = diamond(mid(3), my(1), CW, BH, "Pothole out of view?")
svg.append(s_)
over.append(h_)
svg.append(arrow([(cx(0) + CW, my(1)), (cx(1), my(1))], "frame"))
svg.append(arrow([(cx(1) + CW, my(1)), (cx(2), my(1))], "rec"))
svg.append(arrow([(cx(2) + CW, my(1)), (cx(3), my(1))], "rec"))
svg.append(arrow([(cx(3) + CW, my(1)), (cx(4), my(1))], "rec"))
over.append(label(cx(3) + CW + 20, my(1) - 20, "Yes", size=18))
svg.append(arrow([(cx(4) + CW, my(1)), (cx(5), my(1))], "rec"))
svg.append(arrow([(cx(5) + CW, my(1)), (RX, my(1))], "rec"))
ly = yt(1) + 22
svg.append(arrow([(mid(3), by(1)), (mid(3), ly), (cx(2) + 240, ly), (cx(2) + 240, by(1))], "seq"))
over.append(label(mid(3) + 14, ly - 4, "No: next frame", align="l", size=18))

# ---- row 3: GPS and clock ----
row_title(2, "3  GPS and clock")
over.append(hwbox(LX, by(2), LW, BH, "6", "GPS module", "BE-280 on UART3, PPS on pin 35", "gps0.jpg"))
gx, gw = span(0, 1)
over.append(box(gx, by(2), gw, BH, "Read the GPS, keep the time",
                "UART3, 10 times a second: position, speed and heading (gpsd). The pulse on pin 35 (PPS) "
                "holds the system clock on GPS time (chrony), so video and GPS share one clock. "
                "Everything is logged."))
svg.append(arrow([(LX + LW, my(2)), (gx, my(2))], "gps"))
svg.append(arrow([(mid(0), by(2)), (mid(0), bb(1))], "gps"))
over.append(label(mid(0) + 12, (by(2) + bb(1)) / 2, "position, speed, heading", align="l", size=18))
GLX = RX + 40
svg.append(arrow([(gx + gw, my(2)), (GLX, my(2)), (GLX, SD_B)], "gps"))
over.append(label(cx(3), my(2) - 18, "GPS log", size=18))

# ---- row 4: heat protection ----
row_title(3, "4  Heat protection")
over.append(hwbox(LX, by(3), LW, BH, "", "Temperature sensors", "inside the RK3588",
                  extra="The fan (2) isn’t under software control: it runs at full speed all the time."))
over.append(box(cx(0), by(3), CW, BH, "Check the temperature",
                "Every 5 s, against three limits set in the summer heat test."))
hx, hw = span(1, 3)
over.append(box(hx, by(3), hw, BH, "Act on the limit",
                "Limit 1: lower the detection rate. Limit 2: pause detection, keep recording. "
                "Limit 3: stop recording and shut down (bottom row). Each step goes in the health log, "
                "so the summer heat test shows how often it happens."))
svg.append(arrow([(LX + LW, my(3)), (cx(0), my(3))], "ctl"))
svg.append(arrow([(cx(0) + CW, my(3)), (hx, my(3))], "ctl"))
HLX = RX + 100
svg.append(arrow([(hx + hw, my(3)), (HLX, my(3)), (HLX, SD_B)], "rec"))
over.append(label(cx(4) + CW / 2, my(3) - 18, "health log", size=18))

# ---- row 5: upload ----
row_title(4, "5  Upload")
over.append(hwbox(LX, by(4), LW, BH, "", "LTE modem", "cellular version only, not on the prototype",
                  dashed=True, extra="Would also send records and crops during the shift, never video."))
qx, qy = RX + 220, yt(4) + 16
svg.append(arrow([(qx, SD_B), (qx, qy), (mid(0), qy), (mid(0), by(4))], "net"))
over.append(label(cx(3), qy - 16, "queue and video files", size=18))
over.append(box(cx(0), by(4), CW, BH, "Cut and blur clips",
                "While parked: ±5 s of video around each record, faces and vehicles blurred on core 2."))
s_, h_ = diamond(mid(1), my(4), CW, BH, "Known Wi-Fi in range?")
svg.append(s_)
over.append(h_)
ux, uw = span(2, 5)
over.append(box(ux, by(4), uw, BH, "Send over HTTPS",
                "In this order: 1 records and crops, 2 blurred clips, 3 full video, only if the server asks "
                "and there is time. An item counts as sent only once the server confirms it; then its space "
                "can be freed. A new model from the server is downloaded here and checked at the next start."))
svg.append(arrow([(cx(0) + CW, my(4)), (cx(1), my(4))], "net"))
svg.append(arrow([(cx(1) + CW, my(4)), (ux, my(4))], "net"))
over.append(label(cx(1) + CW + 20, my(4) - 20, "Yes", size=18))
over.append(label(mid(1) + 14, bb(4) + 4, "No: try again in 1 min", align="l", size=18))
over.append(hwbox(RX, by(4), RW, BH, "7", "Wi-Fi antenna", "Wi-Fi 6E on the board", "wifi0.jpg"))
svg.append(arrow([(ux + uw, my(4)), (RX, my(4))], "net", both=True, head=14))

# ---- row 6: button and LED ----
row_title(5, "6  Button and LED")
over.append(hwbox(LX, by(5), LW, BH, "8a", "Button with LED", "button on pin 26, LED on pin 32", "button0.jpg"))
for i, s in ((0, "Button held for 2 s?"), (1, "Parked (under 3 mph) for 2 h?")):
    s_, h_ = diamond(mid(i), my(5), CW, BH, s)
    svg.append(s_)
    over.append(h_)
svg.append(arrow([(LX + LW, my(5)), (cx(0), my(5))], "ctl"))
lx_, lw_ = span(2, 4)
over.append(box(lx_, by(5), lw_, BH, "Set the LED",
                "Pin 32, through the 2N3904. Suggested: steady = recording with a GPS fix; slow blink = no GPS "
                "fix; fast blink = uploading; off = safe to unplug. Self-check failures and heat limits get "
                "their own patterns."))
ledy = yt(5) + 18
svg.append(arrow([(lx_ + 80, by(5)), (lx_ + 80, ledy), (LX + LW + 30, ledy), (LX + LW + 30, by(5) + 34),
                  (LX + LW, by(5) + 34)], "ctl"))
over.append(label(cx(1), ledy - 16, "LED", size=18))
over.append(box(RX, by(5), RW, BH, "Server (not on the unit)",
                "Crop verifier removes false alarms, sightings within 5 m are merged, a reviewer approves, "
                "then the 311 requests go out.", dashed=True))
svg.append(arrow([(RX + RW / 2, bb(4)), (RX + RW / 2, by(5))], "net", both=True, head=14))
over.append(label(RX + RW / 2 + 14, (bb(4) + by(5)) / 2, "HTTPS", align="l", size=18))

# ---- at shutdown ----
D_Y, D_H = yt(6) + 44, 150
svg.append(text(LX, yt(6) + 32, "At shutdown", 26, 700))
sx, sw = span(0, 1)
over.append(box(sx, D_Y, sw, D_H, "Shut down",
                "Started by the button or by 2 h parked (row 6), or by heat limit 3 (row 4)."))
for i in (0, 1):
    svg.append(arrow([(mid(i), bb(5)), (mid(i), D_Y)], "ctl"))
    over.append(label(mid(i) + 12, (bb(5) + D_Y) / 2, "Yes", align="l", size=18))
stop = [
    (2, "Stop detection and recording", "Close the open video file."),
    (3, "Finish the upload in progress", "If on Wi-Fi. The rest goes next time."),
    (4, "LED off", "Now safe to unplug the bank."),
    (5, "Power off", ""),
]
for i, t, n in stop:
    over.append(box(cx(i), D_Y, CW, D_H, t, n))
svg.append(arrow([(sx + sw, D_Y + D_H / 2), (cx(2), D_Y + D_H / 2)], "seq"))
svg.append(chain(None, [2, 3, 4, 5], "seq", D_Y + D_H / 2))
over.append(box(RX, D_Y, RW, D_H, "Bank unplugged with no shutdown",
                "Records already on the microSD survive. Fragmented MP4 loses only about the last second of video.", dashed=True))

# ---- footer ----
svg.append(text(62, 2160, "Sheet 1 of 2, 2026-12-07. A design: only row 2 has code (device/, tested on video on a PC, not on the board). Rates, sizes, the 3 mph "
                          "gate and the 2 h timer are from Design_1_Hardware_BOM.md §1.1 and §3; the LED patterns, "
                          "the 2 s hold and the 5 s and 1 min intervals are suggestions.", 19, color=GREY))

open("page1.html", "w").write(page(W, H, "".join(svg), "".join(over)))
print("ok")
