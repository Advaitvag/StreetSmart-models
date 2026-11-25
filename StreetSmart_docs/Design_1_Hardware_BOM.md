# Design 1: Final Hardware Design and Bill of Materials

Design 1 is a dedicated unit in each vehicle with its own camera, computer, GPS, Wi-Fi and cellular. It finds potholes during the shift and tags each one with GPS. The advisor review on 2026-10-30 picked Design 1 ([Technical Specification §7.1](SeniorDesign/Technical_Specification.md)). This page is the final version of that design, with the parts needed to build one unit.

Everything is in **one housing mounted behind the rear-view mirror**, like a dashcam: computer, camera, GPS, modem and antennas. A single thin cable runs along the headliner to a small relay box at the fuse box.

---

## 1. Final Design 1
### 1.1 How the unit works

1. **Power.** The unit takes power from the vehicle battery, 12 V in cars or 24 V in trucks. When the ignition comes on, a delay relay at the fuse box turns on 12 V to the unit. A converter inside the unit turns that into 5 V for the board. When the ignition goes off, the unit sees it on the ignition-sense wire and stays on for up to 30 minutes (adjustable) to finish uploading, then shuts itself down. If it has not shut down when the timer runs out, the relay cuts power. See §1.3 for the wiring.
2. **Capture.** The USB camera sits inside the housing on a short cable and looks out through a window in the front. It streams 1080p MJPEG at 30 fps, and the RK3576's hardware decoder unpacks the frames.
3. **Recording.** The hardware encoder saves 1080p H.265 video at about 4 Mbps in 1-minute files (about 1.8 GB per hour). The oldest files are deleted first, but only after they have been uploaded or have passed the retention limit.
4. **Detection.** About 5 frames per second go to the NPU, which runs YOLO26 converted to INT8 RKNN format. When GPS speed is under about 3 mph (parked or idling), detection is skipped. This is the "stationary-frame filtering" in CON-01, and it needs no extra hardware.
5. **Heat protection.** The unit sits in the hottest spot in the car, so the software watches the chip temperature. Above a first limit it lowers the detection rate. Above a second limit it pauses detection but keeps recording. Above a third it stops recording and shuts down cleanly. Each step is logged, so the summer heat test shows how often it happens.
6. **Geotagging.** The GPS reports position, speed and heading 10 times a second, plus a pulse-per-second (PPS) signal that keeps the system clock on GPS time within microseconds. Video and GPS share one clock, which fixes the clock-skew problem in Peer Review R2 and REQ-13. Each detection gets the vehicle's position, pushed forward along its heading by the estimated distance to the pothole (Peer Review F1).
7. **Queue.** Each detection is saved to disk as a JSON record (time, GPS, confidence, model version) plus a cropped image and a full frame. The queue survives power loss and reboots.
8. **Upload.**
   - **LTE, during the shift:** detection records and crops only (about 100 KB each), so reviewers can see them the same day.
   - **Depot Wi-Fi, after the shift:** anything left in the queue, plus a ±5 s video clip around each detection.
   - **Full video:** uploaded over Wi-Fi only, and only when time allows or the server asks for it. Never over LTE.
9. **Server.** Not part of this hardware. It stores detections, merges repeat sightings within 5 m (D1 PostGIS matching), shows them to a reviewer, checks them against existing 311 requests, and sends the approved ones to 311.
10. **Model updates.** The unit downloads new `.rknn` models over Wi-Fi and checks each one with a checksum before switching (Technical Specification I3).

### 1.2 Why this computer

| Option                                                 | Price (one unit, 2026)           | Result        | Why                                                                                                                                                                                                                       |
| ------------------------------------------------------ | -------------------------------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Radxa ROCK 4D 4 GB (RK3576)**                        | **about $60–70**                 | **Chosen**    | 6 TOPS NPU and a hardware H.264/H.265 encoder on one chip, Wi-Fi 6 on the board, and the cheapest NPU board found. Ultralytics exports YOLO26 directly to `rk3576`.                                                       |
| Raspberry Pi 5 4 GB, CPU only                          | $110                             | Rejected      | No NPU, so YOLO26m runs at about 1 fps or slower. The Pi 5 also has no hardware video encoder, so recording would use the same CPU cores that inference needs.                                                            |
| Raspberry Pi 5 + AI HAT+ (Hailo NPU)                   | more than the ROCK 4D            | Rejected      | Costs more, still has no hardware video encoder, and models must be compiled with Hailo's own toolchain.                                                                                                                  |
| Orange Pi 5 / 5 Pro (RK3588S)                          | $126 (4 GB) to $217 (5 Pro 8 GB) | Upgrade path  | Same software as the ROCK 4D, a 3-core NPU and an M.2 slot, but about twice the price. Listed in §4.                                                                                                                      |

### 1.3 Unit layout and power wiring

One unit is easier for city technicians to install and swap, has no long camera cable to work loose, and gives the antennas a clear view of the sky through the windshield. The cost is heat (§3), which the housing and the heat protection in §1.1 are designed around.

| Where | Parts |
|---|---|
| **Windshield unit** (about 12 × 8 × 5 cm, about 300 g, behind the mirror) | ROCK 4D + heatsink and fan (1, 2), microSD (3), RTC battery (4), camera behind a front window (5), GPS module (6) with its patch antenna on top facing the sky (7), internal Wi-Fi antenna (8), 12 V to 5 V converter (9), ignition-sense optocoupler (11), status LED and button (13), locking power connector (17), LTE modem, adapter, SIM and internal LTE antennas (18–21), all in the housing (14) on a rigid mount (15) |
| **Relay box** (at the fuse box) | Delay-off relay (10), fuse taps and fuses (12) |
| **Cable between them** (3 m, 3 conductors) | Relay-switched 12 V, ACC ignition sense (12 V, own 1 A fuse), ground. Runs along the headliner and down the A-pillar, like a dashcam hardwire kit. Plugs into the unit through a locking connector (17), so a unit can be swapped without cutting wires. |

**Why 12 V on the cable and not 5 V.** The board needs about 5 V at up to 5 A. Over 3 m of 18 AWG wire (6 m there and back), that loses about 0.6 V, and the board would brown out. At 12 V the same power is about 1.5 A, which loses about 0.2 V. The converter adds only about 1–1.5 W of heat inside the unit.

```
Fuse box                          Headliner / A-pillar             Windshield unit
+12 V constant --[5 A]--> delay relay --- 12 V switched -------> 12 V -> 5 V converter -> ROCK 4D
ACC (ignition) --[1 A]--+-> relay trigger                         
                        +-------------- ACC sense -------------> optocoupler -> GPIO
Chassis ground ------------------------ ground ----------------> GND
```

---

## 2. Bill of materials, required parts

### 2.1 Core unit

| #   | Component                                                                                                                                                                                          | Use                                                                                             | Est. cost | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- | --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | **Radxa ROCK 4D, 4 GB LPDDR5** (RK3576, Wi-Fi 6 version)                                                                                                                                           | Main computer: capture, video encoding, privacy blur, NPU inference, GPS tagging, upload queue  | $65       | 6 TOPS INT8 NPU and a hardware H.264/H.265 encoder. The 2 GB version saves about $15 but leaves little headroom.                                                                                                                                                                                                                                                                                                                                                |
| 2   | Heatsink + 5 V PWM fan for the ROCK 4D                                                                                                                                                             | Keeps the chip from throttling in a hot cabin                                                   | $10       | The board has a 2-pin 1.25 mm PWM fan header. Required, because the NPU and encoder run the whole shift.                                                                                                                                                                                                                                                                                                                                                        |
| 3   | 128 GB high-endurance microSD (Samsung PRO Endurance or SanDisk High Endurance)                                                                                                                    | OS, rolling video storage, upload queue                                                         | $35       | Rated for constant dashcam writes, unlike normal cards. At 1.8 GB/h, a 10-hour shift is about 18 GB, so the card holds about 6 shifts of video after the OS and queue.                                                                                                                                                                                                                                                                                          |
| 4   | CR2032 RTC backup battery with 2-pin lead                                                                                                                                                          | Keeps the clock running while the unit is off, so timestamps are right before the first GPS fix | $4        | The board has an RTC header. GPS PPS corrects the clock once there is a fix.                                                                                                                                                                                                                                                                                                                                                                                    |
| 5   | **1080p USB camera, Sony IMX291** (Arducam B0200 or similar)                                                                                                                                       | Road video                                                                                      | $45       | 1920×1080 at 30 fps MJPEG (H.264 also available) over USB 2.0. The IMX291 is a STARVIS low-light sensor, which also helps at dusk and on night shifts.  The operating temperature is not published, so it needs the summer heat test. Retail $40–57.                                                                                                                                                                                                            |
| 6   | u-blox M10 GNSS receiver with PPS output (u-blox MAX-M10S breakout or a cheaper M10 module)                                                                                                        | Position, speed, heading and UTC time at 10 Hz                                                  | $30       | The PPS pin connects to a GPIO, and chrony uses it as the time source. The receiver uses GPS, Galileo, BeiDou and GLONASS together. Connects by UART. Known-good boards cost $36 (Uputronics) and $46 (SparkFun); generic M10 modules cost less.                                                                                                                                                                                                                |
| 7   | Active GNSS patch antenna (about 25 mm, u.FL)                                                                                                                                                      | Clear view of the sky through the windshield                                                    | $10       | Mounted on top of the housing, facing up. Some vehicles have a metal-coated, heat-reflecting windshield that blocks GPS. On those, use a small roof antenna on a cable instead.                                                                                                                                                                                                                                                                                 |
| 8   | Internal dual-band Wi-Fi antenna (flexible FPC, u.FL)                                                                                                                                              | Reaching depot Wi-Fi from inside the vehicle                                                    | $5        | Sticks to the inside of the housing and plugs into the ROCK 4D's antenna connector. Keep it away from the board's metal and the LTE antennas.                                                                                                                                                                                                                                                                                                                   |
| 9   | 8–32 V to 5 V 5 A buck converter, inside the unit                                                                                                                                                  | Turns the 12 V (or 24 V) from the cable into 5 V for the board and the modem                    | $12       | The wide input range covers 12 V cars and 24 V trucks. Sits inside the unit so the cable carries 12 V, not 5 V (§1.3). Adds about 1–1.5 W of heat. The ROCK 4D's USB-C input takes 5 V only, at least 3 A. A plain converter does not negotiate USB-C power, so use one with a USB-A output and an A-to-C cable. It also feeds the modem adapter (19) directly. Peak load is about 4 A (board, modem transmit bursts, camera, fan, GPS), inside the 5 A rating. |
| 10  | 12/24 V delay-off timer relay module, ACC-triggered, adjustable (wide input, about 9–30 V)                                                                                                         | Keeps the unit on after the ignition goes off, then cuts power                                  | $8        | In the relay box at the fuse box. Powered from constant battery power and triggered by the switched ACC line. Must be rated for both 12 V and 24 V so the same unit fits cars and trucks. A 12 V-only module is overdriven on a 24 V truck. Contacts rated 5 A or more. Set it to about 30 minutes. With the relay open, the unit draws almost nothing while parked; check the module's own standby current.                                                    |
| 11  | Optocoupler module (PC817, wide 12/24 V input), inside the unit                                                                                                                                    | Tells the board when the ignition is off (ACC to GPIO)                                          | $4        | Keeps 12 V and 24 V away from the board. Pick a module rated for an input of about 9–32 V, or size its series resistor for that range, so 24 V does not burn out the LED. Pull its output up to 3.3 V, never 5 V, because the board's GPIO is 3.3 V. When the ignition goes off, the software finishes uploading and shuts down cleanly.                                                                                                                        |
| 12  | Wiring kit: 2× add-a-fuse taps, 5 A fuse (power), 1 A fuse (ACC sense), 3 m of 3-conductor 18 AWG cable, ring terminal for ground, heat shrink, small box for the relay                            | Connects the fuse box to the windshield unit                                                    | $20       | Use one tap for constant battery power and one for ACC. The cable carries switched 12 V, ACC sense and ground (§1.3).                                                                                                                                                                                                                                                                                                                                           |
| 13  | Status LED + push button, on the housing                                                                                                                                                           | LED shows recording, GPS fix and upload state. Button starts a safe shutdown.                   | $3        | Lets a driver or technician check the unit without a screen.                                                                                                                                                                                                                                                                                                                                                                                                    |
| 14  | Windshield housing, 3D-printed in ASA or PETG, with a sun shade over the top, a front camera window, vents and a fan opening                                                                       | Holds the whole unit behind the mirror and shades it                                            | $15       | About 12 × 8 × 5 cm. **Not PLA**, which softens at about 55–60 °C and warps in a parked car. Print or paint it white or light grey to reflect sun. Keep it inside the mirror's footprint so it doesn't block the driver's view. Leave the microSD slot and the ports reachable.                                                                                                                                                                                 |
| 15  | Rigid windshield mount with a large adhesive pad (dashcam-style plate)                                                                                                                             | Holds the unit in the area the wipers clear, behind the mirror                                  | $10       | The unit weighs about 300 g, so a small camera mount would let it shake and blur the image. Measure the mounting height and tilt at install. The forward-projection math needs both.                                                                                                                                                                                                                                                                            |
| 16  | Cables: 15–20 cm USB cable for the camera (camera end must match its 4-pin connector), short USB-C power lead from the converter, power lead from the converter to the modem adapter, jumper wires | Connections inside the unit                                                                     | $8        |                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| 17  | Locking 3-pin connector, GX12 aviation type (panel socket on the housing + inline plug on the cable)                                                                                               | Lets a technician unplug and swap the unit without cutting wires                                | $5        | The screw collar stops it from shaking loose. Rated about 5 A, well above the 1.5 A load. Mount it on the back of the housing so the cable runs straight up to the headliner. GX12 pins can touch while the plug is going in, so plug and unplug only with the relay off or the fuse pulled. For the pilot, an M8 3-pin connector (about $15, keyed, IP67) is the sturdier choice. The relay box end uses screw terminals.                                      |
|     | **Core subtotal**                                                                                                                                                                                  |                                                                                                 | **$289**  | Records video and uploads over Wi-Fi                                                                                                                                                                                                                                                                                                                                                                                                                            |

### 2.2 Cellular

| # | Component | Use | Est. cost | Notes |
|---|---|---|---|---|
| 18 | Quectel EG25-G LTE Cat-4 Mini PCIe module | Sends detections during the shift when there is no Wi-Fi | $50 | Global bands, works with the standard Linux modem software. It also has a GNSS receiver, which can serve as a backup position source. Retail prices range from $40 to $80. A Cat-M1 module (about $30 less) would carry detection uploads but not video clips. |
| 19 | Mini PCIe to USB adapter with SIM slot and a separate 5 V power input | Connects the modem to the board over USB | $15 | Bare adapter board inside the housing. The EG25-G draws about 2 A peaks when it transmits, more than the board's USB port can be counted on to supply, so the modem browns out and drops off the network. Power the adapter from the 5 V converter (9), with only data going over USB. Plug it into one of the board's USB 2.0 ports. The EG25-G USB dongle kit (about $80) is too bulky for the one-unit housing. |
| 20 | eUICC IoT SIM (eSIM-capable, multi-carrier, plastic form factor) | Meets the eSIM requirement without soldering an eSIM chip | $5 | Carrier profiles are downloaded remotely. Data plan is a recurring cost (§2.3). |
| 21 | 2× internal LTE antennas (main + diversity, flexible FPC, u.FL) | Signal from inside the housing | $10 | Plug straight into the modem's u.FL connectors. Place them on opposite inside walls of the housing, away from the Wi-Fi antenna. |
| | **Cellular subtotal** | | **$80** | |

### 2.3 Totals

| Configuration                       | Cost per unit                                                                                        |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------- |
| Core unit (Wi-Fi only)              | **$289**                                                                                             |
| Core + cellular (full advisor spec) | **$369**                                                                                             |
| Recurring                           | IoT data plan for about 300 MB/month (about 100 detections a day at 100 KB each). No video over LTE. |

| Saving | Amount | Cost to quality |
|---|---|---|
| ROCK 4D 2 GB in place of 4 GB | about −$15 | Less memory headroom for recording, inference and upload running together |
| Cat-M1 modem in place of the EG25-G | about −$30 | No video clips over cellular, which is allowed under the current design anyway |
| **For borrowed-car test drives only:** 12 V socket plug (about $5) on the unit's power cable, with 12 V and ACC sense both taken from the socket, in place of parts 10 and 12 | about −$23 | Nothing is wired into a borrowed car. The socket turns off with the car, so press the shutdown button before switching the car off, and upload at home or with the car running. |
| Leave out cellular for the prototype | −$80 | Uploads only over Wi-Fi. Add the modem before the Community Responder pilot. |

---

## 3. Performance and storage checks

| Check | Number | Result |
|---|---|---|
| Frames per pothole | At 35 mph (15.6 m/s), a pothole is usable from about 20 m to 5 m ahead, about 1 s. At 5 fps that gives about 5 looks. | Enough |
| NPU speed (Ultralytics RKNN benchmark, RK3588, inference only) | YOLO26s INT8: 62 ms (about 16 fps). YOLO26m INT8: 122 ms (about 8 fps). | 5 fps is reachable with either model, though not yet measured on the RK3576 |
| What to use | YOLO26m INT8 at 640 if it runs in 150 ms or less on the RK3576, including pre- and post-processing. Otherwise YOLO26s, or 2–3 tiles cut from the road area of the 1080p frame. | Decide in the T10 benchmark |
| INT8 accuracy | Ultralytics lost about 0.005 mAP50-95 on COCO for YOLO26m, but has not yet verified INT8 accuracy on real hardware. | Check our `.rknn` model on the `datasets/clean_split` test set (no Cincinnati images) before deploying |
| Storage | 1080p H.265 at 4 Mbps is about 1.8 GB/h, about 18 GB per 10-hour shift | 128 GB holds about 6 shifts |
| Nightly Wi-Fi upload | Detections plus a 10 s clip each is about 5–10 MB per detection, so 100 detections is about 1 GB, about 4 minutes at 40 Mbps | Fits easily in the 30-minute window. A full shift of video (18 GB) takes about 1 hour, so it is uploaded only when there is time. |
| Power | ROCK 4D under load plus camera, GPS and modem is about 10–15 W, about 1.5 A at 12 V on the cable | Fine for a vehicle electrical system. The delay relay prevents battery drain while parked. |
| Heat (main risk of the one-unit design) | Board is rated 0–60 °C. The camera's operating range is not published. The whole unit sits behind the windshield, the hottest spot in the car, and a parked car in summer can pass 60 °C inside. The NPU, encoder and 5 V converter all add heat. | Sun shade, light-colored ASA/PETG housing, vents and fan, plus the software heat protection (§1.1 step 5). Run the summer heat test before building more than one unit. If it fails, switch to the industrial RK3576J board (§4). |

### Installation

- **Unit:** behind the rear-view mirror, inside the mirror's footprint, in the area the wipers clear. Aim it so the road from about 5 m to 25 m fills most of the frame, with the hood edge just at the bottom of the image. Record the mounting height and tilt for the forward-projection math.
- **Hood check:** with the unit mounted, put a cone in front of the vehicle and move it closer until it disappears behind the hood. Record that distance for each vehicle type.
- **Cable:** along the headliner and down the A-pillar trim, like a dashcam hardwire kit. Route it behind the side curtain airbag, never in front of it.
- **Relay box:** at the fuse box. Add-a-fuse taps go in the interior fuse box (one constant, one ACC), with ground to the chassis. Only on fleet vehicles with the city's approval. Borrowed test cars use the 12 V socket plug.

### Open items

- Confirm the ROCK 4D version with onboard Wi-Fi is in stock. (USB-C power input is confirmed: 5 V only, at least 3 A.)
- Run the YOLO26m and YOLO26s `.rknn` benchmark on the RK3576 (T10), and check INT8 accuracy on the `clean_split` test set.
- Confirm the EG25-G is approved for the carrier the city uses, and pick the IoT SIM and data plan.
- Ask about the electrical system on Community Responder vehicles (12 V vs 24 V, fuse box access, fleet rules on add-on devices).
- Find out the Community Responder vehicle model: hood height (blind zone), and whether the windshield is metal-coated (GPS and LTE through the glass).
- Check Ohio's windshield-obstruction rules and the fleet's policy for a device behind the mirror.
- Summer heat test of the full unit in a parked, sun-soaked car, early, before building more units.

---

## 4. Future parts (better accuracy or efficiency)

None of these are needed for the prototype. Costs are rough.

| Component | Use / benefit | Est. cost | Notes |
|---|---|---|---|
| **6-axis IMU** (Bosch BMI270 or TDK ICM-42688-P breakout, I2C) | Detects moving or stopped instantly, without waiting for GPS. Feels the jolt when a wheel hits a pothole, which confirms a detection without the camera. Keeps tracking heading through tunnels and downtown GPS dropouts. | $15–25 | The core design already uses GPS speed for moving or stopped. The IMU makes that faster and adds a second, non-visual check. |
| **OBD-II / CAN interface** (SN65HVD230 CAN transceiver + OBD-II pigtail, or a USB ELM327) | Wheel speed, ignition state and odometer read from the vehicle itself | $15–25 | The RK3576 has CAN on its GPIO header. Some fleets don't allow devices on the OBD port, so ask first. |
| **Dual-band GNSS** (u-blox NEO-F10N, L1 + L5) | Much less error from signals bouncing off downtown buildings, which helps meet the 5 m requirement | $50–70 | Drop-in replacement for part 6. |
| **RTK GNSS** (u-blox ZED-F9P or Quectel LG290P) + dual-band antenna + NTRIP corrections | Accuracy from centimeters to under a meter. Repeat sightings merge cleanly, and potholes can be placed by lane. | $100–250 + $50 antenna | Corrections can come over LTE from a state CORS/RTN network. Check whether ODOT's network is open to the city. |
| **Stereo depth camera** (Luxonis OAK-D Lite, or Intel RealSense D435i) | Measures pothole width and depth, so DPS can rank repairs by severity | $150–350 | Depth works best within about 5–8 m, so it needs a lower, forward-facing mount. The OAK-D has its own Myriad X VPU (not a GPU) that could also run detection. |
| **LiDAR** (Livox Mid-360 or similar) | Full 3D road-surface profile, pothole depth and volume | about $750+ | Over the per-unit budget. Fits a research or survey vehicle. |
| **Line laser + camera** (laser triangulation) | Cheap depth profile of the road just ahead of the vehicle | $20–40 | Class 1 or 2 lasers only. Washes out in direct sun. Research option. |
| **Bigger NPU:** RK3588 board (Orange Pi 5 / ROCK 5C, 3-core NPU) or a Hailo-8 M.2 module through the PCIe connector | Run YOLO26m on several tiles of each frame, the main lever for small potholes. Pairs with the 4K camera below. | $105–220 board, Hailo-8 varies | Moving to the RK3588 needs no software changes, since it uses the same RKNN toolchain. Hailo is an NPU, not a GPU. |
| **4K camera** (Sony IMX415, e.g. Waveshare IMX415 8MP USB Camera (B)) | 4× the pixels of part 5 on small or distant potholes, the current model's main weakness | $62 | Drop-in USB replacement for part 5. Worth it only once the NPU can run several tiles per frame. 4K MJPEG over USB 2.0 is heavily compressed. It has autofocus, which must be locked at infinity through UVC controls or it hunts from vibration. Rated 0–50 °C. |
| **NVMe SSD** through a PCIe FPC-to-M.2 adapter | Weeks of video storage and faster writes | $15 adapter + $40–60 SSD | Useful if the city wants long retention on the unit. |
| **Industrial ROCK 4D** (RK3576J, −40 to 85 °C) | Survives summer cabin heat and winter cold | Higher, check | Same software. |
| **Supercapacitor or UPS HAT** | Clean shutdown if power is cut suddenly, protecting the SD card | $20–35 | |
| **Low-voltage disconnect** (about 11.8 V cutoff) | Protects the vehicle battery if the timer relay fails | $10 | |
| **Custom carrier PCB** (buck converter + ignition sense + small MCU watchdog + GNSS + RTC) | Replaces parts 4, 6, 9, 10 and 11 with one board inside the unit, which shrinks the housing. The MCU switches power itself, so the relay box goes away, and it reboots the board if it hangs. | $30–60 per board at low volume | Matches "we can design the hardware". Build it after the prototype proves the parts list. |
| **MIPI CSI camera** (IMX291, IMX462 or IMX415) on the ROCK 4D's camera port | Smaller and cheaper than the USB camera, with no USB bandwidth limit, so the unit gets smaller | $25–40 | Rockchip camera drivers and image tuning can take weeks to get right, which is why the prototype uses USB. |
| **All-in-one camera chip** (Rockchip RV1126B: camera processor, video encoder and 3 TOPS NPU in one chip) | A unit the size of a dashcam on a custom board | Board cost unchecked | Ultralytics supports the `rv1126b` target, but YOLO26m would likely be too slow on it. Board availability not checked. |
| **Roof GNSS antenna on a cable** (magnetic, active) | GPS on vehicles with a metal-coated windshield | $10–15 | Replaces part 7 only where needed. |
| **Circular polarizing (CPL) clip-on filter** | Cuts windshield, dashboard and wet-road glare, so fewer false detections | $10 | Cheapest accuracy upgrade on this list. |
| **Anti-glare hood** around the lens | Blocks dashboard reflections in the windshield | $5 | |
| **IP67 external camera** (roof mount) | Sees over tall hoods (SUVs, pickups) at a steeper angle, with no windshield glare | $60–120 + $25 mount and flat cable | Splits the unit back into two parts and needs a weatherproof cable entry. No wipers, so it needs a lens heater or hydrophobic coating. Only if the hood blind zone is too large on the city's vehicles. |
| **Low-light camera** (Sony IMX462 or IMX585 STARVIS 2) | Better night images than the IMX291 in part 5 | $60–100 | |
| **Second camera** (curb side or rear) | Covers the curb lane and gives a second look at each pothole | $40–60 | Uses more of the NPU, so it may need the bigger NPU above. |
| **5G or LTE Cat-6+ modem** | Full video upload over cellular | $100+ plus a larger data plan | Only if the city wants video without waiting for depot Wi-Fi. |

---

## Price sources (checked 2026-11-10)

- Radxa ROCK 4D specs: [Radxa docs](https://docs.radxa.com/en/rock4/rock4d). Launch prices: [LinuxGizmos](https://linuxgizmos.com/radxa-rock-4d-with-rk3576-soc-pcie-gen2-x1-gigabit-ethernet-and-poe-support/). January 2026 price: [camelcamelcamel](https://camelcamelcamel.com/product/B0G32YL29F)
- YOLO26 RKNN export targets and RK3588 benchmark: [Ultralytics RKNN docs](https://docs.ultralytics.com/integrations/rockchip-rknn/)
- Raspberry Pi 5 price increases (April 2026): [Tom's Hardware](https://www.tomshardware.com/raspberry-pi/raspberry-pi-5-price-increases-drastically-as-ai-shortage-bites-16gb-version-now-usd205-second-price-increase-in-three-months-over-70-percent-more-expensive-than-original-msrp), [Hackster](https://www.hackster.io/news/raspberry-pi-hikes-prices-by-up-to-150-as-the-ai-bubble-hits-hard-confirms-raspberry-pi-6-plans-711d4384a4dd)
- Orange Pi 5 / 5 Pro prices: [SpecPicks](https://specpicks.com/product/B0BN16ZLXB), [pricehistory.app](https://pricehistory.app/p/orange-pi-5-pro-8gb-rk3588s-lpddr5-Sa85rAce)
- IMX291 USB camera (Arducam B0200): [RobotShop](https://ca.robotshop.com/products/arducam-1080p-usb2-uvc-mini-camera-microphone-2mp-128in-cmos-imx291-100)
- IMX415 USB camera (4K option, §4): [Waveshare](https://www.waveshare.com/imx415-8mp-usb-camera-a.htm)
- u-blox MAX-M10S breakouts: [SparkFun](https://www.sparkfun.com/sparkfun-gnss-receiver-breakout-max-m10s-qwiic.html), [Uputronics via The Pi Hut](https://thepihut.com/collections/new-products-maker/products/ublox-max-m8q-breakout-for-active-antennas)
- Quectel EG25-G: [Waveshare](https://www.waveshare.com/EG25-G-mPCIe.htm), [Sixfab](https://sixfab.com/?p=899), [Newegg dongle kit](https://www.neweggbusiness.com/p/9B-0XM-06YP-00006)
- High-endurance microSD: [Samsung](https://www.samsung.com/ca/memory-storage/memory-card/memory-card-pro-endurance-256gb-mb-mj256ka-am/), [PriceSpy](https://pricespy.co.uk/product.php?p=6476970)


## BOM List Items - Raihan (9-17)

1. [Buck converter (x2)](https://www.amazon.com/dp/B0FYNCSV2Z?th=1)
2. 12/24 V delay-off timer relay:
   - [Link 1](https://www.amazon.com/dp/B0832MW9L4?psc=1)
   - [Link 2](https://www.amazon.com/dp/B0832MW9L4?psc=1)
3. [Optocoupler module](https://www.amazon.com/dp/B0B5373L4P?th=1)
4. [LED push button](https://www.amazon.com/dp/B0GSSS5YBH?th=1)
5. [Windshield mount](https://www.amazon.com/dp/B0DZ29PSDV?psc=1)
6. [Jumper cables](https://www.amazon.com/dp/B01EV70C78?th=1)
7. [USB-C cables](https://www.amazon.com/dp/B0CV34JBNM?th=1)
8. [3-pin connector](https://www.amazon.com/dp/B0D3LVLMP9?th=1)
9. [Dashcam kit](https://www.amazon.com/dp/B0CP7J78M5?th=1)
10. [Dashcam hardwire kit, 12/24 V](https://www.amazon.com/dp/B0BZYPW2JW?th=1)
