#!/usr/bin/env python3
"""Merge synthetic annotated screenshots + verified real UI hard-negatives into YOLOX-ready COCO splits
and render visual QA bounding-box overlay previews.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SYNTH_DIR = ROOT / "data" / "synthetic"
REAL_NEG_DIRS = [
    ("real_webui_neg", ROOT / "data" / "raw" / "real_negatives"),
    ("real_hard_neg_v2", ROOT / "data" / "raw" / "real_negatives_v2"),
    ("real_hard_neg_v3", ROOT / "data" / "raw" / "real_negatives_v3"),
]
COCO_DIR = ROOT / "data" / "coco"
PREVIEW_DIR = ROOT / "data" / "preview"

CATEGORIES = [
    {"id": 1, "name": "avatar", "supercategory": "pii"},
    {"id": 2, "name": "username", "supercategory": "pii"},
]
LABEL_TO_CAT_ID = {"avatar": 1, "username": 2}
LABEL_COLORS = {"avatar": (0, 210, 90), "username": (255, 80, 40)}


def build_coco_dict(
    items: list[dict[str, Any]],
    img_out_dir: Path,
) -> tuple[dict[str, Any], Counter]:
    img_out_dir.mkdir(parents=True, exist_ok=True)
    images = []
    annotations = []
    stats = Counter()
    ann_id = 1

    for img_id, item in enumerate(items, start=1):
        src_path = Path(item["src_path"])
        dst_name = item["file_name"]
        shutil.copy2(src_path, img_out_dir / dst_name)

        w, h = int(item["width"]), int(item["height"])
        images.append({
            "id": img_id,
            "file_name": dst_name,
            "width": w,
            "height": h,
            "source": item["source"],
        })
        stats[f"img:{item['source']}"] += 1

        for box in item["boxes"]:
            bx, by, bw, bh = [float(v) for v in box["bbox"]]
            bx = max(0.0, min(float(w - 1), bx))
            by = max(0.0, min(float(h - 1), by))
            bw = max(1.0, min(float(w) - bx, bw))
            bh = max(1.0, min(float(h) - by, bh))
            area = round(bw * bh, 2)
            if area < 16.0:
                continue
            cat_id = LABEL_TO_CAT_ID[box["label"]]
            annotations.append({
                "id": ann_id,
                "image_id": img_id,
                "category_id": cat_id,
                "bbox": [round(bx, 2), round(by, 2), round(bw, 2), round(bh, 2)],
                "area": area,
                "iscrowd": 0,
            })
            stats[f"box:{box['label']}"] += 1
            ann_id += 1

    coco = {
        "info": {"description": "avatar-masker YOLOX-Tiny dataset (avatar + username)"},
        "licenses": [],
        "categories": CATEGORIES,
        "images": images,
        "annotations": annotations,
    }
    return coco, stats


def render_previews(items: list[dict[str, Any]], out_dir: Path, per_template: int = 1) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()

    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_source[it["source"]].append(it)

    saved: list[Path] = []
    for source, group in sorted(by_source.items()):
        for idx, it in enumerate(group[:per_template]):
            img = Image.open(it["src_path"]).convert("RGB")
            draw = ImageDraw.Draw(img)
            for box in it["boxes"]:
                x, y, w, h = box["bbox"]
                color = LABEL_COLORS[box["label"]]
                draw.rectangle([x, y, x + w, y + h], outline=color, width=2)
                tag = "AV" if box["label"] == "avatar" else "UN"
                ty = max(0, y - 13)
                draw.rectangle([x, ty, x + 22, ty + 13], fill=color)
                draw.text((x + 2, ty + 1), tag, fill=(255, 255, 255))
            out_path = out_dir / f"preview_{source}_{idx:02d}.jpg"
            img.save(out_path, format="JPEG", quality=92)
            saved.append(out_path)
    return saved


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--val-ratio", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--preview-only", action="store_true")
    args = ap.parse_args()

    synth_meta = json.loads((SYNTH_DIR / "annotations.json").read_text(encoding="utf-8"))
    all_items: list[dict[str, Any]] = []
    for rec in synth_meta:
        all_items.append({
            "src_path": str(SYNTH_DIR / "images" / rec["file_name"]),
            "file_name": rec["file_name"],
            "width": rec["width"],
            "height": rec["height"],
            "source": f"synth_{rec['template']}",
            "boxes": rec["boxes"],
        })

    if not args.preview_only:
        seen_names: set[str] = {it["file_name"] for it in all_items}
        for src_label, neg_dir in REAL_NEG_DIRS:
            if not neg_dir.exists():
                continue
            for p in sorted(neg_dir.glob("*.jpg")):
                if p.name in seen_names:
                    continue
                seen_names.add(p.name)
                with Image.open(p) as im:
                    w, h = im.size
                all_items.append({
                    "src_path": str(p),
                    "file_name": p.name,
                    "width": w,
                    "height": h,
                    "source": src_label,
                    "boxes": [],
                })

    saved_previews = render_previews(all_items, PREVIEW_DIR, per_template=1)
    print(f"[Preview] Rendered {len(saved_previews)} QA overlays in {PREVIEW_DIR}")

    if args.preview_only:
        return

    # Clean previous COCO splits to avoid stale images
    for sub in ["train2017", "val2017", "annotations"]:
        p = COCO_DIR / sub
        if p.exists():
            shutil.rmtree(p)
        p.mkdir(parents=True, exist_ok=True)

    # Stratified split by source
    rng = random.Random(args.seed)
    by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in all_items:
        by_src[it["source"]].append(it)

    train_items: list[dict[str, Any]] = []
    val_items: list[dict[str, Any]] = []
    for src, group in sorted(by_src.items()):
        rng.shuffle(group)
        n_val = max(1, int(round(len(group) * args.val_ratio))) if len(group) >= 5 else 0
        val_items.extend(group[:n_val])
        train_items.extend(group[n_val:])

    train_coco, train_stats = build_coco_dict(train_items, COCO_DIR / "train2017")
    val_coco, val_stats = build_coco_dict(val_items, COCO_DIR / "val2017")

    (COCO_DIR / "annotations" / "instances_train.json").write_text(
        json.dumps(train_coco, ensure_ascii=False), encoding="utf-8"
    )
    (COCO_DIR / "annotations" / "instances_val.json").write_text(
        json.dumps(val_coco, ensure_ascii=False), encoding="utf-8"
    )

    summary = {
        "train_images": len(train_coco["images"]),
        "train_annotations": len(train_coco["annotations"]),
        "train_avatars": train_stats["box:avatar"],
        "train_usernames": train_stats["box:username"],
        "val_images": len(val_coco["images"]),
        "val_annotations": len(val_coco["annotations"]),
        "val_avatars": val_stats["box:avatar"],
        "val_usernames": val_stats["box:username"],
        "train_by_source": {k.removeprefix("img:"): v for k, v in sorted(train_stats.items()) if k.startswith("img:")},
        "val_by_source": {k.removeprefix("img:"): v for k, v in sorted(val_stats.items()) if k.startswith("img:")},
    }
    (COCO_DIR / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n=== COCO Dataset Built ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
