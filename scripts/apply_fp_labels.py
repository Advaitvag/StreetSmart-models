#!/usr/bin/env python3
"""Apply the team's fp_labeler labels to an existing Stage-2 proposal file.

Re-labels a ``harvest_*_proposals.py`` output without re-running Stage 1 (rules
in ``fp_labels.relabel_proposals``) and writes a new file; the input is never
changed. A summary goes to ``<out>.summary.json``.

    .venv/bin/python scripts/apply_fp_labels.py \\
        --src runs/stage1_proposals_oof2/proposals_train.jsonl \\
        --out runs/stage1_proposals_oof2_fp/proposals_train.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fp_labels import relabel_file  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--labeler-dir", default="fp_labeler")
    ap.add_argument("--match-iou", type=float, default=0.5)
    ap.add_argument("--no-add-unmatched", action="store_true", help="don't add team boxes that match no proposal")
    ap.add_argument("--positive", default="pothole,degraded_road,crack",
                    help="team labels that are positives (pothole-only run: 'pothole')")
    ap.add_argument("--no-dataset-cracks", action="store_true",
                    help="don't make proposals on RDD/CuratedRGB crack boxes positive (pothole-only run)")
    a = ap.parse_args()
    src, out = Path(a.src).resolve(), Path(a.out).resolve()
    if src == out:
        raise SystemExit("--out must differ from --src (the input is kept unchanged)")
    out.parent.mkdir(parents=True, exist_ok=True)
    positive = frozenset(x.strip() for x in a.positive.split(",") if x.strip())
    st = relabel_file(src, out, a.labeler_dir, ".", a.match_iou, not a.no_add_unmatched,
                      not a.no_dataset_cracks, positive)
    st.update({"src": str(src), "out": str(out), "match_iou": a.match_iou, "positive": sorted(positive),
               "dataset_cracks": not a.no_dataset_cracks, "created": datetime.now().isoformat()})
    Path(str(out) + ".summary.json").write_text(json.dumps(st, indent=1) + "\n")
    print(json.dumps(st, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
