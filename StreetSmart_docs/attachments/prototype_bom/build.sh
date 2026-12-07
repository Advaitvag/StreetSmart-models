#!/usr/bin/env bash
# Rebuild StreetSmart_docs/Design_1_Prototype_BOM.pdf from make_proto_bom.py.
# Needs Python 3 with ReportLab (pip install reportlab) and the Noto Sans fonts in
# /usr/share/fonts/noto. Set PYTHON to use a venv: PYTHON=~/venv/bin/python ./build.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
docs="$(cd "$here/../.." && pwd)"

"${PYTHON:-python3}" "$here/make_proto_bom.py" "$docs/Design_1_Prototype_BOM.pdf"
echo "built: Design_1_Prototype_BOM.pdf"
