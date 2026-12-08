#!/usr/bin/env python3
"""Where does INT8 hurt the detector, and does keeping only that part in FP16 fix it? (.venv-rknn)

FP16 RKNN matches FP32 ONNX (score change +-0.001 on 100 val images), while INT8 lowers almost
every box score by ~0.25-0.29: the loss is quantization, not the export.

  --analyze N   build INT8 and run rknn accuracy_analysis on the first N eval images: per-layer
                cosine of the quantized model vs float (``error_analysis.txt`` in --work).
  --hybrid      build INT8 with chosen subgraphs kept in FP16 (rknn hybrid quantization,
                ``custom_hybrid``) and run the simulator on --sim, like to_rknn.py --sim.
                --keep score: the three score branches (one2one_cv3.*, where accuracy_analysis
                finds the worst single-layer error); --keep head: score and box branches.

    .venv-rknn/bin/python device/export/analyze_int8.py --onnx runs/device/models/detector_ms_budget_640x640.onnx \
        --calib runs/device/calib/calib_640x640.txt --sim runs/device/calib/eval_640x640_100.txt --hybrid --keep score
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

import cv2
import numpy as np
import onnx
from rknn.api import RKNN

ROOT = Path(__file__).resolve().parents[2]


def branch_ranges(onnx_path: Path, keep: str) -> list[list[str]]:
    """[[input tensor, output tensor], ...] for each head branch to keep in FP16."""
    m = onnx.load(str(onnx_path), load_external_data=False)
    outs = [o.name for o in m.graph.output]
    want = [o for o in outs if o.startswith("score_")] if keep == "score" else outs
    by_out = {o: n for n in m.graph.node for o in n.output}
    ranges = []
    for o in want:
        # ONNX nodes are topologically sorted: the branch's first conv is its lowest-index Conv
        branch = by_out[o].name.rsplit("/", 2)[0]  # e.g. /model.23/one2one_cv3.0
        first = next(n for n in m.graph.node if n.op_type == "Conv" and n.name.startswith(branch + "/"))
        ranges.append([first.input[0], o])
    return ranges


def make_rknn(meta: dict, target: str) -> RKNN:
    inp = meta["input"]
    r = RKNN(verbose=False)
    r.config(mean_values=[list(map(float, inp.get("mean", [0, 0, 0])))],
             std_values=[list(map(float, inp.get("std", [255, 255, 255])))],
             quant_img_RGB2BGR=inp.get("color", "RGB") == "BGR", target_platform=target,
             quantized_dtype="w8a8", quantized_algorithm="normal", quantized_method="channel", optimization_level=3)
    return r


def simulate(r: RKNN, meta: dict, sim_list: Path, out_npz: Path) -> None:
    if r.init_runtime() != 0:
        raise SystemExit("simulator init failed")
    paths = [l.strip() for l in sim_list.read_text().splitlines() if l.strip()]
    res = {}
    for i, p in enumerate(paths):
        img = cv2.imread(p, cv2.IMREAD_COLOR)
        if meta["input"].get("color", "RGB") == "RGB":
            img = img[:, :, ::-1]
        outs = r.inference(inputs=[np.ascontiguousarray(img[None])], data_format=["nhwc"])
        for k, o in enumerate(outs):
            res[f"{i}_{k}"] = o
        if i % 25 == 0:
            print(f"  sim {i + 1}/{len(paths)}", flush=True)
    np.savez_compressed(out_npz, paths=np.array(paths), **res)
    print(f"wrote {out_npz}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--calib", required=True)
    ap.add_argument("--target", default="rk3588")
    ap.add_argument("--analyze", type=int, default=0, metavar="N")
    ap.add_argument("--eval-list", default="runs/device/calib/eval_640x640_100.txt")
    ap.add_argument("--hybrid", action="store_true")
    ap.add_argument("--keep", choices=["score", "head"], default="score")
    ap.add_argument("--sim", default=None)
    ap.add_argument("--work", default="runs/device/int8/analysis")
    a = ap.parse_args()

    onnx_path = (ROOT / a.onnx).resolve()
    meta = json.loads(onnx_path.with_suffix(".json").read_text())
    calib = str((ROOT / a.calib).resolve())
    work = (ROOT / a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)

    if a.analyze:
        r = make_rknn(meta, a.target)
        if r.load_onnx(model=str(onnx_path)) != 0 or r.build(do_quantization=True, dataset=calib) != 0:
            raise SystemExit("build failed")
        imgs = [l.strip() for l in (ROOT / a.eval_list).read_text().splitlines() if l.strip()][: a.analyze]
        snap = work / "snapshot"
        if r.accuracy_analysis(inputs=imgs[:1], output_dir=str(snap)) != 0:
            raise SystemExit("accuracy_analysis failed")
        # snapshot tensors are large and only error_analysis.txt is needed
        keep = snap / "error_analysis.txt"
        if keep.exists():
            shutil.copy(keep, work / "error_analysis.txt")
        for sub in snap.iterdir():
            if sub.is_dir():
                shutil.rmtree(sub)
        print(f"wrote {work / 'error_analysis.txt'}")
        r.release()

    if a.hybrid:
        ranges = branch_ranges(onnx_path, a.keep)
        print("FP16 ranges:", json.dumps(ranges, indent=1))
        cwd = os.getcwd()
        hyb = work / f"hybrid_{a.keep}"
        hyb.mkdir(parents=True, exist_ok=True)
        os.chdir(hyb)  # step 1 writes <model>.model/.data/.quantization.cfg into the cwd
        r = make_rknn(meta, a.target)
        if r.load_onnx(model=str(onnx_path)) != 0:
            raise SystemExit("load_onnx failed")
        # custom_hybrid ranges are rejected here ("cannot find the quantization layer": the neck
        # outputs feed several branches), so step 1 runs plain and the cfg is edited by name below
        if r.hybrid_quantization_step1(dataset=calib) != 0:
            raise SystemExit("hybrid step 1 failed")
        r.release()
        stem = onnx_path.stem
        cfg_path = hyb / f"{stem}.quantization.cfg"
        cfg = cfg_path.read_text()
        branches = ("/model.23/one2one_cv3.",) if a.keep == "score" else ("/model.23/one2one_cv3.", "/model.23/one2one_cv2.")
        outs = [o for _, o in ranges]
        names = [l.strip()[:-1] for l in cfg.splitlines()
                 if l.startswith("    ") and not l.startswith("     ") and l.rstrip().endswith(":")
                 and (l.strip()[:-1].startswith(branches) or l.strip()[:-1] in outs)]
        if not names or "custom_quantize_layers: {}" not in cfg:
            raise SystemExit("no branch tensors found in the quantization cfg")
        block = "custom_quantize_layers:\n" + "".join(f"    {t}: float16\n" for t in names)
        cfg_path.write_text(cfg.replace("custom_quantize_layers: {}\n", block, 1))
        print(f"{len(names)} tensors set to float16 in {cfg_path.name}")
        r = make_rknn(meta, a.target)
        if r.hybrid_quantization_step2(model_input=f"{stem}.model", data_input=f"{stem}.data",
                                       model_quantization_cfg=f"{stem}.quantization.cfg") != 0:
            raise SystemExit("hybrid step 2 failed")
        os.chdir(cwd)
        out = ROOT / "runs/device/int8" / f"{stem}_i8_hybrid_{a.keep}.rknn"
        if r.export_rknn(str(out)) != 0:
            raise SystemExit("export failed")
        meta_out = dict(meta, rknn={"source_onnx": onnx_path.name, "target": a.target, "quant": "i8",
                                    "hybrid_fp16": f"{a.keep} branches ({len(names)} tensors)",
                                    "calib_list": a.calib, "toolkit": "rknn-toolkit2 2.5.0",
                                    "runtime_note": "board needs rknn-toolkit-lite2 + librknnrt 2.5.0"})
        out.with_suffix(".json").write_text(json.dumps(meta_out, indent=2))
        print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")
        for f in (hyb / f"{stem}.model", hyb / f"{stem}.data"):  # large intermediates
            f.unlink(missing_ok=True)
        if a.sim:
            simulate(r, meta, (ROOT / a.sim).resolve(), out.with_suffix(".sim.npz"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
