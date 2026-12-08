#!/usr/bin/env bash
# Rebuild the PNG and ICO files from the SVGs in this folder. Needs rsvg-convert (librsvg) and ImageMagick 7.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p png

# the app icon (mark on the ink square), at the sizes browsers, phones and desktops ask for
rsvg-convert -w 16 -h 16 streetsmart-icon-16px.svg -o png/streetsmart-icon-16.png   # drawn on the pixel grid
for s in 24 32 48 64 128 180 192 256 512 1024; do
    rsvg-convert -w "$s" -h "$s" streetsmart-icon.svg -o "png/streetsmart-icon-$s.png"
done

# the mark alone, transparent, by height: white + orange for dark backgrounds, ink + orange for light ones
for s in 256 512 1024; do
    rsvg-convert -h "$s" streetsmart-mark.svg -o "png/streetsmart-mark-$s.png"
    rsvg-convert -h "$s" streetsmart-mark-ink.svg -o "png/streetsmart-mark-ink-$s.png"
done

# favicon.ico: the three sizes browsers use; streetsmart.ico: up to 256 px for Windows shortcuts and apps
magick png/streetsmart-icon-{16,32,48}.png favicon.ico
magick png/streetsmart-icon-{16,24,32,48,64,128,256}.png streetsmart.ico

rm -f png/streetsmart-icon-24.png   # only needed inside the .ico
echo "made: $(ls png | wc -l) PNGs, favicon.ico, streetsmart.ico"
