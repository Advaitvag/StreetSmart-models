#!/usr/bin/env python3
"""Add the Stellenbosch (South Africa) pothole dataset to a leak-free split.

Source: Nienaber, Booysen & Kroon (2015), "Detecting potholes using simple
image processing techniques and real-world footage" -- GoPro photos taken
from behind the windscreen, 3680x2760, released as "Dataset 1 (Simplex)" and
"Dataset 2 (Complex)" (Google Drive zips; Dataset Ninja lists it as CC0 1.0).
Each subset has Train data/{Positive,Negative} data and Test data folders plus
one annotation file per split::

    Train data\\Positive data\\G0010033.bmp 2 1990 1406 66 14 1464 1442 92 16

i.e. ``<path> <n> (<x> <y> <w> <h>)*n`` in full-size pixels, x/y = top-left
corner (checked by drawing). The files are .JPG although the list says .bmp.

``datasets/clean_split_v2*`` already holds 1,119 of these photos (source
``dataset-generic``, GoPro names ``G#######``). v2 grouped them by GoPro frame
number (< 20 apart), which splits one drive into many runs: its val/test
copies come from the same drives as its train copies. The photos' EXIF times
show 65 drives (gap > 2 min, the rule used for BharatPotHole clips). So this
script takes those 1,119 photos out of their v2 splits and re-splits the whole
South Africa set by drive; every other source keeps its v2 split:

1. Materialize: every labelled positive and every negative is read straight
   from the zips, downscaled to ``--max-side`` (JPEG q95, Lanczos) into
   ``--store`` with a YOLO label, fingerprinted (MD5 of the original,
   flip-aware 256-bit dHash) and time-stamped (EXIF DateTime). Cached in
   ``--store/index.json``.
2. Exact copies (the two subsets share photos) are kept once.
3. A v2 ``G#######`` photo that is the same picture as a store photo (dHash
   <= 6 bits, not mirrored) is replaced by it (their boxes agree, F1 0.99);
   the others stay, with their v2 labels, and are re-split with the rest.
4. Groups: same drive (EXIF times <= ``--drive-gap`` s apart), GoPro frames
   <= ``--gap`` numbers apart (same G### prefix), dHash distance <=
   ``--near-dup`` (as ``build_clean_split.py``). A group with a near-duplicate
   in another source takes that image's split (dropped if two splits). The
   other groups are assigned to train/val/test by ``--val-frac`` /
   ``--test-frac`` of the positives.
5. Negatives (pothole-free photos) are capped per split at ``--neg-frac`` of
   that split's images (Ultralytics' guidance is ~0-10% background); the rest
   are listed in ``stellenbosch_unused_negatives.txt`` for measuring false
   alarms.

Output ``--out`` has the layout of the base split (symlinks into the base and
the store), ``sources.csv`` with all South Africa photos as source
``Stellenbosch``, ``data.yaml``, and two subsets for comparing with models
trained on the base split: ``data_test_v2_common.yaml`` (the base test set
without the South Africa photos; no image in it changed split) and the base's
``test_unseen_by_night`` subset, filtered the same way.

Example::

    .venv/bin/python scripts/add_stellenbosch.py \\
        --zips-dir /run/media/ad/smallSSD/pothole_data \\
        --base datasets/clean_split_v2_1280 --out datasets/clean_split_v3_1280
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_clean_split import GOPRO_RE, UnionFind, as_words, fingerprint, near_dup_pairs  # noqa: E402

SUBSETS = {"simplex": "Dataset 1 (Simplex)", "complex": "Dataset 2 (Complex)"}
ANN_RE = re.compile(r"^(.*?)\.bmp\s+(.*)$", re.I)
SOURCE = "Stellenbosch"


# -- step 1: read annotations and zips, materialize ------------------------------

def read_annotations(zips: dict[str, list[Path]]) -> dict[tuple[str, str], list[list[int]]]:
    """(subset, member path without extension) -> [[x, y, w, h], ...] in pixels."""
    ann: dict[tuple[str, str], list[list[int]]] = {}
    for subset, top in SUBSETS.items():
        for z in zips[subset]:
            with zipfile.ZipFile(z) as zf:
                for m in zf.namelist():
                    if not m.lower().endswith(".txt"):
                        continue
                    for line in zf.read(m).decode("utf-8", "replace").splitlines():
                        mm = ANN_RE.match(line.strip())
                        if not mm:
                            continue
                        v = [int(t) for t in mm.group(2).split()]
                        boxes = [v[1 + 4 * i: 5 + 4 * i] for i in range(v[0])]
                        rel = mm.group(1).replace("\\", "/")
                        ann[(subset, f"{top}/{rel}")] = boxes
    return ann


_ZF: dict[str, zipfile.ZipFile] = {}
_MAX = 1280


def init(max_side: int) -> None:
    global _MAX
    _MAX = max_side


def dhash(im: Image.Image) -> tuple[bytes, bytes]:
    """Same 256-bit dHash (and mirror) as build_clean_split.fingerprint."""
    g = np.asarray(im.convert("L").resize((17, 16), Image.BILINEAR), dtype=np.int16)
    d = np.packbits((g[:, 1:] > g[:, :-1]).ravel()).tobytes()
    gf = g[:, ::-1]
    return d, np.packbits((gf[:, 1:] > gf[:, :-1]).ravel()).tobytes()


def materialize(job: dict) -> dict:
    zf = _ZF.get(job["zip"]) or _ZF.setdefault(job["zip"], zipfile.ZipFile(job["zip"]))
    data = zf.read(job["member"])
    t = exif_time(data[:65536])
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        im.draft("L", (128, 128))
        d, df = dhash(im)
    with Image.open(io.BytesIO(data)) as im:
        im.draft("RGB", (_MAX, _MAX))
        im = im.convert("RGB")
        s = min(1.0, _MAX / max(w, h))
        im.resize((round(w * s), round(h * s)), Image.LANCZOS).save(job["img_out"], quality=95)
    lines = []
    for x, y, bw, bh in job["boxes"]:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + bw), min(h, y + bh)
        if x1 - x0 >= 2 and y1 - y0 >= 2:
            lines.append(f"0 {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} "
                         f"{(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}")
    Path(job["lbl_out"]).write_text("\n".join(lines) + ("\n" if lines else ""))
    return {**{k: job[k] for k in ("name", "subset", "member", "kind")},
            "boxes_in": len(job["boxes"]), "boxes_out": len(lines), "w": w, "h": h,
            "md5": hashlib.md5(data).hexdigest(), "dhash": d.hex(), "dhash_flip": df.hex(),
            "time": t}


def build_store(a: argparse.Namespace, zips: dict[str, list[Path]], store: Path) -> list[dict]:
    index_path = store / "index.json"
    if index_path.exists():
        print(f"store: using cached {index_path}")
        return json.loads(index_path.read_text())["items"]
    ann = read_annotations(zips)
    (store / "images").mkdir(parents=True, exist_ok=True)
    (store / "labels").mkdir(parents=True, exist_ok=True)
    jobs, skipped = [], Counter()
    seen_members = set()
    for subset, top in SUBSETS.items():
        for z in zips[subset]:
            with zipfile.ZipFile(z) as zf:
                for m in zf.namelist():
                    if not m.lower().endswith((".jpg", ".jpeg")):
                        continue
                    stem = m.rsplit(".", 1)[0]
                    seen_members.add((subset, stem))
                    if (subset, stem) in ann:
                        kind, boxes = "positive", ann[(subset, stem)]
                    elif "/Negative data/" in m:
                        kind, boxes = "negative", []
                    else:  # a positive/test photo with no annotation line: unknown
                        skipped["unlabelled photo outside Negative data"] += 1
                        continue
                    if kind == "positive" and not boxes:
                        skipped["annotation line with 0 boxes"] += 1
                        continue
                    name = f"sa_{subset}_{Path(m).stem}"
                    if "/Negative data/" in m:
                        name += "_neg"
                    elif "/Test data/" in m:
                        name += "_test"
                    jobs.append({"zip": str(z), "member": m, "subset": subset, "kind": kind,
                                 "boxes": boxes, "name": name,
                                 "img_out": str(store / "images" / f"{name}.jpg"),
                                 "lbl_out": str(store / "labels" / f"{name}.txt")})
    missing = sum(1 for k in ann if k not in seen_members)
    names = Counter(j["name"] for j in jobs)
    assert max(names.values()) == 1, "name collision in store"
    print(f"store: {len(jobs)} photos to materialize "
          f"({Counter(j['kind'] for j in jobs)}); skipped {dict(skipped)}; "
          f"annotation lines without a photo: {missing}", flush=True)
    items = []
    with Pool(a.workers, initializer=init, initargs=(a.max_side,)) as pool:
        for k, it in enumerate(pool.imap_unordered(materialize, jobs, chunksize=8)):
            items.append(it)
            if k % 1000 == 0:
                print(f"  {k}/{len(jobs)}", flush=True)
    items.sort(key=lambda r: r["name"])
    index_path.write_text(json.dumps({
        "built": datetime.now(timezone.utc).isoformat(), "max_side": a.max_side,
        "zips": {s: [str(z) for z in zs] for s, zs in zips.items()},
        "skipped": dict(skipped), "annotation_lines_without_photo": missing,
        "items": items}) + "\n")
    return items


# -- EXIF times ----------------------------------------------------------------------

def exif_time(head: bytes) -> float | None:
    """EXIF DateTime (tag 306) from the first bytes of a JPEG, as a timestamp.
    Parsed from the APP1 block directly: GoPro files carry a large APP segment
    after it, so PIL's Image.open on a truncated head fails."""
    i = head.find(b"Exif\x00\x00")
    if i < 4:
        return None
    n = int.from_bytes(head[i - 4:i - 2], "big")
    ex = Image.Exif()
    try:
        ex.load(head[i:i - 2 + n])
    except Exception:
        return None
    t = (ex.get(306) or "").strip("\x00 ")
    try:
        return datetime.strptime(t, "%Y:%m:%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def ensure_times(items: list[dict], store: Path) -> None:
    """Add EXIF times to a store index built before times were recorded."""
    todo = [it for it in items if "time" not in it]
    if not todo:
        return
    idx = json.loads((store / "index.json").read_text())
    member_zip = {}
    for zs in idx["zips"].values():
        for z in zs:
            for m in zipfile.ZipFile(z).namelist():
                member_zip[m] = z
    zf: dict[str, zipfile.ZipFile] = {}
    for it in todo:
        z = member_zip[it["member"]]
        f = zf.get(z) or zf.setdefault(z, zipfile.ZipFile(z))
        it["time"] = exif_time(f.open(it["member"]).read(65536))
    idx["items"] = items
    (store / "index.json").write_text(json.dumps(idx) + "\n")
    print(f"store: EXIF times added to {len(todo)} photos "
          f"({sum(it['time'] is None for it in todo)} without one)")


# -- grouping helpers ------------------------------------------------------------------

def gopro_key(stem: str) -> tuple[str, int] | None:
    m = GOPRO_RE.match(stem)
    return (m.group(1), int(m.group(2))) if m else None


def box_f1(a: list[list[float]], b: list[list[float]]) -> tuple[int, int]:
    """(matched, unmatched) between two lists of normalized cx,cy,w,h boxes."""
    def xyxy(r):
        return (r[0] - r[2] / 2, r[1] - r[3] / 2, r[0] + r[2] / 2, r[1] + r[3] / 2)
    used, m = set(), 0
    for p in map(xyxy, a):
        best, bj = 0.5, -1
        for j, q in enumerate(map(xyxy, b)):
            if j in used:
                continue
            ix = max(0, min(p[2], q[2]) - max(p[0], q[0]))
            iy = max(0, min(p[3], q[3]) - max(p[1], q[1]))
            i = ix * iy
            u = (p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1]) - i
            if u > 0 and i / u >= best:
                best, bj = i / u, j
        if bj >= 0:
            used.add(bj)
            m += 1
    return m, len(a) + len(b) - 2 * m


def read_boxes(p: Path) -> list[list[float]]:
    out = []
    if p.exists():
        for line in p.read_text().splitlines():
            v = line.split()
            if len(v) >= 5:
                out.append([float(t) for t in v[1:5]])
    return out


def f1_of(m: int, u: int) -> float:
    return round(2 * m / (2 * m + u), 4) if m + u else float("nan")


def main(a: argparse.Namespace) -> int:
    repo = Path(a.repo_root).resolve()
    rel = lambda p: Path(p) if Path(p).is_absolute() else repo / p  # noqa: E731
    base, out, store = rel(a.base), rel(a.out), rel(a.store)
    zdir = Path(a.zips_dir)
    zips = {s: sorted(zdir.glob(f"{top}-*.zip")) for s, top in SUBSETS.items()}
    if not all(zips.values()):
        raise SystemExit(f"zips not found under {zdir}: {zips}")
    if out.exists() and any(out.iterdir()) and not a.force:
        raise SystemExit(f"{out} exists and is not empty (use --force)")

    items = build_store(a, zips, store)
    ensure_times(items, store)
    print(f"store: {len(items)} photos, {dict(Counter(i['kind'] for i in items))}")

    # -- exact copies inside the new set ----------------------------------------------
    by_md5: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        by_md5[it["md5"]].append(it)
    new, conflict, agree = [], 0, [0, 0]
    for copies in by_md5.values():
        if len({c["kind"] for c in copies}) > 1:  # positive in one subset, negative in the other
            conflict += 1
            continue
        pos = [c for c in copies if c["kind"] == "positive"]
        for c in pos[1:]:
            m, u = box_f1(read_boxes(store / "labels" / f"{pos[0]['name']}.txt"),
                          read_boxes(store / "labels" / f"{c['name']}.txt"))
            agree[0] += m
            agree[1] += u
        new.append(max(copies, key=lambda c: (c["boxes_out"], c["subset"] == "complex")))
    new.sort(key=lambda it: it["name"])
    print(f"exact copies: {len(items)} photos -> {len(new)} unique; {conflict} photos labelled "
          f"positive in one subset and negative in the other dropped; box agreement between "
          f"labelled copies F1 {f1_of(*agree)}")

    # -- base split: fixed rows vs. its South Africa (GoPro) rows ----------------------
    rows = list(csv.DictReader(open(base / "sources.csv")))
    is_sa = [r["source"] == "dataset-generic" and gopro_key(Path(r["image"]).stem) is not None
             for r in rows]
    fixed = [r for r, s in zip(rows, is_sa) if not s]
    old_sa = [r for r, s in zip(rows, is_sa) if s]
    with Pool(a.workers) as pool:
        ffp = pool.map(fingerprint, [base / r["split"] / "images" / r["image"] for r in fixed], chunksize=64)
        ofp = pool.map(fingerprint, [base / r["split"] / "images" / r["image"] for r in old_sa], chunksize=64)
    nh = as_words([bytes.fromhex(it["dhash"]) for it in new])
    nhf = as_words([bytes.fromhex(it["dhash_flip"]) for it in new])
    oh, ohf = as_words([f[2] for f in ofp]), as_words([f[3] for f in ofp])
    fh, fhf = as_words([f[2] for f in ffp]), as_words([f[3] for f in ffp])

    # old v2 South Africa rows that are the same picture as a store photo are replaced
    replaced, agree_b, kept_old = 0, [0, 0], []
    for j, r in enumerate(old_sa):
        d = np.bitwise_count(nh ^ oh[j]).sum(1)
        i = int(d.argmin())
        if d[i] <= 6:
            replaced += 1
            if new[i]["kind"] == "positive":
                m, u = box_f1(read_boxes(store / "labels" / f"{new[i]['name']}.txt"),
                              read_boxes(base / r["split"] / "labels" / f"{Path(r['image']).stem}.txt"))
                agree_b[0] += m
                agree_b[1] += u
        else:
            kept_old.append(j)
    print(f"v2 South Africa photos: {len(old_sa)}; {replaced} replaced by the same store photo "
          f"(box agreement F1 {f1_of(*agree_b)}); {len(kept_old)} kept with their v2 labels")
    old_split_count = Counter((r["split"]) for r in old_sa)

    # nodes: [new store photos][kept old v2 photos][fixed base rows]
    n_new, n_old, n_fix = len(new), len(kept_old), len(fixed)
    o0, f0 = n_new, n_new + n_old
    sa_h = np.concatenate([nh, oh[kept_old]]) if kept_old else nh
    sa_hf = np.concatenate([nhf, ohf[kept_old]]) if kept_old else nhf
    uf = UnionFind(n_new + n_old + n_fix)

    # same drive (EXIF time)
    timed = sorted((it["time"], i) for i, it in enumerate(new) if it.get("time") is not None)
    drives = 1 if timed else 0
    for (t0, i0), (t1, i1) in zip(timed, timed[1:]):
        if t1 - t0 <= a.drive_gap:
            uf.union(i0, i1)
        else:
            drives += 1
    # GoPro runs (same G### prefix, numbers <= gap apart)
    runs: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for i, it in enumerate(new):
        if k := gopro_key(Path(it["member"]).stem):
            runs[k[0]].append((k[1], i))
    for jj, j in enumerate(kept_old):
        if k := gopro_key(Path(old_sa[j]["image"]).stem):
            runs[k[0]].append((k[1], o0 + jj))
    for members in runs.values():
        members.sort()
        for (t0, i0), (t1, i1) in zip(members, members[1:]):
            if t1 - t0 <= a.gap:
                uf.union(i0, i1)
    # near-duplicates: South Africa x South Africa, South Africa x other sources
    near_ss = near_dup_pairs(sa_h, sa_h, sa_hf, a.near_dup, same=True)
    near_sf = near_dup_pairs(sa_h, fh, fhf, a.near_dup, same=False)
    for i, j in near_ss:
        uf.union(i, j)
    in_other = set()
    for i, j in near_sf:
        uf.union(i, f0 + j)
        in_other.add(i)
    split_fixed = {f0 + j: r["split"] for j, r in enumerate(fixed)}

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n_new + n_old + n_fix):
        groups[uf.find(i)].append(i)
    sa_groups = {r: m for r, m in groups.items() if any(i < f0 for i in m)}
    split_of: dict[int, str | None] = {}
    dropped_two_splits = 0
    for r, members in sa_groups.items():
        fx = {split_fixed[i] for i in members if i >= f0}
        if len(fx) > 1:
            split_of[r] = "drop"
            dropped_two_splits += sum(1 for i in members if i < f0)
        else:
            split_of[r] = next(iter(fx)) if fx else None

    def positives(i: int) -> int:
        if i < o0:
            return int(new[i]["kind"] == "positive")
        return int(o0 <= i < f0)  # kept v2 photos are all positives

    pos_count: Counter = Counter()
    for r, s in split_of.items():
        if s in ("train", "val", "test"):
            pos_count[s] += sum(positives(i) for i in sa_groups[r] if i not in in_other)
    # Greedy fill (each group to the split furthest below its share) over --tries
    # random orders; keep the order whose positives land closest to the targets.
    # Two drives hold ~1,000 positives each, so one order alone can miss badly.
    free = sorted(r for r, s in split_of.items() if s is None)
    want = {"val": a.val_frac, "test": a.test_frac, "train": 1 - a.val_frac - a.test_frac}
    k_of = {r: sum(positives(i) for i in sa_groups[r]) for r in free}
    best = None
    for t in range(a.tries):
        order = free[:]
        random.Random(a.seed + t).shuffle(order)
        pc, assign = Counter(pos_count), {}
        for r in order:
            total = sum(pc.values()) + k_of[r]
            s = max(want, key=lambda s: want[s] * total - pc[s])
            assign[r] = s
            pc[s] += k_of[r]
        tot = sum(pc.values())
        err = sum((pc[s] - want[s] * tot) ** 2 / max(1.0, want[s] * tot) for s in want)
        if best is None or err < best[0]:
            best = (err, assign, pc, a.seed + t)
    split_of.update(best[1])
    pos_count = best[2]
    print(f"split of South Africa positives (best of {a.tries} orders, seed {best[3]}): "
          f"{dict(pos_count)}")
    sizes = sorted((sum(positives(i) for i in m) for m in sa_groups.values()), reverse=True)
    print(f"South Africa groups: {len(sa_groups)} (drives by EXIF time: {drives}); positives in "
          f"the largest: {sizes[:8]}; linked to another source: {len(in_other)} photos; dropped "
          f"(linked to two splits): {dropped_two_splits}")

    # -- verify: no drive, run or near-duplicate link crosses splits ---------------------
    final = {i: split_of[uf.find(i)] for i in range(f0)}
    final.update(split_fixed)
    links = [(i, j) for i, j in near_ss] + [(i, f0 + j) for i, j in near_sf]
    links += [(i0, i1) for (t0, i0), (t1, i1) in zip(timed, timed[1:]) if t1 - t0 <= a.drive_gap]
    for members in runs.values():
        links += [(i0, i1) for (t0, i0), (t1, i1) in zip(members, members[1:]) if t1 - t0 <= a.gap]
    cross = sum(1 for i, j in links if "drop" not in (final[i], final[j]) and final[i] != final[j])
    if cross:
        raise SystemExit(f"bug: {cross} links cross splits")

    # -- choose what to add ---------------------------------------------------------------
    add = {s: {"positive": [], "negative": [], "v2": []} for s in ("train", "val", "test")}
    for i, it in enumerate(new):
        if i not in in_other and final[i] != "drop":
            add[final[i]][it["kind"]].append(it)
    for jj, j in enumerate(kept_old):
        i = o0 + jj
        if i not in in_other and final[i] != "drop":
            add[final[i]]["v2"].append(old_sa[j])
    base_count = Counter(r["split"] for r in fixed)
    rng = random.Random(a.seed)
    unused_neg = []
    for s in ("train", "val", "test"):
        negs = add[s]["negative"]
        rng.shuffle(negs)
        n_pos = base_count[s] + len(add[s]["positive"]) + len(add[s]["v2"])
        cap = round(a.neg_frac / (1 - a.neg_frac) * n_pos)
        add[s]["negative"], rest = negs[:cap], negs[cap:]
        unused_neg += [(s, it) for it in rest]

    # -- write the split ------------------------------------------------------------------
    for s in ("train", "val", "test"):
        for d in ("images", "labels"):
            (out / s / d).mkdir(parents=True, exist_ok=True)

    def link(dst: Path, src: Path) -> None:
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        dst.symlink_to(os.path.relpath(src, dst.parent))

    out_rows = []
    for r in fixed:
        s, stem = r["split"], Path(r["image"]).stem
        link(out / s / "images" / r["image"], base / s / "images" / r["image"])
        lbl = base / s / "labels" / f"{stem}.txt"
        if lbl.exists() or lbl.is_symlink():
            link(out / s / "labels" / f"{stem}.txt", lbl)
        out_rows.append(r)
    for s in ("train", "val", "test"):
        for kind in ("positive", "negative"):
            for it in add[s][kind]:
                link(out / s / "images" / f"{it['name']}.jpg", store / "images" / f"{it['name']}.jpg")
                link(out / s / "labels" / f"{it['name']}.txt", store / "labels" / f"{it['name']}.txt")
                out_rows.append({"split": s, "image": f"{it['name']}.jpg", "source": SOURCE})
        for r in add[s]["v2"]:
            stem = Path(r["image"]).stem
            link(out / s / "images" / r["image"], base / r["split"] / "images" / r["image"])
            link(out / s / "labels" / f"{stem}.txt", base / r["split"] / "labels" / f"{stem}.txt")
            out_rows.append({"split": s, "image": r["image"], "source": SOURCE})
    with open(out / "sources.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["split", "image", "source"])
        w.writeheader()
        w.writerows(out_rows)
    (out / "stellenbosch_unused_negatives.txt").write_text(
        "".join(f"{s}\t{store / 'images' / (it['name'] + '.jpg')}\n" for s, it in unused_neg))
    head = f"path: {out}\n"
    names = "\nnc: 1\nnames:\n  0: pothole\n"
    (out / "data.yaml").write_text(
        "# Leak-free, Cincinnati-free pothole split + Stellenbosch by drive "
        "(scripts/add_stellenbosch.py)\n" + head
        + "train: train/images\nval: val/images\ntest: test/images\n" + names)
    common = [r["image"] for r in fixed if r["split"] == "test"]
    (out / "test_v2_common.txt").write_text("".join(f"./test/images/{x}\n" for x in common))
    (out / "data_test_v2_common.yaml").write_text(
        f"# {base.name} test set without its South Africa photos: no image here changed split\n"
        + head + "train: test_v2_common.txt\nval: test_v2_common.txt\n" + names)
    if (base / "test_unseen_by_night.txt").exists():
        keep = set(common)
        lines = [ln for ln in (base / "test_unseen_by_night.txt").read_text().splitlines()
                 if Path(ln).name in keep]
        (out / "test_unseen_by_night.txt").write_text("".join(f"{ln}\n" for ln in lines))
        (out / "data_unseen_by_night.yaml").write_text(
            (base / "data_unseen_by_night.yaml").read_text().replace(f"path: {base}", f"path: {out}"))

    added = {s: {k: len(v) for k, v in add[s].items()} for s in ("train", "val", "test")}
    boxes = {s: sum(it["boxes_out"] for it in add[s]["positive"])
             + sum(len(read_boxes(base / r["split"] / "labels" / f"{Path(r['image']).stem}.txt"))
                   for r in add[s]["v2"]) for s in ("train", "val", "test")}
    man = json.loads((base / "split_manifest.json").read_text()) if (base / "split_manifest.json").exists() else {}
    man["materialized_from"] = man.get("materialized_from")
    man["stellenbosch"] = {
        "built": datetime.now(timezone.utc).isoformat(), "base": str(base), "store": str(store),
        "zips": {s: [z.name for z in zs] for s, zs in zips.items()},
        "photos_in_store": len(items), "unique_photos": n_new,
        "positive_negative_conflicts_dropped": conflict,
        "copy_label_agreement_f1": f1_of(*agree),
        "v2_south_africa_photos_removed_from_v2_splits": dict(old_split_count),
        "v2_photos_replaced_by_store_copy": replaced,
        "label_agreement_with_v2_copies_f1": f1_of(*agree_b),
        "v2_photos_kept_and_resplit": n_old,
        "drives_by_exif_time": drives, "groups": len(sa_groups),
        "linked_to_other_sources": len(in_other),
        "dropped_linked_to_two_splits": dropped_two_splits,
        "images_per_split": {s: {"positive": added[s]["positive"] + added[s]["v2"],
                                 "negative": added[s]["negative"]} for s in added},
        "pothole_boxes_per_split": boxes, "unused_negatives": len(unused_neg),
        "drive_gap_s": a.drive_gap, "gap": a.gap, "near_dup": a.near_dup,
        "val_frac": a.val_frac, "test_frac": a.test_frac, "neg_frac": a.neg_frac, "seed": a.seed, "tries": a.tries,
        "test_v2_common_images": len(common)}
    (out / "split_manifest.json").write_text(json.dumps(man, indent=2) + "\n")
    print(json.dumps(man["stellenbosch"], indent=2))
    print("v3 images per split:", dict(Counter(r["split"] for r in out_rows)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=".")
    p.add_argument("--zips-dir", required=True, help="folder with the 'Dataset 1/2 ...-NNN.zip' parts")
    p.add_argument("--base", default="datasets/clean_split_v2_1280")
    p.add_argument("--out", default="datasets/clean_split_v3_1280")
    p.add_argument("--store", default="datasets/stellenbosch_1280")
    p.add_argument("--max-side", type=int, default=1280)
    p.add_argument("--drive-gap", type=float, default=120, help="seconds between photos of one drive")
    p.add_argument("--gap", type=int, default=20, help="GoPro frame-number gap within one run")
    p.add_argument("--near-dup", type=int, default=22, help="dHash bits of 256, as build_clean_split")
    p.add_argument("--val-frac", type=float, default=0.10)
    p.add_argument("--test-frac", type=float, default=0.10)
    p.add_argument("--neg-frac", type=float, default=0.10)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--tries", type=int, default=500, help="random group orders tried for the split")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--force", action="store_true")
    return p


if __name__ == "__main__":
    raise SystemExit(main(build_parser().parse_args()))
