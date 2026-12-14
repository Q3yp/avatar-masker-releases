#!/usr/bin/env python3
"""Validate COCO dataset integrity (images exist, boxes valid, class counts, box size stats)."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
COCO_DIR = ROOT / "data" / "coco"


def verify_split(split_name: str, img_dir_name: str, ann_name: str) -> dict:
    ann_path = COCO_DIR / "annotations" / ann_name
    img_dir = COCO_DIR / img_dir_name
    data = json.loads(ann_path.read_text(encoding="utf-8"))

    cat_map = {c["id"]: c["name"] for c in data["categories"]}
    img_map = {im["id"]: im for im in data["images"]}
    anns_by_img = Counter()
    box_counts = Counter()
    widths_by_cls: dict[str, list[float]] = {name: [] for name in cat_map.values()}
    heights_by_cls: dict[str, list[float]] = {name: [] for name in cat_map.values()}
    errors: list[str] = []

    for im in data["images"]:
        p = img_dir / im["file_name"]
        if not p.exists():
            errors.append(f"Missing image: {p}")
            continue
        with Image.open(p) as pil_im:
            if pil_im.size != (im["width"], im["height"]):
                errors.append(f"Size mismatch for {p}: meta=({im['width']},{im['height']}) actual={pil_im.size}")

    for ann in data["annotations"]:
        im = img_map.get(ann["image_id"])
        if im is None:
            errors.append(f"Orphan annotation id={ann['id']}")
            continue
        x, y, w, h = ann["bbox"]
        if w <= 0 or h <= 0 or x < -0.01 or y < -0.01 or x + w > im["width"] + 0.5 or y + h > im["height"] + 0.5:
            errors.append(f"Invalid bbox id={ann['id']} bbox={ann['bbox']} img=({im['width']},{im['height']})")
        cls_name = cat_map[ann["category_id"]]
        box_counts[cls_name] += 1
        anns_by_img[im["id"]] += 1
        widths_by_cls[cls_name].append(w)
        heights_by_cls[cls_name].append(h)

    neg_imgs = sum(1 for im_id in img_map if anns_by_img[im_id] == 0)
    size_stats = {}
    for cls_name in cat_map.values():
        ws = widths_by_cls[cls_name]
        hs = heights_by_cls[cls_name]
        if ws:
            size_stats[cls_name] = {
                "count": len(ws),
                "w_min": round(min(ws), 1),
                "w_median": round(statistics.median(ws), 1),
                "w_max": round(max(ws), 1),
                "h_min": round(min(hs), 1),
                "h_median": round(statistics.median(hs), 1),
                "h_max": round(max(hs), 1),
            }

    return {
        "split": split_name,
        "images": len(img_map),
        "zero_box_negatives": neg_imgs,
        "total_boxes": len(data["annotations"]),
        "box_stats": size_stats,
        "errors": errors[:20],
        "error_count": len(errors),
    }


def main() -> None:
    report = {
        "train": verify_split("train", "train2017", "instances_train.json"),
        "val": verify_split("val", "val2017", "instances_val.json"),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["train"]["error_count"] > 0 or report["val"]["error_count"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
