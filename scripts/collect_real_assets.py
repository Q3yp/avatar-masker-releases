#!/usr/bin/env python3
"""Collect real avatar thumbnails (human, anime, pets) and real UI screenshots from public Hugging Face datasets."""

from __future__ import annotations

import concurrent.futures
import io
import json
import re
import time
from pathlib import Path
from typing import Any

import requests
from PIL import Image
from tqdm import tqdm

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
AVATAR_DIR = RAW_DIR / "avatars"
REAL_NEG_DIR = RAW_DIR / "real_negatives"
REAL_EVAL_DIR = RAW_DIR / "real_eval_candidates"
WAVE_EVAL_DIR = RAW_DIR / "wave_ui_eval"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "avatar-masker-data-collector/0.1"})

SOCIAL_KEYWORDS = re.compile(
    r"\b(avatar|profile[-_ ]?pic|user[-_ ]?name|username|author|testimonial|comment|reviewer|"
    r"team[-_ ]?member|chat|message|follower|handle|account[-_ ]?name|gravatar|portrait|headshot)\b",
    re.IGNORECASE,
)


def fetch_hf_rows(dataset: str, split: str, total: int, config: str = "default", batch: int = 100) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset = 0
    while len(rows) < total:
        length = min(batch, total - len(rows))
        resp = SESSION.get(
            "https://datasets-server.huggingface.co/rows",
            params={
                "dataset": dataset,
                "config": config,
                "split": split,
                "offset": offset,
                "length": length,
            },
            timeout=25,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"HF datasets-server failed for {dataset}/{split} at offset={offset}: {resp.status_code} {resp.text[:160]}")
        payload = resp.json()
        chunk = payload.get("rows", [])
        if not chunk:
            break
        rows.extend(item["row"] for item in chunk)
        offset += len(chunk)
        if len(chunk) < length:
            break
        time.sleep(0.15)
    return rows


def download_and_save_image(url: str, out_path: Path, resize_square: int | None = None, max_side: int | None = None) -> bool:
    if out_path.exists():
        return True
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        if resize_square is not None:
            w, h = img.size
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            img = img.crop((left, top, left + side, top + side)).resize(
                (resize_square, resize_square), Image.Resampling.LANCZOS
            )
        elif max_side is not None:
            w, h = img.size
            if max(w, h) > max_side:
                scale = max_side / max(w, h)
                img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, format="JPEG", quality=90)
        return True
    except Exception:
        return False


def collect_avatar_subset(
    name: str,
    candidates: list[tuple[str, str, str]],
    target_count: int,
    out_dir: Path,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for dataset, split, image_key in candidates:
        try:
            print(f"[{name}] Fetching {target_count} rows from {dataset} ({split})...")
            rows = fetch_hf_rows(dataset, split, target_count)
            urls = []
            for idx, row in enumerate(rows):
                img_field = row.get(image_key)
                if isinstance(img_field, dict) and img_field.get("src"):
                    urls.append((idx, img_field["src"]))
            if not urls:
                continue

            ok = 0
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                futs = {
                    pool.submit(download_and_save_image, url, out_dir / f"{name}_{idx:04d}.jpg", 128, None): idx
                    for idx, url in urls
                }
                for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc=f"avatars:{name}"):
                    if fut.result():
                        ok += 1
            print(f"[{name}] Saved {ok}/{len(urls)} avatars from {dataset}.")
            return {"source": dataset, "split": split, "count": ok, "dir": str(out_dir.relative_to(ROOT))}
        except Exception as exc:
            print(f"[{name}] Skipping {dataset}: {exc}")
    return {"source": None, "split": None, "count": 0, "dir": str(out_dir.relative_to(ROOT))}


def collect_webui_real_screenshots(target_negatives: int = 180, target_eval: int = 80) -> dict[str, Any]:
    REAL_NEG_DIR.mkdir(parents=True, exist_ok=True)
    REAL_EVAL_DIR.mkdir(parents=True, exist_ok=True)
    print("[webui] Fetching real web UI screenshots from ronantakizawa/webui (MIT)...")
    rows = fetch_hf_rows("ronantakizawa/webui", "validation", 400)

    neg_jobs: list[tuple[str, Path, dict[str, Any]]] = []
    eval_jobs: list[tuple[str, Path, dict[str, Any]]] = []

    for row in rows:
        img_field = row.get("image")
        if not isinstance(img_field, dict) or not img_field.get("src"):
            continue
        sample_id = str(row.get("sample_id") or len(neg_jobs) + len(eval_jobs))
        html = str(row.get("html") or "")
        desc = str(row.get("description") or "")
        viewport = str(row.get("viewport") or "unknown")
        has_social = bool(SOCIAL_KEYWORDS.search(html) or SOCIAL_KEYWORDS.search(desc))
        meta = {
            "sample_id": sample_id,
            "viewport": viewport,
            "source_name": row.get("source_name"),
            "description": desc[:240],
        }
        if has_social:
            if len(eval_jobs) < target_eval:
                eval_jobs.append((img_field["src"], REAL_EVAL_DIR / f"webui_{sample_id}.jpg", meta))
        else:
            if len(neg_jobs) < target_negatives:
                neg_jobs.append((img_field["src"], REAL_NEG_DIR / f"webui_neg_{sample_id}.jpg", meta))

        if len(neg_jobs) >= target_negatives and len(eval_jobs) >= target_eval:
            break

    def run_jobs(jobs: list[tuple[str, Path, dict[str, Any]]], label: str) -> list[dict[str, Any]]:
        saved_meta: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            futs = {
                pool.submit(download_and_save_image, url, path, None, 1440): (path, meta)
                for url, path, meta in jobs
            }
            for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc=label):
                path, meta = futs[fut]
                if fut.result():
                    meta["file"] = str(path.relative_to(ROOT))
                    saved_meta.append(meta)
        return saved_meta

    neg_saved = run_jobs(neg_jobs, "webui:negatives")
    eval_saved = run_jobs(eval_jobs, "webui:eval_social")
    (RAW_DIR / "webui_metadata.json").write_text(
        json.dumps({"negatives": neg_saved, "eval_social": eval_saved}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[webui] Saved {len(neg_saved)} verified real negatives + {len(eval_saved)} real social eval candidates.")
    return {
        "source": "ronantakizawa/webui",
        "license": "MIT",
        "real_negatives": len(neg_saved),
        "real_eval_social": len(eval_saved),
    }


def collect_wave_ui_eval(target_images: int = 80) -> dict[str, Any]:
    WAVE_EVAL_DIR.mkdir(parents=True, exist_ok=True)
    print("[wave-ui] Fetching diverse real desktop/mobile UI screenshots from agentsea/wave-ui...")
    rows = fetch_hf_rows("agentsea/wave-ui", "test", 300)
    seen_urls: set[str] = set()
    jobs: list[tuple[str, Path, dict[str, Any]]] = []
    for idx, row in enumerate(rows):
        img_field = row.get("image")
        if not isinstance(img_field, dict) or not img_field.get("src"):
            continue
        url = img_field["src"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        platform = str(row.get("platform") or "unknown")
        jobs.append((url, WAVE_EVAL_DIR / f"wave_{platform}_{len(jobs):04d}.jpg", {"platform": platform, "source": row.get("source")}))
        if len(jobs) >= target_images:
            break

    saved = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(download_and_save_image, url, path, None, 1440) for url, path, _ in jobs]
        for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc="wave-ui:eval"):
            if fut.result():
                saved += 1
    print(f"[wave-ui] Saved {saved} real UI screenshots for real-world evaluation.")
    return {"source": "agentsea/wave-ui", "real_eval_ui": saved}


def main() -> None:
    manifest: dict[str, Any] = {"avatars": {}, "real_ui": {}}

    manifest["avatars"]["human"] = collect_avatar_subset(
        "human",
        [("merkol/ffhq-256", "train", "image"), ("bitmind/ffhq-256", "train", "image")],
        target_count=220,
        out_dir=AVATAR_DIR / "human",
    )
    manifest["avatars"]["anime"] = collect_avatar_subset(
        "anime",
        [
            ("puruchinera/anime-faces-256", "train", "image"),
            ("Thunderbeast/anime-faces", "train", "image"),
            ("nullHawk/anime-pixel-art-animefacesv2", "train", "image"),
        ],
        target_count=220,
        out_dir=AVATAR_DIR / "anime",
    )
    manifest["avatars"]["pet"] = collect_avatar_subset(
        "pet",
        [("Bingsu/Cat_and_Dog", "test", "image")],
        target_count=200,
        out_dir=AVATAR_DIR / "pet",
    )

    manifest["real_ui"]["webui"] = collect_webui_real_screenshots(target_negatives=180, target_eval=80)
    manifest["real_ui"]["wave_ui"] = collect_wave_ui_eval(target_images=80)

    (RAW_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== Collection Complete ===")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
