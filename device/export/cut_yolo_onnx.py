#!/usr/bin/env python3
"""Cut an Ultralytics-exported YOLO ONNX (v8/11/26, detect) at its raw head convolutions,
fix the input size, and write the device .json meta. Used for third-party models that come
only as ONNX (no pickle loading needed), e.g. the license-plate detectors.

    .venv/bin/python device/export/cut_yolo_onnx.py \
        --onnx runs/device/third_party/morsetechlab_plate/license-plate-finetune-v1n.onnx \
        --size 1088 1920 --name plate_yolo11n_1088x1920 --floor 0.2

The outputs become box_s8, score_s8, box_s16, ... (the layout ``pipeline.detector`` decodes,
with each tensor quantized on its own scale). Head convs are found by Ultralytics' layer
names: ``/model.N/cv2.L/cv2.L.2/Conv`` (box) and ``/model.N/cv3.L/cv3.L.2/Conv`` (class logits); the
one-to-many head is used, so ``postprocess`` is NMS.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--size", type=int, nargs=2, required=True, metavar=("H", "W"))
    ap.add_argument("--name", required=True)
    ap.add_argument("--floor", type=float, default=0.25)
    ap.add_argument("--nms-iou", type=float, default=0.5)
    ap.add_argument("--kind", default="plate_detector")
    a = ap.parse_args()

    import onnx
    from onnx import utils

    src = (ROOT / a.onnx) if not Path(a.onnx).is_absolute() else Path(a.onnx)
    m = onnx.load(str(src))
    h, w = a.size
    for d, v in zip(m.graph.input[0].type.tensor_type.shape.dim, [1, 3, h, w]):
        d.ClearField("dim_param")
        d.dim_value = v
    pat = re.compile(r"^/model\.\d+/cv([23])\.(\d)/cv[23]\.\d\.2/Conv$")
    found = {}
    for n in m.graph.node:
        mt = pat.match(n.name)
        if n.op_type == "Conv" and mt:
            found[(int(mt.group(2)), "box" if mt.group(1) == "2" else "score")] = n.output[0]
    levels = sorted({k[0] for k in found})
    if not levels or any((lv, t) not in found for lv in levels for t in ("box", "score")):
        raise SystemExit(f"head convs not found: {sorted(found)}")
    outs, names = [], []
    for lv in levels:
        s = 8 * 2 ** lv
        for t in ("box", "score"):
            outs.append(found[(lv, t)])
            names.append(f"{t}_s{s}")
    out = ROOT / "runs/device/models" / f"{a.name}.onnx"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.onnx")
    onnx.save(m, str(tmp))
    utils.extract_model(str(tmp), str(out), [m.graph.input[0].name], outs)
    tmp.unlink()
    cut = onnx.load(str(out))  # rename outputs to the device names
    ren = dict(zip(outs, names))
    for n in cut.graph.node:
        n.output[:] = [ren.get(o, o) for o in n.output]
        n.input[:] = [ren.get(i, i) for i in n.input]
    for o in cut.graph.output:
        o.name = ren.get(o.name, o.name)
    onnx.save(cut, str(out))
    md = {p.key: p.value for p in onnx.load(str(src), load_external_data=False).metadata_props}
    meta = {"kind": a.kind, "source": str(src.relative_to(ROOT)) if src.is_relative_to(ROOT) else str(src),
            "source_meta": {k: md[k] for k in ("description", "version", "license") if k in md},
            "input": {"name": cut.graph.input[0].name, "shape": [1, 3, h, w], "color": "RGB",
                      "mean": [0, 0, 0], "std": [255, 255, 255], "letterbox_pad": 114},
            "decode_layout": "split", "postprocess": "nms", "nms_iou": a.nms_iou, "floor": a.floor,
            "max_det": 100, "strides": [8 * 2 ** lv for lv in levels]}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out}: {names}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
