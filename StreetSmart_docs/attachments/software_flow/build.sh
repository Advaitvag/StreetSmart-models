#!/usr/bin/env bash
# Rebuild the Design 1 software-flow sheets from page1.py / page2.py.
# Writes ../Design_1_Prototype_Software_Flow_1_overview.png, ../Design_1_Prototype_Software_Flow_2_detection.png
# and StreetSmart_docs/Design_1_Prototype_Software_Flow.pdf.
# Needs python3, firefox (headless screenshots) and ImageMagick 7 (magick).
# Uses ../wiring_diagram/common.py and ../wiring_diagram/photos/.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
docs="$(cd "$here/../.." && pwd)"
cd "$here"

python3 page1.py
python3 page2.py

# Throwaway Firefox profile so this never touches a running browser session.
prof="$(mktemp -d)"
trap 'rm -rf "$prof"' EXIT
for n in 1 2; do
  firefox --headless --no-remote --profile "$prof" --window-size=3200,2200 \
    --screenshot "$here/page$n.png" "file://$here/page$n.html" >/dev/null 2>&1
done

mv page1.png ../Design_1_Prototype_Software_Flow_1_overview.png
mv page2.png ../Design_1_Prototype_Software_Flow_2_detection.png
magick ../Design_1_Prototype_Software_Flow_1_overview.png ../Design_1_Prototype_Software_Flow_2_detection.png \
  -units PixelsPerInch -density 300 -compress jpeg -quality 92 "$docs/Design_1_Prototype_Software_Flow.pdf"
echo "built: attachments/Design_1_Prototype_Software_Flow_{1_overview,2_detection}.png, Design_1_Prototype_Software_Flow.pdf"
