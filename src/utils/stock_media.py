"""Free stock visuals fetcher:
1. Unsplash API (primary, UNSPLASH_ACCESS_KEY, Authorization: Client-ID <key>)
   - Follows Unsplash API guidelines: pings links.download_location and returns
     photographer attribution ("Photo by <name> on Unsplash").
2. Pixabay API (optional secondary, PIXABAY_API_KEY)
3. Pexels API (optional secondary, PEXELS_API_KEY)
4. Local royalty-free files in assets/backgrounds/ (photos or clips)
Returns None if nothing is configured/found so Stage 2 falls back to procedural FFmpeg.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import httpx

UNSPLASH_SEARCH_URL = "https://api.unsplash.com/search/photos"
PIXABAY_VIDEO_URL = "https://pixabay.com/api/videos/"
PIXABAY_IMAGE_URL = "https://pixabay.com/api/"
PEXELS_VIDEO_URL = "https://api.pexels.com/videos/search"
PEXELS_IMAGE_URL = "https://api.pexels.com/v1/search"

LOCAL_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
LOCAL_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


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


def _try_unsplash(
    client: httpx.Client,
    access_key: str,
    query: str,
    dest_dir: Path,
    scene_id: int,
) -> dict[str, Any] | None:
    headers = {
        "Authorization": f"Client-ID {access_key}",
        "Accept-Version": "v1",
    }
    resp = client.get(
        UNSPLASH_SEARCH_URL,
        headers=headers,
        params={
            "query": query,
            "orientation": "portrait",
            "per_page": 8,
            "content_filter": "high",
        },
        timeout=20.0,
    )
    if resp.status_code != 200:
        return None

    results = (resp.json() or {}).get("results") or []
    for photo in results:
        urls = photo.get("urls") or {}
        img_url = urls.get("regular") or urls.get("full") or urls.get("small")
        if not img_url:
            continue

        # Trigger links.download_location per Unsplash API guidelines
        download_tracked = False
        download_loc = (photo.get("links") or {}).get("download_location")
        if download_loc:
            try:
                dl_resp = client.get(str(download_loc), headers=headers, timeout=15.0)
                download_tracked = dl_resp.status_code == 200
            except Exception:
                download_tracked = False

        dest = dest_dir / f"stock_scene_{scene_id:02d}.jpg"
        _download_file(client, str(img_url), dest)

        user = photo.get("user") or {}
        photographer = str(user.get("name") or user.get("username") or "Unknown Photographer").strip()
        profile_link = str(((user.get("links") or {}).get("html")) or "https://unsplash.com").strip()
        attribution = f"Photo by {photographer} on Unsplash ({profile_link})"
        return {
            "provider": "unsplash",
            "media_type": "image",
            "path": str(dest),
            "width": int(photo.get("width", 0)),
            "height": int(photo.get("height", 0)),
            "query": query,
            "source_id": str(photo.get("id", "")),
            "photographer": photographer,
            "attribution": attribution,
            "download_location_triggered": download_tracked,
        }
    return None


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
                    "attribution": None,
                }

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
                    "attribution": None,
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
                    "attribution": None,
                }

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
                    "attribution": None,
                }
    return None


def pick_scene_local_override(local_dir: Path | None, scene_id: int) -> dict[str, Any] | None:
    """Check for scene-numbered custom assets (e.g., scene_01.mp4, scene_02.png) first."""
    if local_dir is None or not local_dir.exists() or not local_dir.is_dir():
        return None
    stems = (f"scene_{scene_id:02d}", f"scene_{scene_id}")
    ordered_exts = (".mp4", ".mov", ".webm", ".mkv", ".png", ".jpg", ".jpeg", ".webp")
    for stem in stems:
        for ext in ordered_exts:
            candidate = local_dir / f"{stem}{ext}"
            if candidate.is_file() and candidate.stat().st_size > 0:
                media_type = "video" if ext in LOCAL_VIDEO_EXTS else "image"
                return {
                    "provider": "local_scene_override",
                    "media_type": media_type,
                    "path": str(candidate),
                    "width": 0,
                    "height": 0,
                    "query": stem,
                    "source_id": candidate.name,
                    "attribution": None,
                }
    return None


def pick_local_background(local_dir: Path | None, scene_id: int) -> dict[str, Any] | None:
    """Select a local royalty-free image/video from assets/backgrounds/ if present."""
    if local_dir is None or not local_dir.exists() or not local_dir.is_dir():
        return None
    candidates = sorted(
        p for p in local_dir.iterdir()
        if p.is_file() and p.suffix.lower() in (LOCAL_VIDEO_EXTS | LOCAL_IMAGE_EXTS)
    )
    if not candidates:
        return None
    chosen = candidates[(scene_id - 1) % len(candidates)]
    media_type = "video" if chosen.suffix.lower() in LOCAL_VIDEO_EXTS else "image"
    return {
        "provider": "local",
        "media_type": media_type,
        "path": str(chosen),
        "width": 0,
        "height": 0,
        "query": "local_backgrounds",
        "source_id": chosen.name,
        "attribution": None,
    }


def fetch_free_stock_asset(
    *,
    query: str,
    dest_dir: Path,
    scene_id: int,
    unsplash_access_key: str | None = None,
    pixabay_api_key: str | None = None,
    pexels_api_key: str | None = None,
    local_backgrounds_dir: Path | None = None,
    client_override: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Fetch a free visual asset in priority order:
    1. Scene-numbered local override (assets/backgrounds/scene_01.*)
    2. Unsplash API (primary remote)
    3. Pixabay API (optional secondary)
    4. Pexels API (optional secondary)
    5. Generic local file in assets/backgrounds/
    Returns None so Stage 2 falls back to procedural FFmpeg clips.
    """
    scene_override = pick_scene_local_override(local_backgrounds_dir, scene_id)
    if scene_override is not None:
        return scene_override

    un_key = (os.environ.get("UNSPLASH_ACCESS_KEY", "") if unsplash_access_key is None else unsplash_access_key).strip()
    pb_key = (os.environ.get("PIXABAY_API_KEY", "") if pixabay_api_key is None else pixabay_api_key).strip()
    px_key = (os.environ.get("PEXELS_API_KEY", "") if pexels_api_key is None else pexels_api_key).strip()

    def _try_remote(client: httpx.Client) -> dict[str, Any] | None:
        if un_key:
            try:
                hit = _try_unsplash(client, un_key, query, dest_dir, scene_id)
                if hit:
                    return hit
            except Exception:
                pass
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

    if un_key or pb_key or px_key:
        if client_override is not None:
            hit = _try_remote(client_override)
        else:
            with httpx.Client(timeout=20.0) as client:
                hit = _try_remote(client)
        if hit:
            return hit

    return pick_local_background(local_backgrounds_dir, scene_id)
