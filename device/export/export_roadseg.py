#!/usr/bin/env python3
"""Export road-segmentation candidates to device ONNX files (+ .json meta). Run with ``.venv``.

    .venv/bin/python device/export/export_roadseg.py --model ppliteseg --size 512 512
    .venv/bin/python device/export/export_roadseg.py --model ppliteseg --size 288 512
    .venv/bin/python device/export/export_roadseg.py --model segformer_b0 --size 512 512

ppliteseg    PP-LiteSeg (Cityscapes) as shipped in Rockchip's rknn_model_zoo
             (runs/device/third_party/rockchip_ppseg). The graph is cut before its final
             bilinear upsample, so it returns 19-class logits at 1/8 of the input
             (64x64 for 512x512) instead of a 19x512x512 float map.
segformer_b0 nvidia/segformer-b0-finetuned-cityscapes-1024-1024 (Hugging Face cache, used
             before in scripts/eval_road_seg.py); logits at 1/4 of the input.

Cityscapes class 0 = road (lane paint included). Both weights carry Cityscapes'
non-commercial terms (and SegFormer the NVIDIA source code licence).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CITYSCAPES = ["road", "sidewalk", "building", "wall", "fence", "pole", "traffic light", "traffic sign",
              "vegetation", "terrain", "sky", "person", "rider", "car", "truck", "bus", "train",
              "motorcycle", "bicycle"]
IMAGENET = {"mean": [123.675, 116.28, 103.53], "std": [58.395, 57.12, 57.375]}


def export_ppliteseg(h: int, w: int, out: Path) -> dict:
    import onnx
    from onnx import utils

    src = ROOT / "runs/device/third_party/rockchip_ppseg/pp_liteseg_cityscapes.onnx"
    m = onnx.load(str(src))
    for d, v in zip(m.graph.input[0].type.tensor_type.shape.dim, [1, 3, h, w]):
        d.ClearField("dim_param")
        d.dim_value = v
    tmp = out.with_suffix(".full.onnx")
    onnx.save(m, str(tmp))
    utils.extract_model(str(tmp), str(out), ["x"], ["conv2d_94.tmp_0"])
    tmp.unlink()
    return {"source": str(src.relative_to(ROOT)), "output_stride": 8,
            "licence": "Cityscapes-trained weights (Cityscapes terms: non-commercial); PaddleSeg code Apache-2.0"}


def export_segformer(h: int, w: int, out: Path) -> dict:
    import torch
    from transformers import SegformerForSemanticSegmentation

    mid = "nvidia/segformer-b0-finetuned-cityscapes-1024-1024"
    net = SegformerForSemanticSegmentation.from_pretrained(mid).eval()

    class Wrap(torch.nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, x):
            return self.m(pixel_values=x).logits

    torch.onnx.export(Wrap(net), torch.zeros(1, 3, h, w), str(out), input_names=["x"], output_names=["logits"],
                      opset_version=17, dynamo=False, do_constant_folding=True)
    return {"source": mid, "output_stride": 4,
            "licence": "NVIDIA Source Code License for SegFormer (non-commercial) + Cityscapes terms"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=["ppliteseg", "segformer_b0"], required=True)
    ap.add_argument("--size", type=int, nargs=2, default=[512, 512], metavar=("H", "W"))
    a = ap.parse_args()
    h, w = a.size
    out = ROOT / f"runs/device/models/roadseg_{a.model}_{h}x{w}.onnx"
    out.parent.mkdir(parents=True, exist_ok=True)
    info = export_ppliteseg(h, w, out) if a.model == "ppliteseg" else export_segformer(h, w, out)
    meta = {"kind": "road_seg", "model": a.model,
            "input": {"name": "x", "shape": [1, 3, h, w], "color": "RGB", **IMAGENET},
            "resize": "stretch whole frame to the input size", "road_classes": [0], "classes": CITYSCAPES, **info}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
