"""Build StreetSmart_docs/Design_1_Prototype_BOM.pdf in the style of Design_1_BOM.pdf.

Data comes from StreetSmart_docs/Design_1_Hardware_BOM.md (§2.1 and the shopping
lists), prices checked on Amazon 2026-12-05 (items 1, 9 and 16b on 2026-12-06; items 6 and
16a on 2026-12-07).

Usage: python3 make_proto_bom.py <output.pdf>   (or ./build.sh, which writes the real file)
The rows are typed in by hand below; the assert on the total stops the build if they
drift from the BOM's Amazon order.
"""
import sys
from reportlab.lib.colors import Color, white
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer

OUT = sys.argv[1]

pdfmetrics.registerFont(TTFont("NotoSans", "/usr/share/fonts/noto/NotoSans-Regular.ttf"))
pdfmetrics.registerFont(TTFont("NotoSans-Bold", "/usr/share/fonts/noto/NotoSans-Bold.ttf"))

# Colors taken from Design_1_BOM.pdf's content stream.
NAVY = Color(.121569, .227451, .372549)
LINK = Color(.113725, .372549, .705882)
GREY = Color(.372549, .419608, .478431)
GRID = Color(.835294, .854902, .890196)
ALT = Color(.94902, .956863, .972549)

base = dict(fontName="NotoSans", fontSize=8.5, leading=10.5)
P = ParagraphStyle("p", **base)
PB = ParagraphStyle("pb", **{**base, "fontName": "NotoSans-Bold"})
PI = ParagraphStyle("pi", **{**base, "leftIndent": 8})
PG = ParagraphStyle("pg", **{**base, "textColor": GREY})
PL = ParagraphStyle("pl", **{**base, "fontSize": 7.5})  # link size in Design_1_BOM.pdf
PGI = ParagraphStyle("pgi", **{**base, "textColor": GREY, "leftIndent": 8})
PR = ParagraphStyle("pr", **{**base, "alignment": TA_RIGHT})
PGR = ParagraphStyle("pgr", **{**base, "alignment": TA_RIGHT, "textColor": GREY})
HDR = ParagraphStyle("h", **{**base, "fontName": "NotoSans-Bold", "textColor": white})
HDRR = ParagraphStyle("hr", parent=HDR, alignment=TA_RIGHT)
TITLE = ParagraphStyle("t", fontName="NotoSans-Bold", fontSize=18, leading=22, textColor=NAVY)
SUB = ParagraphStyle("s", fontName="NotoSans", fontSize=8.5, leading=11, textColor=GREY)
NOTE = ParagraphStyle("n", fontName="NotoSans", fontSize=7.5, leading=9.5, textColor=GREY,
                      leftIndent=8, bulletIndent=0)

# kind: main | sub | group | backup | optional
# (kind, number, component, purpose, cost, asin)
ROWS = [
    ("main", "1", "Orange Pi 5 Max, 6 GB (RK3588, Wi-Fi 6E), sold by Orange Pi Official",
     "Main computer: capture, encoding, NPU detection, GPS tagging, upload", 168.99, "B0HKVWP5G6"),
    ("backup", "", "Backup board: Orange Pi 5 Pro, 6 GB (RK3588S, same NPU), same seller",
     "Only if item 1 sells out; GPS wires move to pins 37 and 40", 162.99, "B0HJW4P5Q2"),
    ("main", "2", "eleUniverse N515 heatsinks with 5 V fan",
     "Stops throttling in a hot cabin", 15.99, "B0D78KKR2P"),
    ("main", "3", "SanDisk High Endurance 128 GB microSD",
     "OS, rolling video storage, upload queue", 36.99, "B07NY23WBG"),
    ("backup", "", "Backup: Samsung PRO Endurance 128 GB",
     "Only if item 3 sells out", 76.99, "B09WB1857W"),
    ("main", "4", "CR2032 RTC battery with Molex 51021 2-pin lead (20-pack)",
     "Keeps the clock running while off", 19.99, "B0DHV3KJSV"),
    ("main", "5", "Arducam 12 MP USB camera (B0433), 110° M12 lens",
     "Road video, 1080p at 30 fps", 59.99, "B0C1G73QZD"),
    ("backup", "", "Backup camera: Arducam 1080p USB, Sony IMX291, 100° lens",
     "Only if item 5 sells out", 66.99, "B07ZRJDTBQ"),
    ("main", "6", "ATGM336H GPS + BeiDou modules, PPS output, antenna on a lead (3-pack)",
     "Position, speed, heading and UTC time", 24.99, "B0HFBWGVX4"),
    ("backup", "", "Backup GPS: GT-U7 modules (u-blox 7), PPS output, antenna on a lead (2-pack)",
     "Only if item 6 sells out", 19.95, "B07P8YMVNT"),
    ("main", "7", "Tenmory dual-band Wi-Fi antennas, u.FL (pair)",
     "Depot Wi-Fi connection", 9.29, "B09RWML982"),
    ("group", "8", "Status LED and button", "Unit status and safe shutdown", None, None),
    ("sub", "8a", "uxcell 12 mm momentary button, 3–6 V blue LED",
     "Press to shut down; LED shows state", 7.89, "B08HMG5GH9"),
    ("backup", "", "Backup: uxcell flat-head version",
     "Only if item 8a sells out", 9.99, "B08HLZ4GJY"),
    ("sub", "8b", "Chanzon 2N3904 NPN transistors (100-pack)",
     "Switches the 5 V LED from a 3.3 V GPIO", 6.99, "B083TNW1M1"),
    ("backup", "", "Backup: HiLetgo 2N3904 (100-pack)",
     "Only if item 8b sells out", 5.89, "B07X5RXSX1"),
    ("sub", "8c", "ELEGOO resistor kit, 1/4 W 1% (525 pieces)",
     "1 kΩ and 10 kΩ for the LED transistor", 9.99, "B072BL2VX1"),
    ("backup", "", "Backup: LuminologyPro resistor kit (1,000 pieces)",
     "Only if item 8c sells out", 6.49, "B0F4P352BB"),
    ("group", "9", "Windshield mount",
     "Holds the unit behind the mirror, with no adhesive on the glass", None, None),
    ("sub", "9a", "RAM Twist-Lock suction cup base, RAP-224-1U",
     "Holds the housing on the windshield; twist to fix or release", 17.49, "B001447JYG"),
    ("sub", "9b", "3M VHB 5952 tape, 1/2 in × 15 ft",
     "Small spring pads on the lid's posts, inside the housing", 12.99, "B01BT0A6MG"),
    ("backup", "", "Backup: 3M VHB 5952, 1 in × 15 ft",
     "Only if item 9b sells out", 17.99, "B01BU7038A"),
    ("main", "10", "ELEGOO jumper wires (120)",
     "Bench wiring; button leads (plugs cut off)", 6.98, "B01EV70C78"),
    ("backup", "", "Backup: ELEGOO female-to-female jumpers (40)",
     "Only if item 10 sells out", 6.29, "B0H6F428L1"),
    ("main", "11", "UGREEN Nexode power bank, 25,000 mAh, 145 W",
     "Powers the unit; charges from the car while driving", 63.99, "B0BJQ7F16T"),
    ("backup", "", "Backup bank: Anker 25K, 165 W",
     "Only if item 11 fails the dropout test", 119.99, "B0DCBB2YTR"),
    ("main", "12", "Anker 240 W USB-C to right-angle USB-C, 6 ft (2-pack)",
     "Bank to unit, taped along the windshield", 15.99, "B0CFZPSPBY"),
    ("backup", "", "Backup: UGREEN 240 W USB-C cable, 6.6 ft",
     "Only if item 12 sells out or the route needs more than 5.5 ft", 13.99, "B09PB8DJ28"),
    ("group", "13", "Converter kit (inside the housing)",
     "Bank's 20 V to the board's 5 V at 5 A", None, None),
    ("sub", "13a", "AITRIP USB-C PD trigger boards, set to 20 V (5-pack)",
     "Asks the bank for 20 V", 9.99, "B0D14D8PQZ"),
    ("sub", "13b", "PlusRoc 8–32 V to 5 V, 5 A buck converter (2-pack)",
     "20 V to 5 V for the board", 14.99, "B0FYNCSV2Z"),
    ("sub", "13c", "USB-C plug to bare wire, 18 AWG, 6 A, 1 ft (4-pack)",
     "Power lead from converter to board", 9.99, "B0GCH7Y83S"),
    ("group", "14", "Inline fuse",
     "Blows before a converter fault can heat the housing", None, None),
    ("sub", "14a", "VANSIHO inline mini blade fuse holders, 3 A fuses (2-pack)",
     "Fuse between trigger board and converter", 4.99, "B0FWKN4JDJ"),
    ("sub", "14b", "Bussmann ATM-2 2 A mini blade fuses (5-pack)",
     "2 A fuse for the Wi-Fi-only unit", 7.32, "B007D5ID5Y"),
    ("main", "15", "MILAPEAK adhesive-lined heat shrink tubing (270 pieces)",
     "Seals the solder joints", 12.49, "B0771K1Z7Q"),
    ("group", "16", "Add-on board on the 40-pin header",
     "Holds the LED circuit; GPS, fan and button wires solder to it", None, None),
    ("sub", "16a", "ELEGOO double-sided perfboard kit (32 boards)",
     "One 2 × 8 cm board, cut to the header's length", 9.99, "B072Z7Y19F"),
    ("backup", "", "Backup: WWZMDiB perfboard kit (15 boards, five of them 2 × 8 cm)",
     "Only if item 16a sells out", 9.99, "B0CMZL4T6J"),
    ("sub", "16b", "ZDE 2×20 female headers, short pins (6-pack)",
     "Plugs the strip onto the board's header", 6.99, "B0F7R4R72G"),
]

total = round(sum(r[4] for r in ROWS if r[0] in ("main", "sub") and r[4]), 2)
assert total == 555.29, total  # must match the BOM's Amazon order (subtotal less the housing)


def link(asin):
    if not asin:
        return Paragraph("Printed by the team (estimate)", PG)
    return Paragraph(f'<link href="https://www.amazon.com/dp/{asin}" color="#1D5FB4">'
                     f'<u>amazon.com/dp/{asin}</u></link>', PL)


data = [[Paragraph("#", HDR), Paragraph("Component", HDR), Paragraph("Purpose", HDR),
         Paragraph("Cost", HDRR), Paragraph("Link", HDR)]]
for kind, num, comp, purp, cost, asin in ROWS:
    if kind == "group":
        data.append([Paragraph(num, P), Paragraph(comp, PB), Paragraph(purp, P), "", ""])
    elif kind in ("backup", "optional"):
        data.append(["", Paragraph(comp, PGI), Paragraph(purp, PG),
                     Paragraph(f"(${cost:,.2f})", PGR), link(asin)])
    else:
        data.append([Paragraph(num, P), Paragraph(comp, PI if kind == "sub" else P),
                     Paragraph(purp, P), Paragraph(f"${cost:,.2f}", PR), link(asin)])
data.append(["", Paragraph("Total", HDR), "", Paragraph(f"${total:,.2f}", HDRR), ""])

# Column widths from Design_1_BOM.pdf: 28, 194, 144, 50, 124 (540 pt).
t = Table(data, colWidths=[28, 194, 144, 50, 124], repeatRows=1)
style = [
    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
    ("BACKGROUND", (0, -1), (-1, -1), NAVY),
    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ("TOPPADDING", (0, 0), (-1, -1), 3),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ("LINEBELOW", (0, 0), (-1, -1), 0.5, GRID),
    ("BOX", (0, 0), (-1, -1), 0.5, GRID),
]
for i in range(2, len(data) - 1, 2):
    style.append(("BACKGROUND", (0, i), (-1, i), ALT))
t.setStyle(TableStyle(style))

notes = [
    "Grey rows are backups, bought only if the main pick sells out (the backup bank only if the "
    "UGREEN fails the plug/unplug dropout test). They and the optional car charger are not in the total.",
    "Low on stock on 2026-12-05, so order these first: the GPS (2 left), resistor kit (1), "
    "USB-C cable (5), jumper wires (13) and transistors (18).",
    "2026-12-07: the Beitian BE-280 GPS (B0BV6295F9, $21.98) now arrives December 24 to January 8, so "
    "its backup, the ATGM336H 3-pack (in stock, Prime delivery December 9), became item 6 and the GT-U7 "
    "2-pack became the backup. The ELEGOO perfboard kit (16a) is down to 5 left, so it got a backup.",
    "Buy the board from Orange Pi Official, the seller Orange Pi's website links to, not the same-price "
    "listing from the seller named \"Orange Pi\" (B0HL8738C1). Check the RAM with free -h when it arrives.",
    "The total is the Amazon order. The 3D-printed housing and tools (multimeter, USB-C power meter, "
    "soldering iron, heat gun, wire strippers, calipers, utility knife) are not included. Details and wiring: "
    "Design_1_Hardware_BOM.md.",
]


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("NotoSans", 7.5)
    canvas.setFillColor(GREY)
    canvas.drawRightString(letter[0] - 36, 24, f"Page {doc.page}")
    canvas.restoreState()


doc = SimpleDocTemplate(OUT, pagesize=letter, leftMargin=36, rightMargin=36, topMargin=36,
                        bottomMargin=40, title="StreetSmart Design 1 Prototype Bill of Materials",
                        author="StreetSmart Team")
story = [Paragraph("StreetSmart: Design 1 Prototype Bill of Materials", TITLE), Spacer(1, 3),
         Paragraph("Windshield unit on a USB-C power bank, Wi-Fi only (first pilot). "
                   "Amazon prices and stock checked 2026-12-05 (items 1, 9 and 16b on 2026-12-06; "
                   "items 6 and 16a on 2026-12-07).", SUB), Spacer(1, 8), t]
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print("total", total)
