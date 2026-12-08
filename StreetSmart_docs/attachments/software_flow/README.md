# Design 1 prototype software flow (source)

Source for `StreetSmart_docs/Design_1_Prototype_Software_Flow.pdf` and the two PNGs next to this folder. It shows what the code on the Orange Pi 5 Max does, in the same plain style as the wiring sheets (`../wiring_diagram`). **Only row 2 (detection) has code so far:** `device/`, tested on the Sudbury video on a PC, not yet on the board. The other rows are a design.

| File | What it is |
|---|---|
| `page1.py` | Sheet 1: the whole unit from power-on to shutdown, as six rows that run side by side (camera and recording, detection, GPS and clock, heat protection, upload, button and LED), with the hardware each row starts from |
| `page2.py` | Sheet 2: the detection row step by step (every sampled frame, then once per pothole), a table of the models and other pipeline parts, and the reasons for the design |
| `flow_common.py` | Arrows, decision diamonds, step boxes and the legend. Reuses `../wiring_diagram/common.py` and the part photos in `../wiring_diagram/photos/` |
| `build.sh` | Rebuilds the two PNGs and the PDF |
| `page1.html`, `page2.html` | Written by `build.sh`; open them in a browser to view a page |

To change a page, edit `page1.py` or `page2.py` and run `./build.sh`. It needs python3, Firefox and ImageMagick 7. Positions are in pixels on a 3200 × 2200 canvas, on a grid of step columns (`cx()`) and rows (`yt()`/`by()` on sheet 1, `RA`–`RD` on sheet 2).

Arrow colours say what flows: black = next step, blue = video frames, green = GPS, orange = detections, records and logs, red = control (button, heat, LED), grey = upload. Dashed boxes are not on the prototype unit (server, LTE modem) or not decided; the grey table row is an idea, not part of the design.

## Where the content comes from

- Rates, sizes, the 3 mph gate, the 2 h parked timer, heat limits, the upload order and model updates: `Design_1_Hardware_BOM.md` §1.1 and §3.
- Pins (button 26, LED 32 through the 2N3904, GPS on UART3, PPS on 35): wiring sheet 2.
- Video as fragmented MP4 in 1-second chunks, flushed to the card each second: team decision, 2026-12-06.
- Blur rule (retry once, then keep the record with no images): REQ-04 and D2 §2.6.
- Forward projection: Peer Review F1; lens calibration: BOM open items.
- Low threshold on the board plus the server's crop verifier: `runs/report_ratio/README.md` (v2). Road mask as a tag, not a filter: `runs/road_seg/road_seg_eval.json` (clean_v2 test AP50 0.398 → 0.367 strict, 0.387 widened, 0.392 soft). Road mask once per pothole, on its best frame (SegFormer-B0, INT8): `Code/Device_ML_Pipeline.md`, 2026-12-07 (same road share as per frame, about 4.8x fewer calls on the Sudbury video).
- Sheet 2's models, thresholds, tracker settings and test results (detector export and INT8, vehicle blur in place of plate detection, YOLO26s recall, tracking on Sudbury): `Code/Device_ML_Pipeline.md`, 2026-12-07.
- Published NPU speeds: Rockchip's model zoo README (INT8, one RK3588 core at full NPU clock, fetched 2026-12-06) and Ultralytics' RKNN page, both inference only, not measured on our board. The FP16-only export is from the installed Ultralytics 8.4.9 (`export_rknn` builds with `do_quantization=False`).

Suggestions made here, not from the BOM or the team: the NPU core split (0 potholes, 1 road, 2 faces and vehicles), blurring whole vehicles to hide plates, the ByteTrack-style tracker with its N and k, one record per pothole, the best-frame copy in RAM, blurring clips on the unit while parked, the LED patterns, the 2 s button hold, the 5 s and 1 min intervals, and one systemd service per row.
