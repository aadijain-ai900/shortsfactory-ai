"""Configuration loading, path helpers, and secret environment access."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

from src.schemas.artifacts import ChannelConfig, CharacterBible

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
DEFAULT_CHANNEL_YAML = CONFIG_DIR / "channel.yaml"
DEFAULT_CHARACTER_BIBLE = CONFIG_DIR / "character_bible.json"

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")

SECRET_ENV_VARS = (
    "GEMINI_API_KEY",
    "UNSPLASH_ACCESS_KEY",
    "PIXABAY_API_KEY",
    "PEXELS_API_KEY",
    "YOUTUBE_CLIENT_SECRETS_JSON",
    "YOUTUBE_TOKEN_JSON",
    "YOUTUBE_CLIENT_ID",
    "YOUTUBE_CLIENT_SECRET",
    "YOUTUBE_REFRESH_TOKEN",
    "NOTIFIER_WEBHOOK_URL",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "DISCORD_WEBHOOK_URL",
)


def get_runs_dir() -> Path:
    """Return runtime runs directory (respects SHORTSFACTORY_RUNS_DIR)."""
    override = os.environ.get("SHORTSFACTORY_RUNS_DIR")
    path = Path(override) if override else (REPO_ROOT / "runs")
    if not path.is_absolute():
        path = REPO_ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_state_dir() -> Path:
    """Return tracked persistent state directory (daily_lock.json & topic_history.json)."""
    override = os.environ.get("SHORTSFACTORY_STATE_DIR")
    path = Path(override) if override else (REPO_ROOT / "state")
    if not path.is_absolute():
        path = REPO_ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_run_id(run_id: str) -> str:
    """Prevent path traversal by restricting run IDs to safe characters."""
    if run_id == "_sample_dry_run":
        return run_id
    if not SAFE_ID_RE.match(run_id) or ".." in run_id:
        raise ValueError(f"Invalid run_id '{run_id}'.")
    return run_id


def load_channel_config(path: Path | None = None) -> ChannelConfig:
    """Load and validate config/channel.yaml, apply env overrides, and reject banned models."""
    cfg_path = path or DEFAULT_CHANNEL_YAML
    raw: dict[str, Any] = {}
    if cfg_path.exists():
        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded
    env_cost_mode = os.environ.get("COST_MODE", "").strip().lower()
    if env_cost_mode in ("free", "paid"):
        raw.setdefault("channel", {})
        if isinstance(raw["channel"], dict):
            raw["channel"]["cost_mode"] = env_cost_mode
            if env_cost_mode == "free":
                raw["channel"]["daily_budget_usd"] = 0.0
    env_strict_anim = os.environ.get("STRICT_GENUINE_ANIMATION", "").strip().lower()
    if env_strict_anim in ("1", "true", "yes", "0", "false", "no"):
        raw.setdefault("animation", {})
        if isinstance(raw["animation"], dict):
            raw["animation"]["strict_genuine_animation"] = env_strict_anim in ("1", "true", "yes")
    cfg = ChannelConfig.model_validate(raw)
    cfg.assert_no_banned_models()
    return cfg


def load_character_bible(path: Path | None = None) -> CharacterBible:
    """Load and validate config/character_bible.json."""
    bible_path = path or DEFAULT_CHARACTER_BIBLE
    data = json.loads(bible_path.read_text(encoding="utf-8"))
    return CharacterBible.model_validate(data)


def save_character_bible(bible: CharacterBible, path: Path | None = None) -> Path:
    """Persist updated Character & Style Bible JSON."""
    bible_path = path or DEFAULT_CHARACTER_BIBLE
    bible_path.write_text(
        json.dumps(bible.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return bible_path


def redact_secrets(text: str) -> str:
    """Mask any known secret values present in environment variables."""
    if not text:
        return text
    sanitized = text
    for name in SECRET_ENV_VARS:
        val = os.environ.get(name)
        if val and len(val) >= 6:
            sanitized = sanitized.replace(val, f"[REDACTED:{name}]")
    return sanitized


def env_presence_summary() -> dict[str, bool]:
    """Return boolean presence map for expected env vars (never values)."""
    return {name: bool(os.environ.get(name, "").strip()) for name in SECRET_ENV_VARS}


def has_youtube_oauth_env() -> bool:
    """True if enough OAuth credentials exist in env vars for YouTube upload."""
    if os.environ.get("YOUTUBE_TOKEN_JSON", "").strip():
        return True
    return all(
        os.environ.get(k, "").strip()
        for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
    )
