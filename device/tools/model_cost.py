#!/usr/bin/env python3
"""Parameters and compute per call of the device ONNX models, from real tensor shapes.

ONNX shape inference loses many shapes in these exports, so every intermediate tensor is made a
graph output and the model is run once on zeros with ONNX Runtime; Conv and MatMul/Gemm
multiply-accumulates are then counted from the actual shapes (GFLOPs = 2 x MACs). Weights stored
as Constant nodes (the Paddle-converted PP-LiteSeg) are counted too.

    .venv/bin/python device/tools/model_cost.py runs/device/models/*.onnx
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnx import numpy_helper


def cost(path: Path) -> dict:
    m = onnx.load(str(path))
    weights = {t.name: numpy_helper.to_array(t) for t in m.graph.initializer}
    for n in m.graph.node:
        if n.op_type == "Constant":
            for at in n.attribute:
                if at.name == "value":
                    weights[n.output[0]] = numpy_helper.to_array(at.t)
    params = sum(int(w.size) for w in weights.values() if w.ndim >= 1 and w.size > 1)
    have = {o.name for o in m.graph.output}
    graph_inputs = {x.name for x in m.graph.input}
    for n in m.graph.node:
        if n.op_type not in ("Conv", "MatMul", "Gemm"):
            continue
        # outputs of every counted op, plus activation inputs of MatMul (attention: K comes from them)
        for o in list(n.output) + (list(n.input[:2]) if n.op_type != "Conv" else []):
            if o and o not in have and o not in weights and o not in graph_inputs:
                m.graph.output.append(onnx.helper.make_empty_tensor_value_info(o))
                have.add(o)
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    so.log_severity_level = 3
    s = ort.InferenceSession(m.SerializeToString(), so, providers=["CPUExecutionProvider"])
    i = s.get_inputs()[0]
    outs = s.run(None, {i.name: np.zeros(i.shape, np.float32)})
    shape = {o.name: v.shape for o, v in zip(s.get_outputs(), outs)}
    # inputs that are activations also need shapes: take them from producer outputs
    macs = 0
    for n in m.graph.node:
        if n.op_type == "Conv" and n.output[0] in shape:
            w = weights[n.input[1]]
            macs += int(np.prod(shape[n.output[0]])) * int(np.prod(w.shape[1:]))
        elif n.op_type in ("MatMul", "Gemm") and n.output[0] in shape:
            a = weights.get(n.input[0])
            k = a.shape[-1] if a is not None else None
            if k is None:
                b = weights.get(n.input[1])
                k = b.shape[0] if b is not None and n.op_type == "Gemm" else (b.shape[-2] if b is not None else None)
            if k is None:  # activation x activation (attention): K is the last dim of input 0
                k = shape[n.input[0]][-1] if n.input[0] in shape else None
            if k:
                macs += int(np.prod(shape[n.output[0]])) * int(k)
    return {"input": list(i.shape), "params_M": round(params / 1e6, 2), "gflops": round(2 * macs / 1e9, 1)}


def main() -> int:
    res = {}
    for p in sys.argv[1:]:
        res[Path(p).stem] = c = cost(Path(p))
        print(f"{Path(p).stem:34s} input {c['input'][2]}x{c['input'][3]:<5} params {c['params_M']:6.2f} M  {c['gflops']:7.1f} GFLOPs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
