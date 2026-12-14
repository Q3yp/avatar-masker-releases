#!/usr/bin/env python3
"""Collect real mobile UI screenshots from bevaya/ScreenSpot (Apache-2.0) for real-world evaluation."""

from __future__ import annotations

import concurrent.futures
import io
import json
from pathlib import Path

import requests
from PIL import Image
from tqdm import tqdm

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "raw" / "screenspot_mobile_eval"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "avatar-masker-mobile-eval/0.1"})


def download_img(url: str, path: Path) -> bool:
    if path.exists():
        return True
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        w, h = img.size
        if max(w, h) > 1440:
            s = 1440 / max(w, h)
            img = img.resize((int(w * s), int(h * s)), Image.Resampling.LANCZOS)
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path, format="JPEG", quality=92)
        return True
    except Exception:
        return False


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seen_urls: set[str] = set()
    jobs: list[tuple[str, Path, dict]] = []

    for offset in range(0, 600, 100):
        r = SESSION.get(
            "https://datasets-server.huggingface.co/rows",
            params={"dataset": "bevaya/ScreenSpot", "config": "default", "split": "test", "offset": offset, "length": 100},
            timeout=25,
        )
        if r.status_code != 200:
            break
        rows = r.json().get("rows", [])
        if not rows:
            break
        for item in rows:
            row = item["row"]
            img_field = row.get("image")
            if not isinstance(img_field, dict) or not img_field.get("src"):
                continue
            src = img_field["src"]
            if src in seen_urls:
                continue
            # Prefer mobile portrait screenshots (height > width)
            w = img_field.get("width") or 0
            h = img_field.get("height") or 0
            if h > w or str(row.get("data_source", "")).lower() in ("ios", "android", "mobile"):
                seen_urls.add(src)
                idx = len(jobs)
                tag = str(row.get("data_source") or "mobile").lower()
                jobs.append((src, OUT_DIR / f"screenspot_{tag}_{idx:04d}.jpg", {"data_source": tag, "w": w, "h": h}))
                if len(jobs) >= 80:
                    break
        if len(jobs) >= 80:
            break

    saved = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(download_img, url, p): (p, meta) for url, p, meta in jobs}
        for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc="screenspot:mobile"):
            p, meta = futs[fut]
            if fut.result():
                meta["file"] = p.name
                saved.append(meta)

    (OUT_DIR / "meta.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ScreenSpot] Saved {len(saved)} real mobile screenshots -> {OUT_DIR}")


if __name__ == "__main__":
    main()
