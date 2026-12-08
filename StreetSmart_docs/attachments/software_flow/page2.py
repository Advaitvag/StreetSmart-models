"""Sheet 2: the detection row of sheet 1, step by step: per sampled frame, then once per pothole. Plus the models."""
from flow_common import *

W, H = 3200, 2200
svg, over = [], []

X0, CW, GAP = 60, 330, 64        # eight step columns


def cx(i):
    return X0 + i * (CW + GAP)


def mid(i):
    return cx(i) + CW / 2


def span(i, j):
    return cx(i), cx(j) + CW - cx(i)


RA, HA = 320, 190                # row a: every sampled frame
RB, HB = 580, 160                # row b: the skipped frame
RC, HC = 880, 190                # row c: once per pothole
RD, HD = 1120, 150               # row d: the 'no' branches and what a record holds


def dia(i, y, h, s):
    s_, h_ = diamond(mid(i), y + h / 2, CW, h, s)
    svg.append(s_)
    over.append(h_)


def right(i, y, color, yes=False):
    """Arrow from column i's right edge to column i+1, at height y."""
    svg.append(arrow([(cx(i) + CW, y), (cx(i + 1), y)], color))
    if yes:
        over.append(label(cx(i) + CW + 8, y - 20, "Yes", align="l", size=18))


# ---- title ----
svg.append(text(70, 98, "Design 1 prototype: detection pipeline", 46, 700))
svg.append(text(70, 146, "Row 2 of sheet 1, step by step. The top part runs on every frame the gate lets through, "
                         "about 5 a second; the bottom part runs once per pothole, when it leaves the view.", 24))
svg.append(text(70, 186, "Core 0, 1 and 2 are the three cores of the RK3588’s NPU. Everything else runs on the CPU "
                         "unless it says otherwise.", 24))
svg.append(flegend(2700, 52))

# ---- every sampled frame ----
# seven steps, spread over the width of the eight columns below
CWA = (8 * CW + GAP) / 7


def ax(i):
    return X0 + i * (CWA + GAP)


def amid(i):
    return ax(i) + CWA / 2


svg.append(text(60, 292, "Every sampled frame, about 5 per second", 26, 700))
ya = RA + HA / 2
over.append(box(ax(0), RA, CWA, HA, "Frame",
                "Every 6th frame from the frame buffer (fewer above heat limit 1): 1920×1080, stamped with GPS time."))
s_, h_ = diamond(amid(1), RA + HA / 2, CWA, HA, "Moving, with a GPS fix, below heat limit 2?")
svg.append(s_)
over.append(h_)
over.append(box(ax(2), RA, CWA, HA, "Resize",
                "To each model’s input size, on the RGA (the RK3588’s 2D accelerator), not the CPU."))
over.append(box(ax(3), RA, CWA, HA, "Core 0: find potholes",
                "YOLO26m (ms_budget), 384×640, INT8 with its score branches in FP16. Gives raw candidate boxes."))
over.append(box(ax(4), RA, CWA, HA, "Keep the likely boxes",
                "Our export keeps YOLO26’s NMS-free head, so no NMS: the top boxes. A low threshold: "
                "the server’s verifier removes false alarms."))
over.append(box(ax(5), RA, CWA, HA, "Match to tracks",
                "Open tracks move with the road motion (chained over every camera frame, CPU), then match "
                "boxes by overlap (ByteTrack-style)."))
over.append(box(ax(6), RA, CWA, HA, "Update the tracks",
                "Add the sighting. A box with no match starts a new track. Each track keeps a copy of its best "
                "frame so far, in RAM."))
for i in range(6):
    svg.append(arrow([(ax(i) + CWA, ya), (ax(i + 1), ya)], "frame" if i < 3 else "rec"))
over.append(label(ax(1) + CWA + 8, ya - 20, "Yes", align="l", size=18))

# gate 'no'
svg.append(arrow([(amid(1), RA + HA), (amid(1), RB + 20)], "seq"))
over.append(note(ax(1) + 10, RB + 30, CWA - 20, "No: skip the frame. The video is still recorded (sheet 1, row 1).",
                 size=18, align="center"))
over.append(label(amid(1) + 12, (RA + HA + RB + 20) / 2, "No", align="l", size=18))

# back down to the per-pothole part
ry = 790
svg.append(arrow([(amid(6), RA + HA), (amid(6), ry), (mid(0), ry), (mid(0), RC)], "rec"))
over.append(label((mid(0) + amid(6)) / 2, ry - 18, "every open track, after each frame", size=18))

# ---- once per pothole ----
svg.append(text(mid(0) + 40, 852, "Once per pothole, when its track ends", 26, 700))
yc = RC + HC / 2
dia(0, RC, HC, "Track ended? 2 misses, out of view or a cut")
dia(1, RC, HC, "Seen in at least 2 frames?")
over.append(box(cx(2), RC, CW, HC, "Pick the best frame",
                "The sighting with the highest confidence. Its frame comes from the track’s copy in RAM."))
over.append(box(cx(3), RC, CW, HC, "Place it on the map",
                "From the sightings nearest the car, where the distance is most reliable (notes, right)."))
over.append(box(cx(4), RC, CW, HC, "Road, faces, vehicles",
                "On the best frame. Core 1: road mask, share of the pothole box on road. "
                "Core 2: faces and vehicles."))
dia(5, RC, HC, "Ran without an error?")
over.append(box(cx(6), RC, CW, HC, "Blur, then crop",
                "Blur each face (with a margin) and each whole vehicle, which hides its plate, even over the pothole. Crop the pothole plus a "
                "margin: JPEG, about 100 KB."))
over.append(box(cx(7), RC, CW, HC, "Save the record",
                "Record, blurred crop and blurred frame go in the queue on the microSD (3) in one step. "
                "Sheet 1, row 5 uploads them."))
for i in range(7):
    right(i, yc, "rec", yes=i in (0, 1, 5))
over.append(label(mid(0), RC + HC + 22, "No: check again after the next frame", size=18))

# GPS into 'place it on the map'
gy = ry + 26
svg.append(arrow([(mid(3) + 60, gy), (mid(3) + 60, RC)], "gps", head=16))
over.append(label(mid(3) + 74, gy + 10, "GPS (sheet 1, row 3)", align="l", size=18))

# 'no' branches
svg.append(arrow([(mid(1), RC + HC), (mid(1), RD)], "seq"))
over.append(label(mid(1) + 12, (RC + HC + RD) / 2, "No", align="l", size=18))
over.append(box(cx(1), RD, CW, HD, "Drop it", "Counted in the health log, so the team can see how often."))
svg.append(arrow([(mid(5), RC + HC), (mid(5), RD)], "seq"))
over.append(label(mid(5) + 12, (RC + HC + RD) / 2, "No", align="l", size=18))
over.append(box(cx(5), RD, CW, HD, "Try once more",
                "If it works, go on to blur. If not, save the record with no images (REQ-04)."))
svg.append(arrow([(cx(5) + CW, RD + HD / 2), (mid(7), RD + HD / 2), (mid(7), RC + HC)], "rec"))
over.append(label(cx(6) + 20, RD + HD / 2 - 18, "no images", align="l", size=18))
rx, rw = span(2, 4)
over.append(box(rx, RD, rw, HD, "What a record holds",
                "Time; the pothole’s position; the car’s position, heading and speed; best and mean confidence; "
                "frames seen; road share on the best frame; model version; track ID; the video file and offsets of its ±5 s clip.",
                dashed=False))

# ---- models table ----
TY = 1350
svg.append(text(60, TY, "Models and other parts of the pipeline", 26, 700))
rows = [
    ("Pothole detector: YOLO26m (ms_budget), INT8 RKNN, 384×640", "Pothole boxes", "NPU core 0, every sampled frame",
     "71 ms at 640×640 on an RK3588 core (Rockchip); 384×640 is 40% less work. Ultralytics lists 122 ms.",
     "Exported with the NMS-free head. INT8 with FP16 score branches matches FP32 in the simulator. "
     "YOLO26s lost recall (test: 0.44 → 0.37 at 1 false box per frame).", False),
    ("Road mask: SegFormer-B0, INT8 RKNN, 288×512", "Road share of the pothole box (a tag)",
     "NPU core 1, once per pothole, on its best frame",
     "None for SegFormer-B0. PP-LiteSeg 512 px: 23 ms. DeepLabV3+ MobileNetV2 513 px: 29 ms. On an RK3588 core "
     "(Rockchip, Cityscapes).",
     "Picked: best of those tried on comma10k; INT8 kept its accuracy in the simulator. Cityscapes weights have "
     "non-commercial terms.", False),
    ("Faces: YuNet, full 1080p. Vehicles: YOLO26s (COCO), 384×640", "Privacy blur; a blurred vehicle hides its plate",
     "NPU core 2, once per pothole; clip frames while parked",
     "YOLO26s 640×640: 33 ms (Rockchip). None published for YuNet; RetinaFace mobile 320 px: 4.4 ms.",
     "Picked. On Sudbury, vehicle boxes held every real plate the plate model found; 9× less compute than "
     "a full-frame plate model. INT8 covers the same plates in the simulator.", False),
    ("Tracker, ByteTrack-style (not a neural network)", "One record per pothole",
     "CPU, every sampled frame; road motion on every camera frame",
     "Not measured on the board.", "Built: N = 2 missed frames, k = 2 sightings, reset at cuts. On Sudbury, "
     "24% of reference potholes split into 2+ records (43% without road motion).", False),
    ("Lens calibration (not a model)", "Undistort positions before placing on the map", "CPU, once per pothole",
     "—", "A one-time checkerboard calibration once the lens focus is locked (BOM open items).", False),
    ("Crop verifier, ConvNeXt-S", "Removes false alarms", "Server, not the unit; once per record",
     "Not measured.", "Trained (runs/stage2_oof_convnext_s). To be retrained once the team’s labels are done.", False),
    ("Other civic damage (team idea: OWLv2)", "Damage that isn’t a pothole", "Not placed",
     "Not measured.", "Not chosen. Would need a model that fits the time left on the NPU.", True),
]
cw_ = [410, 300, 360, 590, 460]
th = "".join(f'<th style="width:{w}px">{h}</th>' for w, h in zip(
    cw_, ["Model", "Job", "Runs on, how often", "Published speed (inference only)", "Status, 2026-12-07"]))
tr = ""
for r in rows:
    st = ' style="color:#6B6B6B"' if r[5] else ""
    tr += f"<tr{st}>" + "".join(f"<td>{nbx(esc(c))}</td>" for c in r[:5]) + "</tr>"
over.append(
    f'<div class="abs" style="left:60px;top:{TY + 22}px;z-index:5">'
    f'<table style="border-collapse:collapse;font-size:19.5px;line-height:1.32;table-layout:fixed">'
    f'<thead>{th}</thead><tbody>{tr}</tbody></table>'
    f'<div style="font-size:19px;color:{GREY};margin-top:12px">Speeds are published figures, not measured on our '
    'board: Rockchip’s model zoo (INT8, one RK3588 core at full NPU clock) and Ultralytics. Measure every model '
    'on the board (T10). Grey row: an idea, not part of the design yet.'
    '</div></div>'
    '<style>th,td{border:1.5px solid #3A3A3A;padding:9px 11px;text-align:left;vertical-align:top}'
    'th{font-weight:700;background:#fff}</style>')

# ---- notes ----
NX, NW = 2290, 860
notes = [
    "<b>One record per pothole.</b> At 35 mph a pothole is in view for about 1 s, about 5 looks at 5 fps "
    "(BOM §3). The tracker turns those looks into one record.",
    "<b>Low threshold on the board, verifier on the server.</b> With 75–90% of frames showing empty road, the "
    "verifier was the one measured gain on our test set (runs/report_ratio).",
    "<b>Road mask as a tag, not a filter.</b> On our test set (clean_v2, SegFormer-B0), dropping or down-weighting "
    "boxes off the road lowered AP50 from 0.398 to 0.367 (strict), 0.387 (widened mask) and 0.392 (soft), while "
    "pothole-free frames flagged fell only from 14.2% to 12.0–12.4% (runs/road_seg). It runs once per pothole: the "
    "record keeps only the best frame’s road share.",
    "<b>Blur before anything is written.</b> The best frame and crop stay in RAM until blurred. The video files "
    "on the microSD are not blurred; clips are blurred before upload. Blurring full video is an open item.",
    "<b>Placing on the map.</b> GPS fix at the frame’s time (same clock as the video); undistort the box’s "
    "bottom-centre with the lens calibration; distance from the camera’s height and tilt, on a flat road; push "
    "the car’s position forward along its heading (Peer Review F1).",
    "<b>Time.</b> 200 ms per sampled frame at 5 fps; the BOM aims for 150 ms or less. The cores run side by side, "
    "so a frame takes about as long as core 0 plus the CPU steps.",
]
lis = "".join(f'<li style="margin-bottom:13px">{nbx(n)}</li>' for n in notes)
over.append(f'<div class="bx" style="left:{NX}px;top:{TY - 30}px;width:{NW}px;'
            f'padding:18px 22px"><div style="font-size:26px;font-weight:700">Why it is built this way</div>'
            f'<ul style="margin:12px 0 0 0;padding-left:24px;font-size:20.5px;line-height:1.36">{lis}</ul></div>')

# ---- footer ----
svg.append(text(62, 2160, "Sheet 2 of 2, 2026-12-07. Code: device/; tested on the Sudbury video on a PC, not yet on "
                          "the board. N, k and the thresholds are to be checked on the team’s own drives. "
                          "Evidence: Code/Device_ML_Pipeline.md.", 19, color=GREY))

open("page2.html", "w").write(page(W, H, "".join(svg), "".join(over)))
print("ok")
