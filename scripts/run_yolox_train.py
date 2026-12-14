#!/usr/bin/env python3
"""PyTorch 2.6+ / NumPy 2.x compatible launcher for YOLOX training and ONNX export."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import torch

# Compatibility shims for upstream YOLOX on NumPy 2.x & PyTorch 2.6+
if not hasattr(np, "float"):
    np.float = float  # type: ignore[attr-defined]
if not hasattr(np, "int"):
    np.int = int  # type: ignore[attr-defined]
if not hasattr(np, "bool"):
    np.bool = bool  # type: ignore[attr-defined]

_orig_torch_load = torch.load


def _compat_torch_load(*args, **kwargs):
    kwargs.setdefault("weights_only", False)
    return _orig_torch_load(*args, **kwargs)


torch.load = _compat_torch_load  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[1]
YOLOX_DIR = ROOT / "third_party" / "YOLOX"
sys.path.insert(0, str(YOLOX_DIR))


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("train", "export_onnx"):
        print("Usage: run_yolox_train.py <train|export_onnx> [yolox args...]")
        raise SystemExit(2)

    mode = sys.argv.pop(1)
    if mode == "train":
        # Avoid C++ Ninja JIT requirement in FastCOCOEvalOp; standard pycocotools is instant for <1k val images
        from pycocotools.cocoeval import COCOeval as StdCOCOeval
        import yolox.layers as _ylayers
        import yolox.layers.fast_coco_eval_api as _fcea
        import yolox.evaluators.coco_evaluator as _ce
        _ylayers.COCOeval_opt = StdCOCOeval
        _fcea.COCOeval_opt = StdCOCOeval
        _ce.COCOeval_opt = StdCOCOeval

        from tools.train import make_parser, main as yolox_train_main
        from yolox.core import launch
        from yolox.exp import check_exp_value, get_exp

        args = make_parser().parse_args()
        exp = get_exp(args.exp_file, args.name)
        exp.merge(args.opts)
        check_exp_value(exp)
        if not args.experiment_name:
            args.experiment_name = exp.exp_name
        num_gpu = torch.cuda.device_count() if args.devices is None else args.devices
        launch(
            yolox_train_main,
            num_gpu,
            args.num_machines,
            args.machine_rank,
            backend=args.dist_backend,
            dist_url=args.dist_url,
            args=(exp, args),
        )
    else:
        import onnx
        from loguru import logger
        from torch import nn
        from yolox.exp import get_exp
        from yolox.models.network_blocks import SiLU
        from yolox.utils import replace_module
        import argparse

        ap = argparse.ArgumentParser()
        ap.add_argument("-f", "--exp_file", required=True)
        ap.add_argument("-c", "--ckpt", required=True)
        ap.add_argument("--output-name", required=True)
        ap.add_argument("--opset", type=int, default=17)
        ap.add_argument("--decode-in-inference", action="store_true")
        args = ap.parse_args()

        exp = get_exp(args.exp_file, None)
        model = exp.get_model()
        model = replace_module(model, nn.SiLU, SiLU)
        ckpt = torch.load(args.ckpt, map_location="cpu")
        state = ckpt["model"] if "model" in ckpt else ckpt
        model.load_state_dict(state)
        model.eval()
        model.head.decode_in_inference = args.decode_in_inference

        dummy = torch.randn(1, 3, exp.test_size[0], exp.test_size[1])
        # Use legacy TorchScript ONNX exporter for clean static graph compatible with ORT/NCNN/MNN
        export_kwargs = dict(
            input_names=["images"],
            output_names=["output"],
            opset_version=args.opset,
            do_constant_folding=True,
        )
        try:
            torch.onnx.export(model, dummy, args.output_name, dynamo=False, **export_kwargs)
        except TypeError:
            torch.onnx.export(model, dummy, args.output_name, **export_kwargs)

        onnx_model = onnx.load(args.output_name)
        onnx.checker.check_model(onnx_model)
        logger.info(f"Exported & verified ONNX model -> {args.output_name}")


if __name__ == "__main__":
    main()
