#!/usr/bin/env python3
"""Select and evaluate the models fine-tuned on the team's fp_labeler labels.

Protocol, fixed 2026-12-06 before any of these models had a result:

Models
* Stage 1 ``stage1_ft_fp-yolo26m``: ``stage1_ms_budget-yolo26m`` best.pt fine-tuned
  5 epochs on ``datasets/clean_split_v3fp_1280`` (pothole + crack + road
  degradation as one class: dataset crack/erosion boxes + team boxes).
  Control ``stage1_ft_ctrl-yolo26m``: same recipe on the unchanged v3 train.
* Verifier ``stage2_oof_fp_convnext_s`` (seed 0) and ``..._seed1``: the OOF
  ConvNeXt-S recipe unchanged, on ``runs/stage1_proposals_oof2_fp`` (team labels
  applied: pothole, degraded road, crack 1; every other label 0; unclear/other
  left out; dataset crack/erosion boxes 1), v5_mc cracks/erosion as positives,
  used at its last epoch. Its control is ``stage2_oof_convnext_s`` (old labels).

Metric = the team's R@3:1 (``eval_report_ratio_v2.py``) with damage-free frames
weighted to 75% and 90% of frames; score = mean of the two. Since the user made
pothole + crack + road degradation one reported class (2026-12-06, decided
before any result of these models), three targets (``TARGETS``):
* ``damage`` (primary, used for every selection): true report = a labelled
  pothole, or a crack/erosion box that RDD or CuratedRGB labels
  (``damage_labels.py``); a box hits a label at IoU >= 0.1 or with >= 50% of the
  box inside it. Frames with a crack label are no longer damage-free. The other
  sources label potholes only, so a correct crack report there counts as false.
* ``damage_rddcur``: the same, only on RDD and CuratedRGB frames, where every
  damage class is labelled.
* ``pothole``: the old metric (pothole labels, IoU >= 0.1), for continuity.
Nothing labels degraded road on val/test beyond CuratedRGB erosion.

Selection, val only
* ``select``: each Stage-1 run's epoch (epoch0..4.pt) = highest val ``damage`` score of
  board@640 + fp verifier (seed 0), best alpha x merge per epoch; ties -> earlier.
* ``report``: per target, every system's alpha (verifier fusion s1^a*s2^(1-a),
  ALPHAS) and merge step (MERGES) = highest val score on that target. Test is read once per system at
  that setting; deployment numbers use the val threshold.

Systems (all one 640 pass on the board):
  A  current: ms_budget + old verifier            (= v2 report's board+ver winner)
  B  ms_budget + fp verifier          B1 (seed 1)
  C  ft_fp + fp verifier  <- proposed C1 (seed 1)
  D  ft_ctrl + fp verifier            E  ft_fp + old verifier
  board only (no verifier): ms_budget, ft_fp, ft_ctrl
Paired grouped-bootstrap 95% CIs (2,000 resamples, val and test, 75% and 90%):
  B-A verifier labels; B1-B verifier seed noise; C-B adopt new Stage 1;
  C-D Stage-1 labels vs same extra training; D-B extra training alone;
  C-A new pipeline vs current; C1-B1 Stage-1 change with the seed-1 verifier;
  board ft_fp - board ft_ctrl.
Experiment ``pot`` (``--exp pot``, user 2026-12-07, fixed before any of its
results): the same run, pothole only. Stage 1 ``stage1_ft_pot-yolo26m`` on
``datasets/clean_split_v3fppot_1280`` (team pothole boxes added; cracks and
degraded road stay background); verifier ``stage2_oof_fppot_convnext_s`` (seed 0,
1) on ``runs/stage1_proposals_oof2_fppot`` (pothole 1; crack, degraded road and
every other label 0; v5_mc boxes all negatives), used at best.pt like the
original recipe. Control = the same ``ft_ctrl`` run (its epochs re-scored with
the pot verifier). Primary target ``pothole`` (selection and decisions); results
in ``runs/fppot_finetune``. Sahil's labels (in since 2026-12-06 22:45) are in
``pot`` but not in ``fp``.

A change counts as established only if its val primary-target CI excludes 0 at both shares;
test is reported beside it. Seed noise is measured for the verifier only.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_report_ratio as V1  # noqa: E402
import eval_report_ratio_v2 as V2  # noqa: E402
from damage_labels import DamageLabels  # noqa: E402
from report_metrics import REPORT_IOU, Scored, group_ids, paired_ci  # noqa: E402
from sweep_thresholds import load_test_sets, load_val_sets  # noqa: E402

EXPS = {  # name: results dir, new Stage-1 run, verifier prefix, selected-weights file, primary target
    "fp": ("runs/fp_finetune", "ft_fp", "fp", "selected.pt", "damage"),
    "pot": ("runs/fppot_finetune", "ft_pot", "pot", "selected_pot.pt", "pothole"),
}
FT = Path("runs/fp_finetune")
NEW, VER, SEL, PRIMARY = "ft_fp", "fp", "selected.pt", "damage"
MS = "runs/stage1_ms_budget-yolo26m"
EXTRA = "runs/report_ratio/evalneg_preds"
SHARES = V2.SHARES
NONE = (1.0, None)
TARGETS = ("damage", "damage_rddcur", "pothole")
CONTAIN = {"damage": 0.5, "damage_rddcur": 0.5, "pothole": None}
STATE = {"target": "damage"}


def setup(splits=("val", "test"), target: str = "damage") -> None:
    v3, nd = Path("datasets/clean_split_v3_1280").resolve(), Path("datasets/negatives_v2_1280").resolve()
    xn = Path("datasets/eval_negatives_v3").resolve()
    xrows = list(csv.DictReader(open(xn / "negatives.csv")))
    for sp in splits:
        if sp == "val":
            pos, src, gts, neg = load_val_sets(v3, Path("datasets/clean_split_v2_1280").resolve(), nd)
        else:
            pos, src, gts, neg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
        pos = sorted(p for p in pos if len(gts[p]))
        neg = {p: g for p, g in neg.items() if not g.startswith("BharatPotHole")}
        neg.update({str(xn / sp / "images" / r["image"]): f"RDD {r['kind']} (new)" for r in xrows if r["split"] == sp})
        n_pot = sum(len(gts[p]) for p in pos)
        n_crack = 0
        if target != "pothole":
            dl = DamageLabels()
            frames = {**{p: src[p] for p in pos}, **{p: g.split()[0] for p, g in neg.items()}}
            gts, src = dict(gts), dict(src)
            for p, s in frames.items():
                b = dl.boxes(Path(p).name, s)
                if b:
                    g0 = gts.get(p, np.zeros((0, 4)))
                    gts[p] = np.vstack([g0, np.array([x for _, x in b], float)])
                    src.setdefault(p, s)
                    n_crack += len(b)
            if target == "damage_rddcur":
                frames = {p: s for p, s in frames.items() if s in ("RDD", "CuratedRGB")}
            pos = sorted(p for p in frames if len(gts.get(p, ())))
            neg = {p: g for p, g in neg.items() if p in frames and not len(gts.get(p, ()))}
            n_pot = sum(len(gts[p]) for p in pos)
        negl = sorted(neg)
        V1.SETS[sp] = {"pos": pos, "neg": negl, "gts": gts, "src": src, "neg_group": neg,
                       "groups": group_ids(pos + negl, src, nd, extra_neg_dirs=(xn,))}
        V2.W[sp] = {sh: V2.weights(sp, sh) for sh in SHARES}
        print(f"{sp} [{target}]: {len(pos)} images with labelled damage ({n_pot} boxes, {n_crack} of them dataset "
              f"crack/erosion before the source filter), {len(negl)} damage-free frames", flush=True)
    STATE["target"] = target
    V1.SETS.setdefault("s1", {})
    V1.SETS.setdefault("ver", {})


def scored(split: str, cfg: str, alpha, merge) -> Scored:
    st = V1.SETS[split]
    return Scored(V1.pipeline_preds(split, cfg, alpha, merge), st["pos"], st["gts"], st["neg"], REPORT_IOU, 0.0,
                  CONTAIN[STATE["target"]])


def register(kind: str, name: str, split: str, files: list[str]) -> None:
    d: dict = {}
    for f in files:
        d.update(V1.load(f))
    missing = [p for p in V1.SETS[split]["pos"] + V1.SETS[split]["neg"] if p not in d]
    if kind == "s1" and missing:
        raise SystemExit(f"{name} {split}: {len(missing)} images without predictions, e.g. {missing[0]}")
    V1.SETS[kind].setdefault(name, {})[split] = d


def score(split: str, key) -> dict:
    sc = scored(split, *key)
    r = {f"{sh:g}": sc.at_ratio(3.0, V2.W[split][sh]) for sh in SHARES}
    r["score"] = float(np.mean([r[f"{sh:g}"]["recall"] for sh in SHARES]))
    return r


def best_key(cfg: str, verified: bool) -> tuple[tuple, dict]:
    keys = [(cfg, a, m) for a in V1.ALPHAS for m in V1.MERGES] if verified else [(cfg, None, m) for m in V1.MERGES]
    res = {k: score("val", k) for k in keys}
    k = max(keys, key=lambda k: (res[k]["score"], -keys.index(k)))
    return k, res[k]


# ------------------------------------------------------------------------------- select
def cmd_select(a) -> int:
    setup(("val",), a.target)
    out: dict = json.loads((FT / "selected.json").read_text()) if (FT / "selected.json").exists() else {}
    for run in (a.runs or f"{NEW},ft_ctrl").split(","):
        ed = FT / "epochs" / run
        table = []
        for d in sorted(ed.glob("ep*"), key=lambda p: int(p.name[2:])):
            f = {k: d / f"{k}.json" for k in ("ep_val", "ep_evalneg_val", f"{VER}_s0_val", f"{VER}_s0_evalneg_val")}
            if not all(p.exists() for p in f.values()):
                print(f"{d}: incomplete, skipped", flush=True)
                continue
            s1, ver = f"{run} {d.name}", f"{run} {d.name} + {VER}_s0"
            register("s1", s1, "val", [str(f["ep_val"]), str(f["ep_evalneg_val"])])
            register("ver", ver, "val", [str(f[f"{VER}_s0_val"]), str(f[f"{VER}_s0_evalneg_val"])])
            kv, rv = best_key(ver, True)
            kb, rb = best_key(s1, False)
            table.append({"epoch": int(d.name[2:]), "board+ver": rv["score"], "board+ver key": V1.name(kv),
                          "board": rb["score"], "board key": V1.name(kb)})
            print(f"{run} {d.name}: board+ver val score {rv['score']:.4f} ({V1.name(kv)}) | board {rb['score']:.4f}",
                  flush=True)
        if not table:
            raise SystemExit(f"no complete epochs for {run}")
        best = max(table, key=lambda r: (r["board+ver"], -r["epoch"]))
        w = Path(f"runs/stage1_{run}-yolo26m/weights")
        shutil.copyfile(w / f"epoch{best['epoch']}.pt", w / SEL)
        out[run] = {"epoch": best["epoch"], "weights": str(w / SEL), "val_score": best["board+ver"],
                    "target": a.target, "table": table}
        ep = ed / f"ep{best['epoch']}"
        (FT / "preds").mkdir(parents=True, exist_ok=True)
        (FT / "scored").mkdir(parents=True, exist_ok=True)
        for src, dst in (("ep_val", f"preds/{run}_640_val.json"), ("ep_evalneg_val", f"preds/{run}_640_evalneg_val.json"),
                         (f"{VER}_s0_val", f"scored/{run}_640__{VER}_s0_val.json"),
                         (f"{VER}_s0_evalneg_val", f"scored/{run}_640__{VER}_s0_evalneg_val.json")):
            shutil.copyfile(ep / f"{src}.json", FT / dst)
        print(f"-> {run}: epoch {best['epoch']} (val score {best['board+ver']:.4f})", flush=True)
    (FT / "selected.json").write_text(json.dumps(out, indent=1) + "\n")
    return 0


# ------------------------------------------------------------------------------- report
def configure(exp: str) -> None:
    """Point the module at one experiment (EXPS): results dir, run names, systems."""
    global FT, NEW, VER, SEL, PRIMARY, S1, SYSTEMS, PAIRS
    ft, NEW, VER, SEL, PRIMARY = EXPS[exp]
    FT = Path(ft)
    S1 = {
        "ms_budget": {"val": [f"{MS}/preds_val_640.json", f"{EXTRA}/ms_budget_640_val.json"],
                      "test": [f"{MS}/preds_test_640.json", f"{EXTRA}/ms_budget_640_test.json"]},
        **{r: {sp: [f"{FT}/preds/{r}_640_{sp}.json", f"{FT}/preds/{r}_640_evalneg_{sp}.json"] for sp in ("val", "test")}
           for r in (NEW, "ft_ctrl")},
    }
    SYSTEMS = {  # label: (stage1, verifier or None)
        "A current: ms_budget + old verifier": ("ms_budget", "old"),
        f"B ms_budget + {VER} verifier": ("ms_budget", f"{VER}_s0"),
        f"B1 ms_budget + {VER} verifier seed 1": ("ms_budget", f"{VER}_s1"),
        f"C {NEW} + {VER} verifier (proposed)": (NEW, f"{VER}_s0"),
        f"C1 {NEW} + {VER} verifier seed 1": (NEW, f"{VER}_s1"),
        f"D ft_ctrl + {VER} verifier": ("ft_ctrl", f"{VER}_s0"),
        f"E {NEW} + old verifier": (NEW, "old"),
        "board ms_budget": ("ms_budget", None),
        f"board {NEW}": (NEW, None),
        "board ft_ctrl": ("ft_ctrl", None),
    }
    PAIRS = [("B", "A", "verifier labels"), ("B1", "B", "verifier seed noise"), ("C", "B", "new Stage 1 (adopt?)"),
             ("C", "D", "Stage-1 labels vs same extra training"), ("D", "B", "extra training alone"),
             ("C", "A", "new pipeline vs current"), ("C1", "B1", "new Stage 1 with seed-1 verifier"),
             ("E", "A", "new Stage 1 with the old verifier"),
             (f"board {NEW}", "board ft_ctrl", "board only: Stage-1 labels")]


def ver_files(s1: str, ver: str) -> dict:
    if s1 == "ms_budget" and ver == "old":
        return {"val": ["runs/report_ratio/stage2_val_640.json", f"{EXTRA}/stage2_ms_budget_640_val.json"],
                "test": ["runs/report_ratio/stage2_test_640.json", f"{EXTRA}/stage2_ms_budget_640_test.json"]}
    p = "ms_budget_640" if s1 == "ms_budget" else f"{s1}_640"
    return {sp: [f"{FT}/scored/{p}__{ver}_{sp}.json", f"{FT}/scored/{p}__{ver}_evalneg_{sp}.json"] for sp in ("val", "test")}



def cmd_report(a) -> int:
    t0 = time.time()
    setup(("val", "test"))
    for s1, files in S1.items():
        for sp in ("val", "test"):
            register("s1", s1, sp, files[sp])
    for label, (s1, ver) in SYSTEMS.items():
        if ver:
            for sp, files in ver_files(s1, ver).items():
                register("ver", f"{s1} + {ver}", sp, files)
    report = {"protocol": __doc__, "shares": SHARES, "selected_epochs": json.loads((FT / "selected.json").read_text()),
              "targets": {}}
    for target in a.targets.split(","):
        print(f"\n######## target: {target}", flush=True)
        setup(("val", "test"), target)
        report["targets"][target] = report_target(a.boot)
        (FT / "report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    print(f"-> {FT / 'report.json'} ({time.time() - t0:.0f}s)")
    return 0


def report_target(boot: int) -> dict:
    rows: dict = {}
    for label, (s1, ver) in SYSTEMS.items():
        cfg = f"{s1} + {ver}" if ver else s1
        key, rv = best_key(cfg, ver is not None)
        r = {"key": [key[0], key[1], list(key[2])], "pipeline": V1.name(key), "val_score": rv["score"]}
        st = scored("test", *key)
        for sh in SHARES:
            s = f"{sh:g}"
            r[s] = {"val": rv[s], "test_oracle": st.at_ratio(3.0, V2.W["test"][sh]),
                    "test_at_val_thr": st.at_threshold(rv[s]["thr"], V2.W["test"][sh]) if rv[s]["thr"] is not None else None}
        thr = rv["0.9"]["thr"]
        if thr is not None:
            r["test_recall_by_source_at_val_thr_0.9"] = st.recall_by_group(thr, V1.SETS["test"]["src"])
        # Stage-1 load and ceiling: boxes >= floor per frame, share of potholes with any box >= floor
        for sp in ("val", "test"):
            sc = scored(sp, s1, None, NONE)
            n_img = len(sc.images)
            r[f"{sp}_stage1_boxes_per_frame"] = float((sc.score >= V1.FLOOR).sum() / n_img)
            r[f"{sp}_stage1_maxR"] = sc.at_threshold(V1.FLOOR)["recall"]
        rows[label] = r
        t = r["0.9"]["test_at_val_thr"] or {}
        print(f"{label:38s} val {r['val_score']:.3f} | test R@3:1 75% {r['0.75']['test_oracle']['recall']:.3f} "
              f"90% {r['0.9']['test_oracle']['recall']:.3f} | test@val thr 90%: R {t.get('recall', 0):.3f} "
              f"TP:FP {t.get('ratio', 0):.2f} | s1 boxes/frame {r['test_stage1_boxes_per_frame']:.1f} "
              f"maxR {r['test_stage1_maxR']:.3f}\n    {r['pipeline']}", flush=True)

    short = {lab.split(" ")[0] if not lab.startswith("board") else " ".join(lab.split(" ")[:2]): lab for lab in SYSTEMS}
    cis = {}
    for x, y, what in PAIRS:
        ka, kb = rows[short[x]]["key"], rows[short[y]]["key"]
        ka, kb = (ka[0], ka[1], tuple(ka[2])), (kb[0], kb[1], tuple(kb[2]))
        for sp in ("val", "test"):
            sa, sb = scored(sp, *ka), scored(sp, *kb)
            for sh in SHARES:
                ci = paired_ci(sa, sb, V1.SETS[sp]["groups"], boot, base_w=V2.W[sp][sh])
                cis[f"{x} - {y} ({what}) [{sp}, {sh:.0%}]"] = ci
                print(f"CI {sp:4s} {sh:.0%} {x} - {y} ({what}): {ci['diff'][0]:+.3f}..{ci['diff'][1]:+.3f}", flush=True)

    return {"sets": {sp: {"damage_images": len(V1.SETS[sp]["pos"]), "labelled_boxes": int(sum(len(V1.SETS[sp]["gts"][p]) for p in V1.SETS[sp]["pos"])),
                          "damage_free_frames": len(V1.SETS[sp]["neg"])} for sp in ("val", "test")},
            "rows": rows, "bootstrap_95ci": cis}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exp", default="fp", choices=sorted(EXPS))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--runs", default=None, help="default: the experiment's new run and ft_ctrl")
    s.add_argument("--target", default=None, choices=TARGETS, help="default: the experiment's primary target")
    r = sub.add_parser("report")
    r.add_argument("--boot", type=int, default=2000)
    r.add_argument("--targets", default=None, help="default: primary target first, then the others")
    a = ap.parse_args()
    configure(a.exp)
    if a.cmd == "select":
        a.target = a.target or PRIMARY
        return cmd_select(a)
    a.targets = a.targets or ",".join([PRIMARY] + [t for t in TARGETS if t != PRIMARY])
    return cmd_report(a)


if __name__ == "__main__":
    raise SystemExit(main())
