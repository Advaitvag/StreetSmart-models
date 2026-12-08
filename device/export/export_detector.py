#!/usr/bin/env python3
"""Export a YOLO26 pothole detector to an ONNX file the board can quantize well.

Run with the project ``.venv`` (Ultralytics). The ONNX graph stops at the raw
head convolutions and returns one box tensor and one score tensor per stride:

    box_s8  [1, 4, 80, 80]   score_s8  [1, nc, 80, 80]
    box_s16 [1, 4, 40, 40]   score_s16 [1, nc, 40, 40]
    box_s32 [1, 4, 20, 20]   score_s32 [1, nc, 20, 20]

(for 640 px). ``device/pipeline/detector.py`` decodes them on the CPU.

``--classes``: keep only these classes of a multi-class model. The last 1x1 convolution of each
class branch is rebuilt with just their output channels, so the graph stays plain convolutions
(no Gather for the NPU) and each score tensor carries only the classes the pipeline uses. Used
for the vehicle blur model (COCO car 2, motorcycle 3, bus 5, truck 7).

Why not ``model.export(format="rknn")``:
  * Ultralytics' RKNN export concatenates boxes (0..640 px) and scores (0..1)
    into one [1, 5, 8400] tensor. INT8 gives each tensor one scale, so the
    scores would share a scale with pixel coordinates.
  * It also switches off YOLO26's NMS-free (one-to-one) head and uses the
    one-to-many head + NMS. Every pipeline number in runs/report_ratio was
    measured with the one-to-one head, so ``--head o2o`` (default) keeps the
    board on the head the team evaluated. Decoding is the same for both heads.

Example:
    .venv/bin/python device/export/export_detector.py \
        --weights runs/stage1_ms_budget-yolo26m/weights/best.pt \
        --imgsz 640 --out runs/device/models/detector_ms_budget_640.onnx
    .venv/bin/python device/export/export_detector.py --weights yolo26s.pt --imgsz 384 640 \
        --classes 2 3 5 7 --kind vehicle_detector --floor 0.1 \
        --out runs/device/models/vehicle_yolo26s_coco_384x640.onnx
"""

from __future__ import annotations

import argparse
import json
import types
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[2]


def raw_head_forward(self, x):  # replaces Detect.forward on the loaded model only
    box_head, cls_head = (self.one2one_cv2, self.one2one_cv3) if self._export_head == "o2o" else (self.cv2, self.cv3)
    outs = []
    for i in range(self.nl):
        outs.append(box_head[i](x[i]))
        outs.append(cls_head[i](x[i]))
    return outs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", default="runs/stage1_ms_budget-yolo26m/weights/best.pt")
    ap.add_argument("--imgsz", type=int, nargs="+", default=[640], help="H W (or one value for square)")
    ap.add_argument("--head", choices=["o2o", "o2m"], default="o2o",
                    help="o2o = NMS-free head (what the team evaluated); o2m = one-to-many head (needs NMS)")
    ap.add_argument("--opset", type=int, default=19)
    ap.add_argument("--classes", type=int, nargs="+", default=None, help="keep only these class ids")
    ap.add_argument("--kind", default="pothole_detector", help="written to the .json")
    ap.add_argument("--floor", type=float, default=0.005, help="default lowest score kept, written to the .json")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    from ultralytics import YOLO

    h, w = (a.imgsz * 2)[:2]
    weights = (ROOT / a.weights).resolve() if not Path(a.weights).is_absolute() else Path(a.weights)
    yolo = YOLO(str(weights))
    model = yolo.model.float().eval()
    model.fuse()  # Conv+BN fusion, as Ultralytics does before export
    head = model.model[-1]
    if head.reg_max != 1:
        raise SystemExit(f"reg_max={head.reg_max}: this export assumes YOLO26's DFL-free box head (reg_max 1)")
    if a.head == "o2o" and not hasattr(head, "one2one_cv2"):
        raise SystemExit("model has no one-to-one head; use --head o2m")
    head._export_head = a.head
    head.forward = types.MethodType(raw_head_forward, head)
    names_all = {int(k): v for k, v in yolo.names.items()}
    names_out = names_all
    if a.classes:
        idx = torch.tensor(a.classes)
        for branch in (head.one2one_cv3 if a.head == "o2o" else head.cv3):
            old = branch[-1]
            if not isinstance(old, torch.nn.Conv2d) or old.out_channels != len(names_all):
                raise SystemExit(f"unexpected last layer of the class branch: {old}")
            new = torch.nn.Conv2d(old.in_channels, len(a.classes), old.kernel_size, old.stride, old.padding,
                                  bias=old.bias is not None)
            with torch.no_grad():
                new.weight.copy_(old.weight[idx])
                if old.bias is not None:
                    new.bias.copy_(old.bias[idx])
            branch[-1] = new
        names_out = {i: names_all[c] for i, c in enumerate(a.classes)}

    names = []
    for s in head.stride.tolist():
        names += [f"box_s{int(s)}", f"score_s{int(s)}"]
    out = (ROOT / a.out) if not Path(a.out).is_absolute() else Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.zeros(1, 3, h, w)
    with torch.no_grad():
        ys = model(dummy)
    torch.onnx.export(model, dummy, str(out), input_names=["images"], output_names=names,
                      opset_version=a.opset, dynamo=False, do_constant_folding=True)
    meta = {
        "kind": a.kind,
        "weights": str(weights.relative_to(ROOT)) if weights.is_relative_to(ROOT) else str(weights),
        "head": a.head,
        "input": {"name": "images", "shape": [1, 3, h, w], "layout": "NCHW", "color": "RGB",
                  "mean": [0, 0, 0], "std": [255, 255, 255], "letterbox_pad": 114},
        "decode_layout": "split",
        "postprocess": "o2o" if a.head == "o2o" else "nms",
        "nms_iou": 0.7,
        "floor": a.floor,
        "max_det": 300,
        "strides": [int(s) for s in head.stride.tolist()],
        "outputs": {n: list(y.shape) for n, y in zip(names, ys)},
        "names": names_out,
        "source_class_ids": a.classes,
        "decode": "box = ltrb distances in grid cells from cell centre (+0.5); xyxy = (centre -/+ ltrb) * stride; "
                  "score = sigmoid(logit)",
    }
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {out} and {out.with_suffix('.json')}")
    for n, y in zip(names, ys):
        print(f"  {n}: {list(y.shape)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
