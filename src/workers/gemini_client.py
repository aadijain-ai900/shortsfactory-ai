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
import logging
import os
import random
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

logger = logging.getLogger(__name__)


class MissingCredentialError(RuntimeError):
    """Raised when a live Gemini call lacks GEMINI_API_KEY in environment variables."""


class GeminiFreeTierRateLimitError(RuntimeError):
    """Raised when Google AI Studio free-tier Gemini Flash returns HTTP 429 after brief retries."""


class GeminiTransientError(RuntimeError):
    """Raised when Gemini API returns transient 504/503/500 errors across all bounded retries."""


def _strip_json_fences(text: str) -> str:
    cleaned = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else cleaned


def _error_status_code(exc: Exception) -> int | None:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code
    resp = getattr(exc, "resp", None)
    status = getattr(resp, "status", None)
    if status is not None:
        try:
            return int(status)
        except (TypeError, ValueError):
            pass
    return None


def _is_rate_limit_error(exc: Exception) -> bool:
    if is_http_429_error(exc):
        return True
    if _error_status_code(exc) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg


def _is_transient_gemini_error(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    code = _error_status_code(exc)
    if code in (500, 502, 503, 504):
        return True
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "504",
            "deadline_exceeded",
            "deadline expired",
            "503",
            "unavailable",
            "502",
            "500",
            "internal",
            "timed out",
            "timeout",
            "connection reset",
        )
    )


def _is_deadline_or_schema_error(exc: Exception) -> bool:
    code = _error_status_code(exc)
    msg = str(exc).lower()
    if code == 504 or "deadline_exceeded" in msg or "deadline expired" in msg:
        return True
    if code == 400 and ("schema" in msg or "invalid_argument" in msg or "thinking" in msg):
        return True
    return False


def _is_thinking_unsupported_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return _error_status_code(exc) == 400 and "thinking" in msg


class GeminiClientWrapper:
    """Wrapper around google-genai SDK enforcing active 2026 models and ₹0 free-mode guards."""

    def __init__(self, config: ChannelConfig) -> None:
        self.config = config
        self.config.assert_no_banned_models()
        self.api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self.last_model_used: str | None = None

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
        # explicit bounded retry/backoff policy owns timing and fails fast.
        http_opts_kwargs: dict[str, Any] = {
            "timeout": int(self.config.models.text_timeout_ms),
            "retry_options": types.HttpRetryOptions(attempts=1),
        }
        if api_version:
            http_opts_kwargs["api_version"] = api_version
        return genai.Client(
            api_key=key,
            http_options=types.HttpOptions(**http_opts_kwargs),
        )

    def _compute_retry_delay(
        self,
        attempt: int,
        *,
        is_rate_limit: bool,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ) -> float:
        delays = list(self.config.retries.gemini_retry_delays_sec or [5.0, 15.0])
        if is_rate_limit and not self.config.retries.gemini_retry_delays_sec:
            base = float(self.config.retries.free_tier_429_base_delay_sec)
            raw_delay = base * (2 ** (attempt - 1))
        elif attempt - 1 < len(delays):
            raw_delay = float(delays[attempt - 1])
        else:
            raw_delay = float(delays[-1]) * (2 ** (attempt - len(delays)))
        jitter_max = max(float(self.config.retries.gemini_retry_jitter_sec), 0.0)
        jitter = jitter_fn(0.0, jitter_max) if jitter_max > 0 else 0.0
        return round(raw_delay + jitter, 2)

    def _build_gen_config(
        self,
        types_mod: Any,
        *,
        response_schema: dict[str, Any] | type | None,
        use_thinking_budget: bool,
    ) -> Any:
        cfg_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "temperature": 0.6,
        }
        if response_schema is not None:
            cfg_kwargs["response_schema"] = response_schema
        budget = self.config.models.text_thinking_budget
        if use_thinking_budget and budget is not None:
            cfg_kwargs["thinking_config"] = types_mod.ThinkingConfig(thinking_budget=int(budget))
        return types_mod.GenerateContentConfig(**cfg_kwargs)

    def _ordered_text_models(self) -> list[str]:
        """Return deduplicated [text_model, *fallback_text_models]."""
        candidates = [self.config.models.text_model, *self.config.models.fallback_text_models]
        seen: set[str] = set()
        ordered: list[str] = []
        for m in candidates:
            clean = (m or "").strip()
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                ordered.append(clean)
        return ordered

    def generate_json(
        self,
        prompt: str,
        *,
        stage: str = "text_generation",
        response_schema: dict[str, Any] | type | None = None,
        client_override: Any | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ) -> tuple[dict[str, Any], float]:
        """Generate structured JSON across [text_model, *fallback_text_models].

        - Every candidate model is checked by assert_model_allowed_for_cost_mode() BEFORE calling.
        - Avoids slow strict response_schema unless config.models.use_strict_response_schema is True.
        - Minimizes latency with ThinkingConfig(thinking_budget=0) when configured.
        - On 504/503/500/429, performs bounded jittered retries then automatically switches to the
          next free-tier model in fallback_text_models (NEVER falling back to paid endpoints).
        """
        candidate_models = self._ordered_text_models()
        # Validate EVERY primary & fallback model upfront against zero-spend guard
        for cand in candidate_models:
            self.config.assert_model_allowed_for_cost_mode(
                cand,
                purpose=f"{stage}:text_json_generation",
            )

        from google.genai import types

        client = client_override or self._make_client()
        max_attempts = max(int(self.config.retries.gemini_max_attempts), 1)
        effective_schema = response_schema if self.config.models.use_strict_response_schema else None

        response = None
        model_used = candidate_models[0]
        last_exc: Exception | None = None
        saw_rate_limit = False

        for idx, model_name in enumerate(candidate_models):
            model_used = model_name
            active_schema = effective_schema
            use_thinking = self.config.models.text_thinking_budget is not None
            switched_away = False

            for attempt in range(1, max_attempts + 1):
                gen_config = self._build_gen_config(
                    types,
                    response_schema=active_schema,
                    use_thinking_budget=use_thinking,
                )
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=gen_config,
                    )
                    self.last_model_used = model_name
                    break
                except Exception as exc:
                    last_exc = exc
                    rate_limited = _is_rate_limit_error(exc)
                    transient = _is_transient_gemini_error(exc)
                    if rate_limited:
                        saw_rate_limit = True
                    short_err = str(exc).replace("\n", " ")[:300]

                    # Compatibility fallback if a model rejects thinking_budget=0
                    if _is_thinking_unsupported_error(exc) and use_thinking:
                        logger.warning(
                            "[stage=%s model=%s] ThinkingConfig unsupported on attempt %d/%d; retrying without it: %s",
                            stage, model_name, attempt, max_attempts, short_err,
                        )
                        use_thinking = False
                        continue

                    if rate_limited or transient:
                        if active_schema is not None and _is_deadline_or_schema_error(exc):
                            logger.warning(
                                "[stage=%s model=%s] Dropping strict response_schema after attempt %d/%d error; "
                                "falling back to JSON mode + alias normalizer.",
                                stage, model_name, attempt, max_attempts,
                            )
                            active_schema = None

                        if attempt < max_attempts:
                            delay = self._compute_retry_delay(
                                attempt,
                                is_rate_limit=rate_limited,
                                jitter_fn=jitter_fn,
                            )
                            logger.warning(
                                "[stage=%s model=%s] Transient/429 error on attempt %d/%d (%s). "
                                "Retrying in %.2fs (no paid fallback)...",
                                stage, model_name, attempt, max_attempts, short_err, delay,
                            )
                            sleep_fn(delay)
                            continue

                        if idx + 1 < len(candidate_models):
                            next_model = candidate_models[idx + 1]
                            logger.warning(
                                "[stage=%s] %s -> %s (free-tier fallback, no paid endpoints) after %d attempt(s): %s",
                                stage, model_name, next_model, attempt, short_err,
                            )
                            switched_away = True
                            break

                        logger.error(
                            "[stage=%s model=%s] Exhausted %d/%d attempts across all %d free-tier model(s): %s",
                            stage, model_name, attempt, max_attempts, len(candidate_models), short_err,
                        )
                        break

                    # Non-retryable error (e.g., 404 model not found on account) -> try next fallback if available
                    if idx + 1 < len(candidate_models) and _error_status_code(exc) in (404, 400):
                        next_model = candidate_models[idx + 1]
                        logger.warning(
                            "[stage=%s] %s -> %s (free-tier fallback after non-transient %s): %s",
                            stage, model_name, next_model, _error_status_code(exc), short_err,
                        )
                        switched_away = True
                        break

                    logger.error(
                        "[stage=%s model=%s] Non-retryable Gemini error on attempt %d/%d: %s",
                        stage, model_name, attempt, max_attempts, short_err,
                    )
                    raise

            if response is not None:
                break
            if not switched_away and idx + 1 >= len(candidate_models):
                break

        if response is None:
            short_last = str(last_exc).replace("\n", " ")[:300] if last_exc else "unknown error"
            if saw_rate_limit and not _is_transient_gemini_error(last_exc or RuntimeError("")):
                raise GeminiFreeTierRateLimitError(
                    f"[stage={stage} models={candidate_models}] Gemini free-tier rate limit (HTTP 429) "
                    f"across all free-tier fallback models. Halting cleanly — refusing any paid fallback."
                ) from last_exc
            raise GeminiTransientError(
                f"[stage={stage} models={candidate_models}] Gemini transient/429 error across all "
                f"free-tier model(s) (last={model_used}): {short_last}"
            ) from last_exc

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
