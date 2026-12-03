#!/usr/bin/env python3
"""Evaluate an OpenAI-compatible VLM as a Stage-2 verifier on YOLO candidate boxes.

Builds a deterministic benchmark of candidate boxes (conf >= 0.15, area >= 0.0005)
from cached ``eval_false_alarms.py`` predictions on non-Bharat test and
pothole-free frames:
  - ``tp``: true-positive pothole boxes matched to GT (IoU >= 0.5)
  - ``neg_fp``: all false-alarm boxes on non-Bharat pothole-free frames
  - ``pos_fp``: unmatched boxes on non-Bharat pothole test frames (IoU < 0.5)

For each candidate, sends (1) a zoomed crop with the candidate box drawn in red
and (2) the wider frame with the candidate box drawn in red, and scores whether
the VLM retains true potholes while rejecting false alarms.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import random
import re
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from eval_false_alarms import match, read_boxes

PROMPT = (
    "Inspect the road region inside the red box. Image 1 is a zoomed crop; Image 2 shows the wider road context.\n"
    "Classify what is inside the red box using strict pothole criteria:\n"
    "- pothole: hole in paved road where surface material is missing, with a visible broken rim/edge and depth, exposed aggregate/base, or water inside a visible hole rim.\n"
    "- crack: linear or alligator crack with no broken-out missing pavement.\n"
    "- manhole: manhole cover, drain grate, utility cap, or ironwork.\n"
    "- patch: flush asphalt repair patch or tar seam.\n"
    "- shadow_wet: shadow, intact wet pavement, puddle with no visible hole rim, glare, or reflection.\n"
    "- other: lane paint, debris, curb, vehicle, gravel/unpaved shoulder, or plain road.\n"
    'Reply ONLY with valid JSON: {"label":"<one of above>","is_pothole":true/false}'
)


def encode_candidate(img_path: str, box: list[float], wide_max: int = 640, crop_max: int = 384) -> tuple[str, str]:
    """Render zoomed crop + wide context JPEG data URLs for one normalized xyxy box."""
    img = cv2.imread(img_path)
    if img is None:
        raise FileNotFoundError(img_path)
    h, w = img.shape[:2]
    x1, y1, x2, y2 = box[:4]
    px1, py1, px2, py2 = int(round(x1 * w)), int(round(y1 * h)), int(round(x2 * w)), int(round(y2 * h))
    px1, py1 = max(0, min(w - 2, px1)), max(0, min(h - 2, py1))
    px2, py2 = max(px1 + 1, min(w - 1, px2)), max(py1 + 1, min(h - 1, py2))

    wide = img.copy()
    cv2.rectangle(wide, (px1, py1), (px2, py2), (0, 0, 255), max(2, min(w, h) // 200))
    wscale = min(1.0, wide_max / max(h, w))
    if wscale < 1.0:
        wide = cv2.resize(wide, (max(32, int(w * wscale)), max(32, int(h * wscale))), interpolation=cv2.INTER_AREA)

    bw, bh = max(px2 - px1, 12), max(py2 - py1, 12)
    pad = max(int(0.65 * max(bw, bh)), 28)
    cx1, cy1 = max(0, px1 - pad), max(0, py1 - pad)
    cx2, cy2 = min(w, px2 + pad), min(h, py2 + pad)
    crop = img[cy1:cy2, cx1:cx2].copy()
    cv2.rectangle(
        crop,
        (px1 - cx1, py1 - cy1),
        (px2 - cx1, py2 - cy1),
        (0, 0, 255),
        max(2, min(crop.shape[:2]) // 100),
    )
    cscale = min(1.0, crop_max / max(crop.shape[:2]))
    if cscale < 1.0:
        crop = cv2.resize(
            crop,
            (max(32, int(crop.shape[1] * cscale)), max(32, int(crop.shape[0] * cscale))),
            interpolation=cv2.INTER_AREA,
        )

    def to_b64(mat: np.ndarray) -> str:
        ok, buf = cv2.imencode(".jpg", mat, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not ok:
            raise RuntimeError(f"imencode failed for {img_path}")
        return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()

    return to_b64(crop), to_b64(wide)


def build_candidates(
    split_dir: Path,
    neg_dir: Path,
    neg_list: Path,
    preds_path: Path,
    min_conf: float = 0.15,
    min_area: float = 0.0005,
    n_tp: int = 80,
    n_pos_fp: int = 60,
    seed: int = 0,
) -> list[dict]:
    """Sample stratified TP / pos_fp plus all non-Bharat neg_fp candidates."""
    rng = random.Random(seed)
    split = split_dir.resolve()
    nd = neg_dir.resolve()
    preds = json.loads(preds_path.read_text())["preds"]

    src_rows = [r for r in csv.DictReader(open(split / "sources.csv")) if r["split"] == "test"]
    test = {str(split / "test/images" / r["image"]): r["source"] for r in src_rows}
    gts = {p: read_boxes(split / "test/labels" / f"{Path(p).stem}.txt") for p in test}

    neg = {p: f"{test[p]} empty" for p in test if len(gts[p]) == 0}
    for r in csv.DictReader(open(nd / "negatives.csv")):
        if r["split"] == "test":
            neg[str(nd / "test/images" / r["image"])] = f"{r['source']} {r['kind']}"
    if neg_list.exists():
        for line in open(neg_list):
            s, p = line.rstrip("\n").split("\t")
            if s == "test":
                neg[str(Path(p).resolve())] = "Stellenbosch empty"

    tps: list[dict] = []
    pos_fps: list[dict] = []
    for p, source in sorted(test.items()):
        if source == "BharatPotHole":
            continue
        pr = np.array(preds.get(p, []), dtype=float).reshape(-1, 5)
        if not len(pr):
            continue
        pr = pr[np.argsort(-pr[:, 4])]
        tp_flags, keep = match(pr, gts[p], min_area)
        for b, is_tp, kp in zip(pr, tp_flags, keep):
            if not kp or b[4] < min_conf:
                continue
            item = {
                "kind": "tp" if is_tp else "pos_fp",
                "source": source,
                "image": p,
                "box": [float(v) for v in b[:4]],
                "conf": float(b[4]),
                "area": float((b[2] - b[0]) * (b[3] - b[1])),
            }
            (tps if is_tp else pos_fps).append(item)

    neg_fps: list[dict] = []
    for p, group in sorted(neg.items()):
        if group.startswith("BharatPotHole"):
            continue
        for b in preds.get(p, []):
            aa = (b[2] - b[0]) * (b[3] - b[1])
            if b[4] >= min_conf and aa >= min_area:
                neg_fps.append({
                    "kind": "neg_fp",
                    "source": group,
                    "image": p,
                    "box": [float(v) for v in b[:4]],
                    "conf": float(b[4]),
                    "area": float(aa),
                })

    def stratified_sample(pool: list[dict], target_n: int) -> list[dict]:
        if len(pool) <= target_n:
            return list(pool)
        bins = [
            [x for x in pool if 0.15 <= x["conf"] < 0.25],
            [x for x in pool if 0.25 <= x["conf"] < 0.45],
            [x for x in pool if x["conf"] >= 0.45],
        ]
        for b in bins:
            rng.shuffle(b)
        picked: list[dict] = []
        quotas = [target_n // 3, target_n // 3, target_n - 2 * (target_n // 3)]
        leftovers: list[dict] = []
        for b, q in zip(bins, quotas):
            picked.extend(b[:q])
            leftovers.extend(b[q:])
        if len(picked) < target_n:
            rng.shuffle(leftovers)
            picked.extend(leftovers[: target_n - len(picked)])
        return picked[:target_n]

    selected = stratified_sample(tps, n_tp) + neg_fps + stratified_sample(pos_fps, n_pos_fp)
    for idx, item in enumerate(selected):
        item["id"] = idx
    return selected


def parse_verdict(text: str) -> tuple[str, bool | None]:
    """Extract (label, is_pothole) cleanly even if wrapped in markdown/thinking."""
    cleaned = text.strip()
    m = re.search(r"\{[^{}]*\}", cleaned, flags=re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            lbl = str(obj.get("label", "parse_error")).strip().lower()
            val = obj.get("is_pothole")
            if isinstance(val, bool):
                return lbl, val
            if isinstance(val, str):
                if val.lower() == "true":
                    return lbl, True
                if val.lower() == "false":
                    return lbl, False
            return lbl, (lbl == "pothole")
        except json.JSONDecodeError:
            pass
    low = cleaned.lower()
    if '"is_pothole": true' in low or '"is_pothole":true' in low:
        return "parsed_true", True
    if '"is_pothole": false' in low or '"is_pothole":false' in low:
        return "parsed_false", False
    return "parse_error", None


def query_vlm(
    base_url: str,
    model: str,
    crop_url: str,
    wide_url: str,
    max_tokens: int,
    reasoning: str | None = None,
) -> tuple[str, float, dict]:
    """Send one candidate pair to an OpenAI-compatible chat completions endpoint."""
    body: dict = {
        "model": model,
        "temperature": 0,
        "max_tokens": max_tokens,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": crop_url}},
                {"type": "image_url", "image_url": {"url": wide_url}},
                {"type": "text", "text": PROMPT},
            ],
        }],
    }
    if reasoning is not None:
        body["reasoning_effort"] = reasoning

    t0 = time.perf_counter()
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        out = json.loads(resp.read().decode())
    dt = time.perf_counter() - t0
    msg = out["choices"][0]["message"]
    content = msg.get("content") or ""
    return content, dt, out.get("usage", {})


def summarize(rows: list[dict]) -> dict:
    """Compute keep/reject rates per candidate kind, source, and YOLO confidence cut."""
    summary: dict = {"overall": {}, "by_conf_cut": {}, "by_neg_source": {}, "by_tp_source": {}}
    latencies = [r["latency_s"] for r in rows]
    summary["latency_s"] = {
        "mean": round(float(np.mean(latencies)), 3),
        "median": round(float(np.median(latencies)), 3),
        "p90": round(float(np.percentile(latencies, 90)), 3),
    }

    for kind in ("tp", "neg_fp", "pos_fp"):
        sub = [r for r in rows if r["kind"] == kind]
        if not sub:
            continue
        kept = sum(1 for r in sub if r["pred_is_pothole"] is True)
        errs = sum(1 for r in sub if r["pred_is_pothole"] is None)
        labels = Counter(r["pred_label"] for r in sub)
        summary["overall"][kind] = {
            "total": len(sub),
            "kept_as_pothole": kept,
            "keep_rate": round(kept / len(sub), 4),
            "reject_rate": round(1.0 - kept / len(sub), 4),
            "parse_errors": errs,
            "labels": dict(labels.most_common()),
        }

    for cut in (0.15, 0.25, 0.45):
        cdict = {}
        for kind in ("tp", "neg_fp", "pos_fp"):
            sub = [r for r in rows if r["kind"] == kind and r["conf"] >= cut]
            if sub:
                kept = sum(1 for r in sub if r["pred_is_pothole"] is True)
                cdict[kind] = {"total": len(sub), "kept": kept, "rate": round(kept / len(sub), 4)}
        summary["by_conf_cut"][str(cut)] = cdict

    for kind, dest in (("neg_fp", "by_neg_source"), ("tp", "by_tp_source")):
        groups = defaultdict(list)
        for r in rows:
            if r["kind"] == kind:
                groups[r["source"]].append(r)
        for s, sub in sorted(groups.items()):
            kept = sum(1 for r in sub if r["pred_is_pothole"] is True)
            summary[dest][s] = {"total": len(sub), "kept": kept, "keep_rate": round(kept / len(sub), 4)}

    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-url", default="http://localhost:1235/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--split", default="datasets/clean_split_v3_1280")
    ap.add_argument("--negatives", default="datasets/negatives_v2_1280")
    ap.add_argument("--neg-list", default="datasets/clean_split_v3_1280/stellenbosch_unused_negatives.txt")
    ap.add_argument("--preds", default="runs/eval_false_alarms/preds_clean_v2.json")
    ap.add_argument("--candidates", default="runs/vlm_verifier/candidates_clean_v2.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-tokens", type=int, default=80)
    ap.add_argument("--reasoning", default=None, help="optional: off|low|medium|high")
    ap.add_argument("--limit", type=int, default=0, help="optional cap for quick smoke test")
    args = ap.parse_args()

    cand_path = Path(args.candidates)
    cand_path.parent.mkdir(parents=True, exist_ok=True)
    if cand_path.exists():
        cands = json.loads(cand_path.read_text())
    else:
        cands = build_candidates(
            Path(args.split), Path(args.negatives), Path(args.neg_list), Path(args.preds)
        )
        cand_path.write_text(json.dumps(cands, indent=2) + "\n")
    if args.limit > 0:
        cands = cands[: args.limit]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    t_start = time.perf_counter()
    for i, c in enumerate(cands, 1):
        crop_url, wide_url = encode_candidate(c["image"], c["box"])
        try:
            reply, dt, usage = query_vlm(args.base_url, args.model, crop_url, wide_url, args.max_tokens, args.reasoning)
            lbl, is_ph = parse_verdict(reply)
        except Exception as exc:
            reply, dt, usage = f"ERROR: {exc}", 0.0, {}
            lbl, is_ph = "error", None
        rows.append({
            **c,
            "raw_reply": reply,
            "pred_label": lbl,
            "pred_is_pothole": is_ph,
            "latency_s": round(dt, 3),
            "usage": usage,
        })
        if i % 20 == 0 or i == len(cands):
            elapsed = time.perf_counter() - t_start
            tp_sub = [r for r in rows if r["kind"] == "tp"]
            nf_sub = [r for r in rows if r["kind"] == "neg_fp"]
            pf_sub = [r for r in rows if r["kind"] == "pos_fp"]
            tp_k = sum(1 for r in tp_sub if r["pred_is_pothole"] is True)
            nf_r = sum(1 for r in nf_sub if r["pred_is_pothole"] is False)
            pf_r = sum(1 for r in pf_sub if r["pred_is_pothole"] is False)
            print(
                f"[{i}/{len(cands)} {elapsed:.1f}s] "
                f"TP_keep={tp_k}/{len(tp_sub)} | neg_FP_rej={nf_r}/{len(nf_sub)} | pos_FP_rej={pf_r}/{len(pf_sub)}",
                flush=True,
            )

    summary = summarize(rows)
    out_path.write_text(json.dumps({"model": args.model, "summary": summary, "rows": rows}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
