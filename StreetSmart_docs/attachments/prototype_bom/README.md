# Design 1 prototype BOM PDF (source)

Source for `StreetSmart_docs/Design_1_Prototype_BOM.pdf`, the shopping table for the first pilot unit.

| File | What it is |
|---|---|
| `make_proto_bom.py` | The table rows, styles and layout (ReportLab) |
| `build.sh` | Rebuilds the PDF |

To change the PDF, edit the `ROWS` list in `make_proto_bom.py` and run `./build.sh`. It needs Python 3 with ReportLab (`pip install reportlab`) and the Noto Sans fonts in `/usr/share/fonts/noto`; to use a venv, run `PYTHON=/path/to/venv/bin/python ./build.sh`.

The rows are copied by hand from `Design_1_Hardware_BOM.md` (§2.1 and the shopping lists), so change both together. The script asserts the total: when a price changes, update the `assert total == ...` line to the BOM's new Amazon order, or the build stops. Grey rows (backups and optional parts) are left out of the total.

The `notes` list in the script is not printed in the PDF (it was never added to the page); it is kept as a record.
