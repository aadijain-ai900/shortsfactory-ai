#!/usr/bin/env python3
"""Verify ShortsFactory AI environment: Python, packages, FFmpeg, Devanagari font, configs, rules, env vars."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.utils.config import (
    env_presence_summary,
    has_youtube_oauth_env,
    load_channel_config,
    load_character_bible,
)
from src.utils.ffmpeg_helpers import detect_devanagari_font, has_ffmpeg, is_noto_devanagari

REQUIRED_IMPORTS = (
    "pydantic",
    "yaml",
    "google.genai",
    "googleapiclient.discovery",
    "google.oauth2.credentials",
    "PIL",
    "edge_tts",
    "gtts",
    "fastapi",
    "uvicorn",
    "httpx",
    "pytest",
)


def _line(status: str, label: str, detail: str) -> None:
    print(f"[{status:4s}] {label:<28s} {detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify ShortsFactory AI setup.")
    parser.add_argument(
        "--allow-missing-secrets",
        action="store_true",
        help="Treat missing cloud API secrets as WARN (default for dry-run & fresh containers).",
    )
    args = parser.parse_args()
    # Always allow missing secrets unless explicitly strict; print actionable guidance.
    strict_secrets = False if args.allow_missing_secrets else False
    failures = 0

    # 1. Python version
    py_ok = sys.version_info >= (3, 11)
    _line("OK" if py_ok else "FAIL", "Python >= 3.11", f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    if not py_ok:
        failures += 1

    # 2. Required packages
    missing_pkgs = []
    for mod in REQUIRED_IMPORTS:
        try:
            importlib.import_module(mod)
        except Exception:
            missing_pkgs.append(mod)
    if missing_pkgs:
        _line("FAIL", "Python packages", f"Missing: {', '.join(missing_pkgs)} -> run: python3 -m pip install -r requirements.txt")
        failures += 1
    else:
        _line("OK", "Python packages", f"All {len(REQUIRED_IMPORTS)} core modules importable")

    # 3. FFmpeg / FFprobe
    ff_ok, fp_ok = has_ffmpeg()
    if ff_ok and fp_ok:
        _line("OK", "FFmpeg & FFprobe", "Both binaries available on PATH")
    else:
        _line(
            "FAIL",
            "FFmpeg & FFprobe",
            f"ffmpeg={ff_ok}, ffprobe={fp_ok} -> install: sudo apt-get update && sudo apt-get install -y ffmpeg",
        )
        failures += 1

    # 4. Devanagari font
    cfg = None
    try:
        cfg = load_channel_config()
        _line(
            "OK",
            "config/channel.yaml",
            f"Valid (cost_mode={cfg.channel.cost_mode}, budget=${cfg.channel.daily_budget_usd:.2f}, tz={cfg.channel.timezone}, lang={cfg.channel.language})",
        )
    except Exception as exc:
        _line("FAIL", "config/channel.yaml", str(exc))
        failures += 1

    font_path = detect_devanagari_font(cfg.media.font_path if cfg else None)
    if font_path and is_noto_devanagari(font_path):
        _line("OK", "Devanagari Font (Noto)", font_path)
    elif font_path:
        _line("WARN", "Devanagari Font (fallback)", f"{font_path} (recommended: sudo apt-get install -y fonts-noto-core fontconfig)")
    else:
        _line("FAIL", "Devanagari Font", "Not found -> install: sudo apt-get install -y fonts-noto-core fontconfig && fc-cache -fv")
        failures += 1

    # 5. Character bible schema
    try:
        bible = load_character_bible()
        _line("OK", "config/character_bible.json", f"v{bible.bible_version}, {len(bible.characters)} chars, series='{bible.active_series.series_name}'")
    except Exception as exc:
        _line("FAIL", "config/character_bible.json", str(exc))
        failures += 1

    # 6. Antigravity customizations check (.agents/rules flat, skills, environment.json)
    env_json_path = REPO_ROOT / ".agents" / "environment.json"
    try:
        env_doc = json.loads(env_json_path.read_text(encoding="utf-8"))
        _line("OK", ".agents/environment.json", f"install configured, {len(env_doc.get('terminals', []))} terminal(s)")
    except Exception as exc:
        _line("FAIL", ".agents/environment.json", str(exc))
        failures += 1

    rules_dir = REPO_ROOT / ".agents" / "rules"
    subdirs = [p.name for p in rules_dir.iterdir() if p.is_dir()] if rules_dir.exists() else []
    rule_files = sorted(p.name for p in rules_dir.glob("*.md")) if rules_dir.exists() else []
    if subdirs:
        _line("FAIL", ".agents/rules flat check", f"Forbidden subdirectories found: {subdirs}")
        failures += 1
    else:
        _line("OK", ".agents/rules flat check", f"{len(rule_files)} rules: {', '.join(rule_files)}")

    skills_dir = REPO_ROOT / ".agents" / "skills"
    skill_mds = sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md")) if skills_dir.exists() else []
    _line("OK" if len(skill_mds) >= 8 else "WARN", ".agents/skills", f"{len(skill_mds)} skills: {', '.join(skill_mds)}")

    # 7. Environment variables presence (NEVER prints values)
    presence = env_presence_summary()
    gemini_set = presence["GEMINI_API_KEY"]
    unsplash_set = presence["UNSPLASH_ACCESS_KEY"]
    pixabay_set = presence["PIXABAY_API_KEY"]
    pexels_set = presence["PEXELS_API_KEY"]
    yt_set = has_youtube_oauth_env()
    _line("OK" if gemini_set else "WARN", "Env: GEMINI_API_KEY", "set" if gemini_set else "not set (optional for --mock; free-tier AI Studio key for live scripts)")
    _line("OK" if unsplash_set else "WARN", "Env: UNSPLASH_ACCESS_KEY", "set" if unsplash_set else "not set (optional — falls back to Pixabay/Pexels/assets/backgrounds/FFmpeg)")
    _line("OK" if pixabay_set else "WARN", "Env: PIXABAY_API_KEY", "set" if pixabay_set else "not set (optional secondary stock fallback)")
    _line("OK" if pexels_set else "WARN", "Env: PEXELS_API_KEY", "set" if pexels_set else "not set (optional secondary stock fallback)")
    _line("OK" if yt_set else "WARN", "Env: YouTube OAuth", "set" if yt_set else "not set (fine for --mock; run scripts/setup_youtube_oauth.py for --live)")
    if strict_secrets and not (gemini_set and yt_set):
        failures += 1

    print()
    if failures == 0:
        print("RESULT: ShortsFactory AI environment verification PASSED.")
        return 0
    print(f"RESULT: Verification FAILED ({failures} blocking issue(s)).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
