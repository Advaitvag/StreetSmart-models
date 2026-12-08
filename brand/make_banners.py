"""Build the StreetSmart lockups and banners.

Run with a Python that has fontTools (the repo's .venv does):  .venv/bin/python brand/make_banners.py
Needs Inkscape 1.x on PATH. Sora comes from brand/fonts/ (SIL Open Font License), so nothing has to be installed.

Text is set in Sora by Inkscape (which applies the font's kerning) and converted to outlines, so the SVGs render
the same anywhere. Banners with the device use the transparent hero render from
StreetSmart_docs/attachments/device_render/out/hero.png; run that project's build first if it is missing.
"""
import os
import subprocess
import sys
import tempfile

from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FONTS = os.path.join(HERE, "fonts")
OUT = os.path.join(HERE, "banners")
HERO = os.path.join(ROOT, "StreetSmart_docs", "attachments", "device_render", "out", "hero.png")

INK, ORANGE, WHITE, MUTED = "#0D0F12", "#FF5A1F", "#FFFFFF", "#9AA0A8"
WORDMARK = "StreetSmart"
TAGLINE = "Spots potholes from the windshield"

# the mark on its 1000-unit grid (see streetsmart-icon.svg); its outline spans x 205..795, y 180..820
MARK_TOP = "M780 180H400A195 195 0 0 0 400 570H470V430H400A55 55 0 0 1 400 320H780Z"
MARK_BOTTOM = "M220 820H600A195 195 0 0 0 600 430H530V570H600A55 55 0 0 1 600 680H220Z"
MARK_X0, MARK_Y0, MARK_W, MARK_H = 205, 180, 590, 640

# hero.png: the device (suction cup to base) in source pixels, and the image size
HERO_BOX = (506, 146, 1411, 945)
HERO_SIZE = (1920, 1080)

CAP = 0.73                 # Sora cap height, in em
MARK_SCALE = 1.32          # mark height / cap height
MARK_GAP = 0.36            # space between mark and wordmark / mark height
TRACKING = -0.01           # wordmark letter spacing, in em


def advance(font_file, text, size, tracking=0.0):
    """Width of a line of text from the font's advance widths (kerning ignored, so a slight overestimate)."""
    f = TTFont(font_file)
    cmap, hmtx, upm = f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm
    return sum(hmtx[cmap[ord(c)]][0] for c in text) * size / upm + tracking * size * (len(text) - 1)


SEMIBOLD = os.path.join(FONTS, "Sora-SemiBold.ttf")
REGULAR = os.path.join(FONTS, "Sora-Regular.ttf")


def lockup(x, baseline, size, word_fill=WHITE, top_fill=None):
    """SVG for mark + wordmark with the wordmark's baseline at `baseline`. Returns (svg, right edge, top, bottom)."""
    cap = CAP * size
    mh = MARK_SCALE * cap
    mw = mh * MARK_W / MARK_H
    mtop = baseline - cap / 2 - mh / 2
    k = mh / MARK_H
    mark = (f'<g transform="translate({x:.2f} {mtop:.2f}) scale({k:.5f}) translate({-MARK_X0} {-MARK_Y0})">'
            f'<path fill="{top_fill or word_fill}" d="{MARK_TOP}"/><path fill="{ORANGE}" d="{MARK_BOTTOM}"/></g>')
    tx = x + mw + MARK_GAP * mh
    text = (f'<text x="{tx:.2f}" y="{baseline:.2f}" font-family="Sora" font-weight="600" font-size="{size:.2f}" '
            f'letter-spacing="{TRACKING * size:.3f}" fill="{word_fill}">{WORDMARK}</text>')
    right = tx + advance(SEMIBOLD, WORDMARK, size, TRACKING)
    return mark + text, right, mtop, mtop + mh


def tagline(x, baseline, size, fill=MUTED):
    svg = (f'<text x="{x:.2f}" y="{baseline:.2f}" font-family="Sora" font-weight="400" font-size="{size:.2f}" '
           f'fill="{fill}">{TAGLINE}</text>')
    return svg, x + advance(REGULAR, TAGLINE, size)


def doc(w, h, body, bg=INK):
    rect = f'<rect width="{w}" height="{h}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"><title>StreetSmart</title>{rect}{body}</svg>')


def text_block(x, cy, size):
    """Lockup with the tagline under it, centred vertically on cy. Returns (svg, right edge)."""
    tsize = 0.31 * size
    # block height: mark (MARK_SCALE * cap) + gap + tagline cap height
    mh = MARK_SCALE * CAP * size
    gap = 0.42 * size
    block = mh + gap + CAP * tsize
    top = cy - block / 2
    baseline = top + mh / 2 + CAP * size / 2
    lk, r1, _, mbot = lockup(x, baseline, size)
    tg, r2 = tagline(x, mbot + gap + CAP * tsize, tsize)
    return lk + tg, max(r1, r2)


def hero_image(w, h, device_h, device_right):
    """The hero render scaled so the device is device_h tall, its right edge at device_right, centred vertically,
    and the image's bottom edge (where the floor glow is cut) at or below the banner's bottom."""
    s = device_h / (HERO_BOX[3] - HERO_BOX[1])
    x = device_right - HERO_BOX[2] * s
    y = h / 2 - (HERO_BOX[1] + HERO_BOX[3]) / 2 * s
    if y + HERO_SIZE[1] * s < h:
        y = h - HERO_SIZE[1] * s
    svg = (f'<image x="{x:.2f}" y="{y:.2f}" width="{HERO_SIZE[0] * s:.2f}" height="{HERO_SIZE[1] * s:.2f}" '
           f'xlink:href="{HERO}" preserveAspectRatio="none"/>')
    return svg, x + HERO_BOX[0] * s


# name: (width, height, wordmark size, left margin, device height, device right edge)
DEVICE_BANNERS = {
    "streetsmart-banner-1500x500": (1500, 500, 74, 110, 400, 1395),     # X header, wide website strip
    "streetsmart-banner-1584x396": (1584, 396, 60, 150, 320, 1440),     # LinkedIn
    "streetsmart-banner-1200x630": (1200, 630, 68, 80, 420, 1135),      # link previews (Open Graph)
    "streetsmart-banner-1280x640": (1280, 640, 72, 86, 430, 1210),      # GitHub social preview
}

PLAIN_BANNERS = {
    "streetsmart-banner-plain-1500x500": (1500, 500, 74, 110),
    "streetsmart-banner-plain-1200x630": (1200, 630, 64, 84),
}


def giant_mark(w, h):
    """The mark at banner scale, cut off by the right and bottom edges: the top half a shade above the ground,
    the bottom half in full orange. An abstract graphic for the plain banners."""
    mh = 1.1 * h
    k = mh / MARK_H
    x = w - 0.75 * MARK_W * k
    y = h / 2 - mh / 2
    return (f'<g transform="translate({x:.2f} {y:.2f}) scale({k:.5f}) translate({-MARK_X0} {-MARK_Y0})">'
            f'<path fill="#171A1F" d="{MARK_TOP}"/><path fill="{ORANGE}" d="{MARK_BOTTOM}"/></g>'), x


def inkscape(src, svg_out=None, png_out=None, env=None, dpi=96, fit=None):
    """Text to outlines (SVG), then PNG. fit=margin in px trims the page to the drawing plus that margin."""
    area = ["--export-area-drawing", f"--export-margin={fit}"] if fit is not None else []
    if svg_out:
        subprocess.run(["inkscape", src, "--export-text-to-path", "--export-plain-svg", "--export-type=svg",
                        *area, f"--export-filename={svg_out}"], check=True, env=env, capture_output=True)
    if png_out:
        subprocess.run(["inkscape", svg_out or src, "--export-type=png", f"--export-filename={png_out}",
                        f"--export-dpi={dpi}", "--export-background-opacity=0"],
                       check=True, env=env, capture_output=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="banners_")
    conf = os.path.join(tmp, "fonts.conf")
    with open(conf, "w") as f:
        f.write('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
                '<include ignore_missing="yes">/etc/fonts/fonts.conf</include>'
                f'<dir>{FONTS}</dir><cachedir>{tmp}/cache</cachedir></fontconfig>')
    env = dict(os.environ, FONTCONFIG_FILE=conf)

    def build(name, svg, keep_svg=True, svg_dir=OUT, png_dir=OUT, dpi=96, fit=None):
        src = os.path.join(tmp, name + ".src.svg")
        with open(src, "w") as f:
            f.write(svg)
        svg_out = os.path.join(svg_dir if keep_svg else tmp, name + ".svg")
        inkscape(src, svg_out=svg_out, png_out=os.path.join(png_dir, name + ".png"), env=env, dpi=dpi, fit=fit)
        return svg_out

    # lockups (transparent), next to the icons: white wordmark for dark backgrounds, ink for light ones.
    # Set at a 120 px wordmark with no padding (the page is trimmed to the outlines); the PNG is 3x that.
    size = 120
    for name, fill in (("streetsmart-lockup", WHITE), ("streetsmart-lockup-ink", INK)):
        cap = CAP * size
        mh = MARK_SCALE * cap
        body, right, top, bottom = lockup(0, mh / 2 + cap / 2, size, word_fill=fill)
        build(name, doc(round(right) + 10, round(mh) + 10, body, bg=None), svg_dir=HERE,
              png_dir=os.path.join(HERE, "png"), dpi=288, fit=0)

    for name, (w, h, size, ml, dh, dright) in DEVICE_BANNERS.items():
        if not os.path.exists(HERO):
            sys.exit(f"missing {HERO}: run the device_render build first")
        img, dleft = hero_image(w, h, dh, dright)
        txt, tright = text_block(ml, h / 2, size)
        if tright > dleft - 0.04 * w:
            sys.exit(f"{name}: text ends at {tright:.0f}, too close to the device at {dleft:.0f}")
        build(name, doc(w, h, img + txt), keep_svg=False)   # the SVG would link to a 3 MB render: PNG only

    for name, (w, h, size, ml) in PLAIN_BANNERS.items():
        mark, mleft = giant_mark(w, h)
        txt, tright = text_block(ml, h / 2, size)
        if tright > mleft - 0.03 * w:
            sys.exit(f"{name}: text ends at {tright:.0f}, runs into the graphic at {mleft:.0f}")
        build(name, doc(w, h, mark + txt))
    print("wrote", ", ".join(sorted(os.listdir(OUT))))


if __name__ == "__main__":
    main()
