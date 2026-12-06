"""Post-hoc sensitivity (not part of the fixed protocol): R@3:1 when pothole-free
frames are reweighted to a larger share of all frames, and grouped-bootstrap CIs
of the pothole-free-frame flag rate at each row's val threshold."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import eval_report_ratio as E
from pathlib import Path
from sweep_thresholds import load_test_sets, load_val_sets
from report_metrics import group_ids, bootstrap_weights

v3, nd = Path("datasets/clean_split_v3_1280").resolve(), Path("datasets/negatives_v2_1280").resolve()
vpos, vsrc, vgts, vneg = load_val_sets(v3, Path("datasets/clean_split_v2_1280").resolve(), nd)
tpos, tsrc, tgts, tneg = load_test_sets(v3, nd, v3 / "stellenbosch_unused_negatives.txt")
for nm, pos, src, gts, neg in (("val", vpos, vsrc, vgts, vneg), ("test", tpos, tsrc, tgts, tneg)):
    pos = sorted(p for p in pos if len(gts[p])); neg = sorted(p for p, g in neg.items() if not g.startswith("BharatPotHole"))
    E.SETS[nm] = {"pos": pos, "neg": neg, "gts": gts, "src": src, "groups": group_ids(pos + neg, src, nd)}
E.SETS["s1"] = {k: {"val": E.load(v), "test": E.load(t)} for k, (v, t) in E.STAGE1.items()}
E.SETS["s1"]["union clean_v2 640 + 1280 s"] = {sp: E.union_nms([E.SETS["s1"]["clean_v2 m640"][sp], E.SETS["s1"]["clean_v2_1280 s@1280"][sp]]) for sp in ("val", "test")}
E.SETS["ver"] = {k: {"val": E.load(v), "test": E.load(t)} for k, (v, t) in E.VERIFIED.items()}
rep = json.loads(Path("runs/report_ratio/report.json").read_text())
names = ["WINNER board", "WINNER board+ver", "WINNER overall", "current pipeline (TTA + verifier a=0.65)", "TTA stage 1 only"]
keys = {n: (rep["rows"][n]["key"][0], rep["rows"][n]["key"][1], tuple(rep["rows"][n]["key"][2])) for n in names}
out = {}
for sp in ("val", "test"):
    S = {n: E.scored(sp, *k) for n, k in keys.items()}
    npos_imgs, nneg = len(E.SETS[sp]["pos"]), len(E.SETS[sp]["neg"])
    print(f"--- {sp}: R@3:1 by share of pothole-free frames (as-is {nneg/(npos_imgs+nneg):.0%})")
    for share in (None, 0.5, 0.75, 0.9):
        row = []
        for n, s in S.items():
            w = np.ones(len(s.images))
            if share:
                w[s.neg_idx] = share / (1 - share) * npos_imgs / nneg
            row.append(f"{s.at_ratio(3.0, w)['recall']:.3f}")
        print(f"  free share {'as-is' if share is None else f'{share:.0%}':6s}", " | ".join(f"{n[:22]} {r}" for n, r in zip(S, row)))
    # flag rate on free frames at each row's VAL threshold, with grouped bootstrap CI of differences
    thr = {n: rep["rows"][n]["val"]["thr"] for n in names}
    flag = {}
    for n, s in S.items():
        sel = s.score >= thr[n]
        fl = np.zeros(len(s.images)); fl[np.unique(s.img[sel])] = 1
        fpb = np.bincount(s.img[sel][s.label[sel] == 0], minlength=len(s.images))
        flag[n] = (fl, fpb)
        print(f"  {n[:40]:40s} free frames flagged {fl[s.neg_idx].mean():.3f}  FP boxes/free frame {fpb[s.neg_idx].mean():.3f}  FP boxes/pothole img {fpb[:npos_imgs].mean():.3f}")
    g = E.SETS[sp]["groups"]; negi = S[names[0]].neg_idx
    for a, b in (("WINNER board+ver", "WINNER board"), ("current pipeline (TTA + verifier a=0.65)", "TTA stage 1 only"),
                 ("current pipeline (TTA + verifier a=0.65)", "WINNER overall")):
        d = []
        for w in bootstrap_weights(g, 2000):
            wn = w[negi]
            if wn.sum() == 0: continue
            d.append((flag[a][0][negi] * wn).sum() / wn.sum() - (flag[b][0][negi] * wn).sum() / wn.sum())
        print(f"  CI flag-rate diff {a[:30]} - {b[:30]}: {np.percentile(d, 2.5):+.3f}..{np.percentile(d, 97.5):+.3f}")

print("\n=== paired grouped-bootstrap 95% CI of R@3:1 difference at reweighted free share")
pairs = [("WINNER board+ver", "WINNER board"), ("current pipeline (TTA + verifier a=0.65)", "TTA stage 1 only"),
         ("current pipeline (TTA + verifier a=0.65)", "WINNER board+ver"), ("WINNER overall", "WINNER board")]
for sp in ("val", "test"):
    S = {n: E.scored(sp, *k) for n, k in keys.items()}
    npos_imgs, nneg = len(E.SETS[sp]["pos"]), len(E.SETS[sp]["neg"])
    negi = S[names[0]].neg_idx
    for share in (0.75, 0.9):
        base = np.ones(npos_imgs + nneg); base[negi] = share / (1 - share) * npos_imgs / nneg
        for a, b in pairs:
            d = [S[a].at_ratio(3.0, w * base)["recall"] - S[b].at_ratio(3.0, w * base)["recall"]
                 for w in bootstrap_weights(E.SETS[sp]["groups"], 1000)]
            print(f"  {sp:4s} share {share:.0%}  {a[:32]:32s} - {b[:24]:24s}: {np.percentile(d, 2.5):+.3f}..{np.percentile(d, 97.5):+.3f}")
