"""Thin google-genai (2026 SDK) wrapper loading model IDs strictly from config/channel.yaml.

In cost_mode == "free" (default):
- Hard-blocks gemini-omni-*, gemini-nano-banana-*, gemini-3.8-flash-tts*, and any other paid model.
- Only allows free-tier text generation (e.g., gemini-3.8-flash) via GEMINI_API_KEY.
- Handles HTTP 429 free-tier rate limits with brief retry/backoff then graceful halt
  (never falls back to any paid endpoint).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.schemas.artifacts import ChannelConfig
from src.utils.cost_estimator import (
    estimate_image_cost,
    estimate_text_cost,
    estimate_tts_cost,
    estimate_video_cost,
)
from src.utils.quota_tracker import is_http_429_error


class MissingCredentialError(RuntimeError):
    """Raised when a live Gemini call lacks GEMINI_API_KEY in environment variables."""


class GeminiFreeTierRateLimitError(RuntimeError):
    """Raised when Google AI Studio free-tier Gemini Flash returns HTTP 429 after brief retries."""


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else cleaned


def _is_rate_limit_error(exc: Exception) -> bool:
    if is_http_429_error(exc):
        return True
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg


class GeminiClientWrapper:
    """Wrapper around google-genai SDK enforcing active 2026 models and ₹0 free-mode guards."""

    def __init__(self, config: ChannelConfig) -> None:
        self.config = config
        self.config.assert_no_banned_models()
        self.api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise MissingCredentialError(
                "GEMINI_API_KEY environment variable is missing. Configure a free-tier "
                "Google AI Studio key in Antigravity Project Settings > Environment or "
                "GitHub Actions Secrets, or run with --mock."
            )
        return self.api_key

    def _make_client(self, api_version: str | None = None) -> Any:
        from google import genai
        from google.genai import types

        key = self._require_key()
        # Disable hidden SDK retries (default 5 attempts, up to 60s delay each) so our
        # explicit bounded retry/backoff policy owns timing and fails fast on 429/schema errors.
        http_opts_kwargs: dict[str, Any] = {
            "timeout": 60_000,
            "retry_options": types.HttpRetryOptions(attempts=1),
        }
        if api_version:
            http_opts_kwargs["api_version"] = api_version
        return genai.Client(
            api_key=key,
            http_options=types.HttpOptions(**http_opts_kwargs),
        )

    def generate_json(
        self,
        prompt: str,
        *,
        response_schema: dict[str, Any] | type | None = None,
        client_override: Any | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> tuple[dict[str, Any], float]:
        """Generate structured JSON using config.models.text_model.

        In free mode, refuses paid-only text models and handles HTTP 429 with brief
        retry/backoff before halting cleanly (never falls back to paid endpoints).
        """
        self.config.assert_model_allowed_for_cost_mode(
            self.config.models.text_model,
            purpose="text_json_generation",
        )
        from google.genai import types

        client = client_override or self._make_client()
        max_429_retries = max(self.config.retries.free_tier_429_max_attempts, 1)
        base_delay = float(self.config.retries.free_tier_429_base_delay_sec)

        cfg_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "temperature": 0.6,
        }
        if response_schema is not None:
            cfg_kwargs["response_schema"] = response_schema
        gen_config = types.GenerateContentConfig(**cfg_kwargs)

        response = None
        for attempt in range(1, max_429_retries + 1):
            try:
                response = client.models.generate_content(
                    model=self.config.models.text_model,
                    contents=prompt,
                    config=gen_config,
                )
                break
            except Exception as exc:
                if _is_rate_limit_error(exc):
                    if attempt < max_429_retries:
                        sleep_fn(base_delay * (2 ** (attempt - 1)))
                        continue
                    raise GeminiFreeTierRateLimitError(
                        f"Gemini free-tier rate limit (HTTP 429) on '{self.config.models.text_model}' "
                        f"after {attempt} attempt(s). Halting cleanly — refusing any paid fallback."
                    ) from exc
                raise

        raw_text = (getattr(response, "text", None) or "{}")
        parsed = json.loads(_strip_json_fences(raw_text))
        cost = (
            0.0
            if self.config.is_free_mode
            else estimate_text_cost(len(prompt), len(raw_text), self.config.pricing, mock=False)
        )
        return parsed, cost

    def generate_tts_audio(
        self,
        segments: list[dict[str, str]],
        output_path: Path,
    ) -> tuple[Path, list[dict[str, Any]], float]:
        """Synthesize voiceover with gemini-3.8-flash-tts (PAID ONLY — blocked in free mode)."""
        self.config.assert_model_allowed_for_cost_mode(
            self.config.models.tts_model,
            purpose="paid_gemini_tts",
        )
        from google.genai import types

        client = self._make_client(api_version=self.config.models.tts_api_version)
        parts = []
        metadata_log: list[dict[str, Any]] = []
        total_chars = 0

        for seg in segments:
            spoken_text = seg["text"].strip()
            style_dir = seg.get("style", "clear tense narration").strip()
            speaker_name = seg.get("speaker") or None
            meta_kwargs: dict[str, Any] = {"style": style_dir}
            if speaker_name:
                meta_kwargs["speaker"] = speaker_name
            parts.append(
                types.Part(
                    text=spoken_text,
                    speech_metadata=types.SpeechMetadata(**meta_kwargs),
                )
            )
            metadata_log.append(
                {"text_len": len(spoken_text), "speech_metadata": meta_kwargs}
            )
            total_chars += len(spoken_text)

        response = client.models.generate_content(
            model=self.config.models.tts_model,
            contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name=self.config.models.tts_voice
                        )
                    )
                ),
            ),
        )

        audio_bytes = self._extract_inline_bytes(response, mime_prefix="audio/")
        if not audio_bytes:
            raise RuntimeError("TTS response did not contain audio payload.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(audio_bytes)
        cost = estimate_tts_cost(total_chars, self.config.pricing, mock=False)
        return output_path, metadata_log, cost

    def generate_video_clip(
        self,
        prompt: str,
        duration_sec: int,
        output_path: Path,
        aspect_ratio: str = "9:16",
        reference_image_path: Path | None = None,
    ) -> tuple[Path, float]:
        """Generate a vertical 9:16 clip via gemini-omni-1.2-flash (PAID ONLY — blocked in free mode)."""
        self.config.assert_model_allowed_for_cost_mode(
            self.config.models.video_model,
            purpose="paid_gemini_video_generation",
        )
        client = self._make_client(api_version="v1beta")
        inputs: Any
        if reference_image_path and reference_image_path.exists():
            ref_b64 = base64.b64encode(reference_image_path.read_bytes()).decode("ascii")
            inputs = [
                {"type": "text", "text": f"{prompt}\nTarget aspect ratio: {aspect_ratio}. Duration: {duration_sec}s."},
                {"type": "image", "mime_type": "image/png", "data": ref_b64},
            ]
        else:
            inputs = f"{prompt}\nTarget aspect ratio: {aspect_ratio}. Duration: {duration_sec}s."

        interaction = client.interactions.create(
            model=self.config.models.video_model,
            input=inputs,
            generation_config={"aspect_ratio": aspect_ratio, "duration_seconds": duration_sec},
        )
        video_bytes = self._extract_interaction_media(interaction, media_type="video")
        if not video_bytes:
            raise RuntimeError(
                f"Video generation via {self.config.models.video_model} returned no video bytes."
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(video_bytes)
        cost = estimate_video_cost(float(duration_sec), self.config.pricing, mock=False)
        return output_path, cost

    def generate_image(
        self,
        prompt: str,
        output_path: Path,
        aspect_ratio: str = "9:16",
    ) -> tuple[Path, float]:
        """Generate an image via gemini-nano-banana-2.1 (PAID ONLY — blocked in free mode)."""
        self.config.assert_model_allowed_for_cost_mode(
            self.config.models.image_model,
            purpose="paid_gemini_image_generation",
        )
        client = self._make_client(api_version="v1beta")
        interaction = client.interactions.create(
            model=self.config.models.image_model,
            input=f"{prompt}\nAspect ratio: {aspect_ratio}.",
        )
        img_bytes = self._extract_interaction_media(interaction, media_type="image")
        if not img_bytes:
            raise RuntimeError(
                f"Image generation via {self.config.models.image_model} returned no image bytes."
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(img_bytes)
        cost = estimate_image_cost(1, self.config.pricing, mock=False)
        return output_path, cost

    @staticmethod
    def _extract_inline_bytes(response: Any, mime_prefix: str) -> bytes | None:
        candidates = getattr(response, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            parts = getattr(content, "parts", None) or []
            for part in parts:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "mime_type", "").startswith(mime_prefix):
                    data = getattr(inline, "data", None)
                    if isinstance(data, bytes):
                        return data
                    if isinstance(data, str):
                        return base64.b64decode(data)
        return None

    @staticmethod
    def _extract_interaction_media(interaction: Any, media_type: str) -> bytes | None:
        outputs = getattr(interaction, "outputs", None) or []
        for item in outputs:
            itype = getattr(item, "type", None) or (item.get("type") if isinstance(item, dict) else None)
            data = getattr(item, "data", None) or (item.get("data") if isinstance(item, dict) else None)
            if itype == media_type and data:
                return data if isinstance(data, bytes) else base64.b64decode(data)
        return None
