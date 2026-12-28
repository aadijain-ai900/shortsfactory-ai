"""Free stock visuals fetcher: Pixabay API (primary) -> Pexels API (optional fallback)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import httpx

PIXABAY_VIDEO_URL = "https://pixabay.com/api/videos/"
PIXABAY_IMAGE_URL = "https://pixabay.com/api/"
PEXELS_VIDEO_URL = "https://api.pexels.com/videos/search"
PEXELS_IMAGE_URL = "https://api.pexels.com/v1/search"


def build_stock_query(scene_prompt: str, fallback_query: str = "dark foggy night") -> str:
    """Distill a scene prompt into concise stock-search keywords."""
    stop = {
        "vertical", "9:16", "shot", "scene", "close-up", "medium", "wide",
        "animated", "animation", "stylized", "3d", "pixar", "noir", "cinematic",
        "with", "and", "the", "from", "into", "that", "this", "his", "her",
        "its", "aarav", "looking", "out", "down", "back", "over", "shoulder",
    }
    words = [
        w.lower()
        for w in re.findall(r"[A-Za-z]+", scene_prompt)
        if len(w) >= 4 and w.lower() not in stop
    ]
    picked: list[str] = []
    for w in words:
        if w not in picked:
            picked.append(w)
        if len(picked) >= 4:
            break
    if not picked:
        return fallback_query
    # Ensure moody atmosphere keyword helps stock matching
    mood_words = {"dark", "night", "fog", "foggy", "shadow", "rain", "eerie", "horror", "mist", "empty"}
    if not any(w in mood_words for w in picked):
        picked.insert(0, "dark")
    return " ".join(picked[:4])


def _download_file(client: httpx.Client, url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with client.stream("GET", url, follow_redirects=True, timeout=45.0) as resp:
        resp.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=65536):
                fh.write(chunk)
    return dest


def _pick_pixabay_video_url(hit: dict[str, Any]) -> tuple[str | None, int, int]:
    videos = hit.get("videos") or {}
    for tier in ("large", "medium", "small", "tiny"):
        item = videos.get(tier)
        if isinstance(item, dict) and item.get("url"):
            return str(item["url"]), int(item.get("width", 0)), int(item.get("height", 0))
    return None, 0, 0


def _try_pixabay(
    client: httpx.Client,
    api_key: str,
    query: str,
    dest_dir: Path,
    scene_id: int,
) -> dict[str, Any] | None:
    # 1. Try video endpoint first
    resp = client.get(
        PIXABAY_VIDEO_URL,
        params={
            "key": api_key,
            "q": query,
            "safesearch": "true",
            "per_page": 8,
        },
        timeout=20.0,
    )
    if resp.status_code == 200:
        hits = (resp.json() or {}).get("hits") or []
        # Prefer portrait hits when available, otherwise largest resolution
        hits_sorted = sorted(
            hits,
            key=lambda h: (
                1 if (_pick_pixabay_video_url(h)[2] >= _pick_pixabay_video_url(h)[1]) else 0,
                _pick_pixabay_video_url(h)[1] * _pick_pixabay_video_url(h)[2],
            ),
            reverse=True,
        )
        for hit in hits_sorted:
            url, w, h = _pick_pixabay_video_url(hit)
            if url:
                dest = dest_dir / f"stock_scene_{scene_id:02d}.mp4"
                _download_file(client, url, dest)
                return {
                    "provider": "pixabay",
                    "media_type": "video",
                    "path": str(dest),
                    "width": w,
                    "height": h,
                    "query": query,
                    "source_id": str(hit.get("id", "")),
                }

    # 2. Fallback to Pixabay photo endpoint
    resp_img = client.get(
        PIXABAY_IMAGE_URL,
        params={
            "key": api_key,
            "q": query,
            "image_type": "photo",
            "safesearch": "true",
            "per_page": 8,
        },
        timeout=20.0,
    )
    if resp_img.status_code == 200:
        hits = (resp_img.json() or {}).get("hits") or []
        for hit in hits:
            img_url = hit.get("largeImageURL") or hit.get("webformatURL")
            if img_url:
                dest = dest_dir / f"stock_scene_{scene_id:02d}.jpg"
                _download_file(client, str(img_url), dest)
                return {
                    "provider": "pixabay",
                    "media_type": "image",
                    "path": str(dest),
                    "width": int(hit.get("imageWidth", 0)),
                    "height": int(hit.get("imageHeight", 0)),
                    "query": query,
                    "source_id": str(hit.get("id", "")),
                }
    return None


def _try_pexels(
    client: httpx.Client,
    api_key: str,
    query: str,
    dest_dir: Path,
    scene_id: int,
) -> dict[str, Any] | None:
    headers = {"Authorization": api_key}
    # 1. Try Pexels portrait video search
    resp = client.get(
        PEXELS_VIDEO_URL,
        headers=headers,
        params={"query": query, "orientation": "portrait", "per_page": 8},
        timeout=20.0,
    )
    if resp.status_code == 200:
        videos = (resp.json() or {}).get("videos") or []
        for vid in videos:
            files = vid.get("video_files") or []
            mp4s = [f for f in files if f.get("file_type") == "video/mp4" and f.get("link")]
            mp4s.sort(key=lambda f: int(f.get("height", 0)), reverse=True)
            if mp4s:
                chosen = mp4s[0]
                dest = dest_dir / f"stock_scene_{scene_id:02d}.mp4"
                _download_file(client, str(chosen["link"]), dest)
                return {
                    "provider": "pexels",
                    "media_type": "video",
                    "path": str(dest),
                    "width": int(chosen.get("width", 0)),
                    "height": int(chosen.get("height", 0)),
                    "query": query,
                    "source_id": str(vid.get("id", "")),
                }

    # 2. Fallback to Pexels portrait photo search
    resp_img = client.get(
        PEXELS_IMAGE_URL,
        headers=headers,
        params={"query": query, "orientation": "portrait", "per_page": 8},
        timeout=20.0,
    )
    if resp_img.status_code == 200:
        photos = (resp_img.json() or {}).get("photos") or []
        for photo in photos:
            src = photo.get("src") or {}
            img_url = src.get("large2x") or src.get("portrait") or src.get("large")
            if img_url:
                dest = dest_dir / f"stock_scene_{scene_id:02d}.jpg"
                _download_file(client, str(img_url), dest)
                return {
                    "provider": "pexels",
                    "media_type": "image",
                    "path": str(dest),
                    "width": int(photo.get("width", 0)),
                    "height": int(photo.get("height", 0)),
                    "query": query,
                    "source_id": str(photo.get("id", "")),
                }
    return None


def fetch_free_stock_asset(
    *,
    query: str,
    dest_dir: Path,
    scene_id: int,
    pixabay_api_key: str | None = None,
    pexels_api_key: str | None = None,
    client_override: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Fetch a free stock video or photo (Pixabay primary -> Pexels optional fallback).

    Returns normalized dict or None if no API keys are configured or no matches are found.
    Never raises on empty results or missing keys so caller can fall back to procedural FFmpeg.
    """
    pb_key = (os.environ.get("PIXABAY_API_KEY", "") if pixabay_api_key is None else pixabay_api_key).strip()
    px_key = (os.environ.get("PEXELS_API_KEY", "") if pexels_api_key is None else pexels_api_key).strip()

    if not pb_key and not px_key:
        return None

    def _run(client: httpx.Client) -> dict[str, Any] | None:
        if pb_key:
            try:
                hit = _try_pixabay(client, pb_key, query, dest_dir, scene_id)
                if hit:
                    return hit
            except Exception:
                pass
        if px_key:
            try:
                hit = _try_pexels(client, px_key, query, dest_dir, scene_id)
                if hit:
                    return hit
            except Exception:
                pass
        return None

    if client_override is not None:
        return _run(client_override)
    with httpx.Client(timeout=20.0) as client:
        return _run(client)
