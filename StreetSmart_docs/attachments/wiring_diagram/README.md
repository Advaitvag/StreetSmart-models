# Design 1 prototype wiring diagram (source)

Source for `StreetSmart_docs/Design_1_Prototype_Wiring.pdf` and the two PNGs next to this folder. It shows where each part in `Design_1_Prototype_BOM.pdf` connects. The 3D-printed housing is left out.

| File | What it is |
|---|---|
| `page1.py` | Sheet 1: the whole unit; the power chain, and each part wired to its connector on a photo of the board, with the add-on board (16) outlined over the header |
| `page2.py` | Sheet 2: the add-on board (16) on the 40-pin header, pin by pin: the 5 V strip, the LED/button circuit, the GPS and fan wires, and a close-up photo of pin 1, and a top-view sketch of where the strip sits |
| `common.py` | Shared drawing helpers: part boxes with photos, wires, wire colours, legend |
| `photos/` | Part photos, cropped and shrunk |
| `build.sh` | Rebuilds the two PNGs and the PDF |
| `page1.html`, `page2.html` | Written by `build.sh`; open them in a browser to view a page |

To change a page, edit `page1.py` or `page2.py` and run `./build.sh`. It needs python3, Firefox and ImageMagick 7. Positions are in pixels on a 3200 × 2200 canvas. Wires to the board on sheet 1 are placed in the board photo's own pixels (`f()` in `page1.py`). The sketch on sheet 2 is drawn in millimetres from the board's top-left corner (`m()` in `page2.py`), measured on the same photo, so its positions are estimates, not datasheet values.

The style is kept plain on purpose: white background, square boxes with no shadows or badges, labels as plain text, straight wires with square corners, five wire colours (legend top right). A filled dot is a joint; an open circle is where a wire leaves the add-on board; a small arc is a wire crossing another without touching.

**The pin numbers on page 2 are a suggestion, not from the BOM.** They come from Orange Pi's "OrangePi 5 Max v1.1 Pin Definition" chart. The GPS is on UART3, using the `uart3-m1` overlay. This is untested on the 5 Max: the only report found has a serial GPS working on `uart3-m1` on the Orange Pi 5 Plus, a closely related board. Check that the overlay loads before soldering.

## Photo sources

The photos are from each part's Amazon listing, checked 2026-12-05.

| Photo | Part | ASIN |
|---|---|---|
| `opi.jpg` | Orange Pi 5 Max (from Orange Pi Official's 16 GB listing; the 6 GB board is a variant of it, B0HKVWP5G6) | B0HC2RRQY6 |
| `heatsinks.jpg`, `fan.jpg` | eleUniverse N515 kit (cropped from one photo) | B0D78KKR2P |
| `sd0.jpg` | SanDisk High Endurance 128 GB | B07NY23WBG |
| `rtc.jpg` | CR2032 with Molex 51021 lead (one cell cropped from the 20-pack photo) | B0DHV3KJSV |
| `cam0.jpg` | Arducam 12 MP USB camera B0433 | B0C1G73QZD |
| `gps0.jpg` | Beitian BE-280 | B0BV6295F9 |
| `wifi0.jpg` | Tenmory u.FL antennas | B09RWML982 |
| `button0.jpg` | uxcell 12 mm button with LED | B08HMG5GH9 |
| `npn1.jpg` | Chanzon 2N3904 | B083TNW1M1 |
| `res.jpg` | ELEGOO resistor kit (cropped) | B072BL2VX1 |
| `ram0.jpg` | RAM Twist-Lock suction cup base, RAP-224-1U (first listing photo, checked 2026-12-06) | B001447JYG |
| `jumper2.jpg` | ELEGOO jumper wires | B01EV70C78 |
| `addon0.jpg` | Add-on board: ZDE 2×20 female header (top) and one 2 × 8 cm board cropped from ELEGOO's size chart (bottom), checked 2026-12-06 | B0F7R4R72G, B072Z7Y19F |
| `bank0.jpg` | UGREEN Nexode 25,000 mAh | B0BJQ7F16T |
| `cable0.jpg` | Anker 240 W right-angle USB-C | B0CFZPSPBY |
| `trigger4.jpg` | AITRIP PD trigger board | B0D14D8PQZ |
| `buck.jpg` | PlusRoc buck converter (one of the two in the photo) | B0FYNCSV2Z |
| `lead1.jpg` | USB-C plug to bare wire, 18 AWG | B0GCH7Y83S |
| `fuseholder0.jpg` | VANSIHO inline fuse holder | B0FWKN4JDJ |
| `shrink0.jpg` | MILAPEAK heat shrink | B0771K1Z7Q |

The board positions and the converter's lead colours (output: yellow +, black −) were read from these photos.
