#!/usr/bin/env python3
"""Cross-platform CPU ONNX inference & privacy masking for YOLOX-Tiny @ 640x640.

Supports:
- Standard screenshots AND tall vertical mobile screenshots via overlapping vertical tile slicing
- Configurable redaction modes: mosaic, blur, solid, or debug box overlay
- Pure CPU inference via ONNX Runtime (works identically across Windows/macOS/Linux/Android/iOS/Web)
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw, ImageFilter

CLASS_NAMES = ("avatar", "username")
CLASS_COLORS = ((0, 210, 90), (255, 80, 40))


def letterbox(img_rgb: np.ndarray, target_size: tuple[int, int] = (640, 640)) -> tuple[np.ndarray, float]:
    th, tw = target_size
    h, w = img_rgb.shape[:2]
    r = min(th / h, tw / w)
    nh, nw = int(h * r), int(w * r)
    resized = np.array(Image.fromarray(img_rgb).resize((nw, nh), Image.Resampling.BILINEAR))
    padded = np.full((th, tw, 3), 114, dtype=np.uint8)
    padded[:nh, :nw, :] = resized
    # YOLOX expects BGR float32 NCHW (unnormalized 0..255)
    bgr = padded[:, :, ::-1].astype(np.float32)
    chw = np.transpose(bgr, (2, 0, 1))[None, ...]
    return np.ascontiguousarray(chw), r


def decode_yolox_outputs(
    outputs: np.ndarray,
    img_size: tuple[int, int] = (640, 640),
    strides: tuple[int, ...] = (8, 16, 32),
) -> np.ndarray:
    """Decode raw YOLOX head outputs (if exported without decode_in_inference) into xyxy pixel coords."""
    grids = []
    expanded_strides = []
    hsizes = [img_size[0] // s for s in strides]
    wsizes = [img_size[1] // s for s in strides]

    for hsize, wsize, stride in zip(hsizes, wsizes, strides):
        xv, yv = np.meshgrid(np.arange(wsize), np.arange(hsize))
        grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(grid)
        expanded_strides.append(np.full((*grid.shape[:2], 1), stride))

    grids_cat = np.concatenate(grids, 1)
    strides_cat = np.concatenate(expanded_strides, 1)

    out = outputs.copy()
    out[..., :2] = (out[..., :2] + grids_cat) * strides_cat
    out[..., 2:4] = np.exp(out[..., 2:4]) * strides_cat
    return out


def nms_boxes(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> list[int]:
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        order = order[np.where(iou <= iou_thr)[0] + 1]
    return keep


class YoloxMasker:
    def __init__(
        self,
        onnx_path: str | Path,
        input_size: tuple[int, int] = (640, 640),
        decoded_in_graph: bool = True,
        num_threads: int = 4,
    ) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = num_threads
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(onnx_path), opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.input_size = input_size
        self.decoded_in_graph = decoded_in_graph

    def _predict_tile(self, tile_rgb: np.ndarray, conf_thr: float, iou_thr: float) -> list[dict[str, Any]]:
        inp, ratio = letterbox(tile_rgb, self.input_size)
        raw = self.session.run(None, {self.input_name: inp})[0]
        preds = raw if self.decoded_in_graph else decode_yolox_outputs(raw, self.input_size)
        preds = preds[0]  # (N, 5 + num_classes)

        boxes_cxcywh = preds[:, :4]
        obj_conf = preds[:, 4:5]
        cls_probs = preds[:, 5:]
        cls_ids = np.argmax(cls_probs, axis=1)
        scores = (obj_conf[:, 0] * cls_probs[np.arange(len(cls_ids)), cls_ids])

        mask = scores >= conf_thr
        if not np.any(mask):
            return []

        boxes_cxcywh = boxes_cxcywh[mask]
        scores = scores[mask]
        cls_ids = cls_ids[mask]

        xyxy = np.empty_like(boxes_cxcywh)
        xyxy[:, 0] = (boxes_cxcywh[:, 0] - boxes_cxcywh[:, 2] / 2.0) / ratio
        xyxy[:, 1] = (boxes_cxcywh[:, 1] - boxes_cxcywh[:, 3] / 2.0) / ratio
        xyxy[:, 2] = (boxes_cxcywh[:, 0] + boxes_cxcywh[:, 2] / 2.0) / ratio
        xyxy[:, 3] = (boxes_cxcywh[:, 1] + boxes_cxcywh[:, 3] / 2.0) / ratio

        dets = []
        for cls_id in range(len(CLASS_NAMES)):
            idx = np.where(cls_ids == cls_id)[0]
            if len(idx) == 0:
                continue
            keep = nms_boxes(xyxy[idx], scores[idx], iou_thr)
            for k in keep:
                j = idx[k]
                dets.append({
                    "cls_id": int(cls_id),
                    "label": CLASS_NAMES[cls_id],
                    "score": float(scores[j]),
                    "box": [float(v) for v in xyxy[j]],
                })
        return dets

    def detect(
        self,
        img: Image.Image,
        conf_thr: float = 0.25,
        iou_thr: float = 0.45,
        slice_tall: bool = True,
    ) -> list[dict[str, Any]]:
        rgb = np.array(img.convert("RGB"))
        h, w = rgb.shape[:2]

        # Vertical slicing for tall mobile/long screenshots (h / w > 2.3)
        if not slice_tall or h <= int(w * 2.3):
            return self._predict_tile(rgb, conf_thr, iou_thr)

        tile_h = int(w * 1.8)
        step = int(tile_h * 0.82)
        all_dets: list[dict[str, Any]] = []
        y0 = 0
        while y0 < h:
            y1 = min(h, y0 + tile_h)
            tile_dets = self._predict_tile(rgb[y0:y1, :, :], conf_thr, iou_thr)
            for d in tile_dets:
                x1, ty1, x2, ty2 = d["box"]
                d["box"] = [x1, ty1 + y0, x2, ty2 + y0]
                all_dets.append(d)
            if y1 >= h:
                break
            y0 += step

        # Global class-wise NMS across tile overlaps
        merged: list[dict[str, Any]] = []
        for cls_id in range(len(CLASS_NAMES)):
            sub = [d for d in all_dets if d["cls_id"] == cls_id]
            if not sub:
                continue
            boxes = np.array([d["box"] for d in sub], dtype=np.float32)
            scores = np.array([d["score"] for d in sub], dtype=np.float32)
            for k in nms_boxes(boxes, scores, iou_thr):
                merged.append(sub[k])
        return merged


def apply_mask(
    img: Image.Image,
    dets: list[dict[str, Any]],
    mode: str = "mosaic",
    pad_ratio: float = 0.06,
) -> Image.Image:
    out = img.convert("RGB").copy()
    w, h = out.size
    draw = ImageDraw.Draw(out)

    for d in dets:
        x1, y1, x2, y2 = d["box"]
        bw, bh = x2 - x1, y2 - y1
        px, py = bw * pad_ratio, bh * pad_ratio
        ix1 = max(0, int(x1 - px))
        iy1 = max(0, int(y1 - py))
        ix2 = min(w, int(x2 + px))
        iy2 = min(h, int(y2 + py))
        if ix2 <= ix1 + 2 or iy2 <= iy1 + 2:
            continue

        if mode == "debug":
            color = CLASS_COLORS[d["cls_id"]]
            draw.rectangle([ix1, iy1, ix2, iy2], outline=color, width=2)
            tag = f"{'AV' if d['cls_id']==0 else 'UN'} {d['score']:.2f}"
            ty = max(0, iy1 - 14)
            draw.rectangle([ix1, ty, ix1 + 48, ty + 14], fill=color)
            draw.text((ix1 + 2, ty + 1), tag, fill=(255, 255, 255))
        elif mode == "solid":
            draw.rectangle([ix1, iy1, ix2, iy2], fill=(24, 24, 28))
        elif mode == "blur":
            crop = out.crop((ix1, iy1, ix2, iy2)).filter(ImageFilter.GaussianBlur(radius=max(6, min(bw, bh) / 3)))
            out.paste(crop, (ix1, iy1))
        else:  # mosaic
            crop = out.crop((ix1, iy1, ix2, iy2))
            cell = max(6, int(min(bw, bh) / 4))
            small = crop.resize((max(1, (ix2 - ix1) // cell), max(1, (iy2 - iy1) // cell)), Image.Resampling.BILINEAR)
            mosaic = small.resize((ix2 - ix1, iy2 - iy1), Image.Resampling.NEAREST)
            out.paste(mosaic, (ix1, iy1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--input", required=True, help="Image file or directory")
    ap.add_argument("--output", required=True, help="Output file or directory")
    ap.add_argument("--mode", choices=["mosaic", "blur", "solid", "debug"], default="debug")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--iou", type=float, default=0.45)
    ap.add_argument("--limit", type=int, default=20)
    args = ap.parse_args()

    masker = YoloxMasker(args.onnx)
    in_path = Path(args.input)
    out_path = Path(args.output)

    files = [in_path] if in_path.is_file() else sorted(
        p for p in in_path.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    )[: args.limit]

    if in_path.is_dir():
        out_path.mkdir(parents=True, exist_ok=True)

    times_ms = []
    for f in files:
        im = Image.open(f)
        t0 = time.perf_counter()
        dets = masker.detect(im, conf_thr=args.conf, iou_thr=args.iou)
        dt = (time.perf_counter() - t0) * 1000.0
        times_ms.append(dt)
        masked = apply_mask(im, dets, mode=args.mode)
        dst = out_path if in_path.is_file() else out_path / f.name
        masked.save(dst, quality=92)
        n_av = sum(1 for d in dets if d["cls_id"] == 0)
        n_un = sum(1 for d in dets if d["cls_id"] == 1)
        print(f"  {f.name}: {dt:5.1f} ms | av={n_av} un={n_un}")

    if times_ms:
        print(f"Avg CPU latency: {sum(times_ms)/len(times_ms):.1f} ms over {len(times_ms)} images")


if __name__ == "__main__":
    main()
