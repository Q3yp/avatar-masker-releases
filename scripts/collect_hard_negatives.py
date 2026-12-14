#!/usr/bin/env python3
"""Collect diverse real non-social UI hard negatives (desktop, web, mobile) while strictly
excluding any image already in data/raw/screenspot_mobile_eval/ to prevent test leakage.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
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
NEG_DIR = RAW_DIR / "real_negatives_v2"
HELD_OUT_EVAL_DIR = RAW_DIR / "screenspot_mobile_eval"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "avatar-masker-hardneg/0.2"})

SOCIAL_FILTER = re.compile(
    r"\b(avatar|profile|user[-_ ]?name|username|author|testimonial|comment|reviewer|"
    r"team[-_ ]?member|chat|message|follower|handle|account|gravatar|portrait|headshot|"
    r"contact|friend|mail|inbox|twitter|weibo|wechat|discord|slack|reddit|instagram|"
    r"tiktok|douyin|xiaohongshu|facebook|linkedin|messenger|whatsapp|telegram|sign in|log in)\b",
    re.IGNORECASE,
)


def md5_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def load_held_out_hashes() -> set[str]:
    hashes: set[str] = set()
    if HELD_OUT_EVAL_DIR.exists():
        for p in HELD_OUT_EVAL_DIR.glob("*.jpg"):
            hashes.add(md5_bytes(p.read_bytes()))
    return hashes


def fetch_rows(dataset: str, split: str, offset: int, total: int, batch: int = 100) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cur = offset
    while len(rows) < total:
        length = min(batch, total - len(rows))
        r = SESSION.get(
            "https://datasets-server.huggingface.co/rows",
            params={"dataset": dataset, "config": "default", "split": split, "offset": cur, "length": length},
            timeout=25,
        )
        if r.status_code != 200:
            break
        chunk = r.json().get("rows", [])
        if not chunk:
            break
        rows.extend(item["row"] for item in chunk)
        cur += len(chunk)
        if len(chunk) < length:
            break
        time.sleep(0.12)
    return rows


def download_checked(url: str, out_path: Path, blocked_hashes: set[str], max_side: int = 1440) -> tuple[bool, str]:
    if out_path.exists():
        return True, ""
    try:
        r = SESSION.get(url, timeout=20)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            s = max_side / max(w, h)
            img = img.resize((int(w * s), int(h * s)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=92)
        jpg_bytes = buf.getvalue()
        hsh = md5_bytes(jpg_bytes)
        if hsh in blocked_hashes:
            return False, "held_out"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(jpg_bytes)
        return True, hsh
    except Exception:
        return False, "err"


def collect_webui_negatives(blocked_hashes: set[str], target: int = 160) -> int:
    """Pull real multi-viewport web UI negatives (fixing viewport uniqueness in filename)."""
    rows = fetch_rows("ronantakizawa/webui", "test", offset=0, total=500)
    jobs: list[tuple[str, Path]] = []
    seen_keys: set[str] = set()
    for row in rows:
        img_f = row.get("image")
        if not isinstance(img_f, dict) or not img_f.get("src"):
            continue
        html_txt = str(row.get("html") or "")
        desc = str(row.get("description") or "")
        if SOCIAL_FILTER.search(html_txt) or SOCIAL_FILTER.search(desc):
            continue
        sid = str(row.get("sample_id") or len(jobs))
        vp = str(row.get("viewport") or "vp").lower()
        key = f"{sid}_{vp}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        jobs.append((img_f["src"], NEG_DIR / f"webui_neg_{key}.jpg"))
        if len(jobs) >= target:
            break

    saved = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(download_checked, url, path, blocked_hashes) for url, path in jobs]
        for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc="neg:webui"):
            ok, hsh = fut.result()
            if ok:
                if hsh:
                    blocked_hashes.add(hsh)
                saved += 1
    return saved


def collect_wave_ui_negatives(blocked_hashes: set[str], target: int = 140) -> int:
    """Pull real desktop/web/mobile non-social UI screenshots from agentsea/wave-ui."""
    rows = fetch_rows("agentsea/wave-ui", "validation", offset=0, total=600)
    jobs: list[tuple[str, Path]] = []
    seen_urls: set[str] = set()
    for row in rows:
        img_f = row.get("image")
        if not isinstance(img_f, dict) or not img_f.get("src"):
            continue
        url = img_f["src"]
        if url in seen_urls:
            continue
        meta_txt = " ".join(str(row.get(k) or "") for k in ("instruction", "name", "description", "OCR", "purpose", "source"))
        if SOCIAL_FILTER.search(meta_txt):
            continue
        seen_urls.add(url)
        plat = str(row.get("platform") or "ui").lower()
        jobs.append((url, NEG_DIR / f"wave_neg_{plat}_{len(jobs):04d}.jpg"))
        if len(jobs) >= target:
            break

    saved = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(download_checked, url, path, blocked_hashes) for url, path in jobs]
        for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc="neg:wave_ui"):
            ok, hsh = fut.result()
            if ok:
                if hsh:
                    blocked_hashes.add(hsh)
                saved += 1
    return saved


def collect_screenspot_desktop_negatives(blocked_hashes: set[str], target: int = 70) -> int:
    """Pull non-overlapping ScreenSpot system/office/desktop/mobile screenshots (offset >= 600)."""
    rows = fetch_rows("bevaya/ScreenSpot", "test", offset=600, total=600)
    jobs: list[tuple[str, Path]] = []
    seen_urls: set[str] = set()
    for row in rows:
        img_f = row.get("image")
        if not isinstance(img_f, dict) or not img_f.get("src"):
            continue
        url = img_f["src"]
        if url in seen_urls:
            continue
        instr = str(row.get("instruction") or "")
        if SOCIAL_FILTER.search(instr):
            continue
        seen_urls.add(url)
        src_tag = str(row.get("data_source") or "os").lower()
        jobs.append((url, NEG_DIR / f"sspot_neg_{src_tag}_{len(jobs):04d}.jpg"))
        if len(jobs) >= target:
            break

    saved = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(download_checked, url, path, blocked_hashes) for url, path in jobs]
        for fut in tqdm(concurrent.futures.as_completed(futs), total=len(futs), desc="neg:screenspot"):
            ok, hsh = fut.result()
            if ok:
                if hsh:
                    blocked_hashes.add(hsh)
                saved += 1
    return saved


def main() -> None:
    NEG_DIR.mkdir(parents=True, exist_ok=True)
    blocked = load_held_out_hashes()
    print(f"[HardNeg] Protecting {len(blocked)} held-out ScreenSpot mobile eval images from leakage.")

    n_webui = collect_webui_negatives(blocked, target=160)
    n_wave = collect_wave_ui_negatives(blocked, target=140)
    n_sspot = collect_screenspot_desktop_negatives(blocked, target=70)

    total_files = len(list(NEG_DIR.glob("*.jpg")))
    summary = {
        "webui_neg": n_webui,
        "wave_ui_neg": n_wave,
        "screenspot_neg": n_sspot,
        "total_unique_files": total_files,
        "dir": str(NEG_DIR.relative_to(ROOT)),
    }
    (RAW_DIR / "hard_negatives_manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== Hard Negative Collection Complete ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
