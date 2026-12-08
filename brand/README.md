# StreetSmart brand files

The S mark redrawn as vector geometry from `../StreetSmart_logo.png` (it matches that file to within 13/255 on
edge pixels at 220 px), with icons, lockups and banners made from it.

## Colours

| Name | Hex | Use |
|---|---|---|
| Ink | `#0D0F12` | Backgrounds, the top half of the mark on light backgrounds |
| Orange | `#FF5A1F` | The bottom half of the mark, accents |
| White | `#FFFFFF` | The top half of the mark and the wordmark on dark backgrounds |
| Muted | `#9AA0A8` | Taglines and secondary text on ink |

The wordmark and taglines are set in [Sora](https://github.com/sora-xor/sora-font) SemiBold and Regular (in
`fonts/`, SIL Open Font License, see `fonts/OFL.txt`). In the SVGs the text is converted to outlines, so they
need no font installed.

## Files

| File | What |
|---|---|
| `streetsmart-icon.svg` | App icon: the mark on the ink square. The source for every icon PNG and the ICOs |
| `streetsmart-icon-16px.svg` | The icon redrawn on the 16 px grid (2 px bars), used only for the 16 px sizes, where the full drawing blurs |
| `streetsmart-mark.svg`, `streetsmart-mark-ink.svg` | The mark alone, transparent, cropped tight: white + orange for dark backgrounds, ink + orange for light ones |
| `streetsmart-lockup.svg`, `streetsmart-lockup-ink.svg` | Mark + "StreetSmart" wordmark, transparent, for dark and for light backgrounds |
| `favicon.ico` | 16, 32 and 48 px, for websites |
| `streetsmart.ico` | 16 to 256 px, for Windows shortcuts and apps |
| `png/streetsmart-icon-<size>.png` | The app icon at 16, 32, 48, 64, 128, 180 (Apple touch icon), 192 and 512 (Android and web app manifests), 256 and 1024 px |
| `png/streetsmart-mark[-ink]-<height>.png` | The transparent mark, 256, 512 and 1024 px tall |
| `png/streetsmart-lockup[-ink].png` | The lockups, 2659 x 347 |
| `banners/streetsmart-banner-<w>x<h>.png` | The lockup, the tagline and the device render, at 1500x500 (X header, website strip), 1584x396 (LinkedIn), 1200x630 (link previews) and 1280x640 (GitHub social preview) |
| `banners/streetsmart-banner-plain-<w>x<h>.svg/.png` | The same without the render, with the mark as a large graphic cropped at the right, at 1500x500 and 1200x630 |

On a website:

```html
<link rel="icon" href="favicon.ico" sizes="16x16 32x32 48x48">
<link rel="icon" href="streetsmart-icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="png/streetsmart-icon-180.png">
<meta property="og:image" content="banners/streetsmart-banner-1200x630.png">
```

## Rebuild

```bash
./make_icons.sh                                # PNGs and ICOs from the SVGs (rsvg-convert, ImageMagick 7)
../.venv/bin/python make_banners.py            # lockups and banners (Inkscape 1.x, fontTools)
```

The banners with the device use `StreetSmart_docs/attachments/device_render/out/hero.png`; rebuild that first if
the render changes. Sizes, margins and the tagline are at the top of `make_banners.py`. LinkedIn and X place the
profile picture over the lower left of a header, so check the 1584x396 and 1500x500 banners once uploaded.
