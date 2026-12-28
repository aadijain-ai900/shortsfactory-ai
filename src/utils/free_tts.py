"""Free zero-cost Hindi/English voiceover synthesis using edge-tts with gTTS fallback."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from src.schemas.artifacts import FreeMediaSettings
from src.utils.ffmpeg_helpers import run_ffmpeg


async def _list_edge_voices_async() -> list[dict[str, Any]]:
    import edge_tts

    voices = await edge_tts.list_voices()
    return list(voices)


def select_edge_tts_voice(
    locale: str = "hi-IN",
    preferred_voices: list[str] | None = None,
    available_voices: list[dict[str, Any]] | None = None,
) -> str:
    """Dynamically pick a working edge-tts voice for the locale (never blindly hardcode)."""
    preferred = preferred_voices or ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"]
    voices = available_voices if available_voices is not None else asyncio.run(_list_edge_voices_async())
    locale_l = locale.lower()

    matching = [
        v for v in voices
        if str(v.get("Locale", "")).lower() == locale_l
        or str(v.get("ShortName", "")).lower().startswith(locale_l)
    ]
    matching_names = [str(v.get("ShortName", "")) for v in matching if v.get("ShortName")]
    matching_map = {n.lower(): n for n in matching_names}

    for pref in preferred:
        if pref.lower() in matching_map:
            return matching_map[pref.lower()]
    if matching_names:
        return matching_names[0]

    # Language-prefix fallback (e.g., "hi" matches any Hindi voice)
    lang_prefix = locale_l.split("-")[0]
    for v in voices:
        short = str(v.get("ShortName", ""))
        if short.lower().startswith(f"{lang_prefix}-"):
            return short

    raise RuntimeError(f"No edge-tts voices found for locale '{locale}'.")


async def _save_edge_tts_async(
    text: str,
    voice: str,
    output_mp3: Path,
    rate: str = "-8%",
    pitch: str = "-4Hz",
) -> Path:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(output_mp3))
    return output_mp3


def _convert_audio_to_wav(input_audio: Path, output_wav: Path, sample_rate: int = 48000) -> Path:
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_audio),
            "-ar",
            str(sample_rate),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        timeout=60,
    )
    return output_wav


def _synthesize_gtts(text: str, lang: str, output_mp3: Path) -> Path:
    from gtts import gTTS

    gtts_lang = "en" if lang == "en" else "hi"
    tts = gTTS(text=text, lang=gtts_lang, slow=False)
    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    tts.save(str(output_mp3))
    return output_mp3


def synthesize_free_voiceover(
    *,
    text: str,
    output_wav: Path,
    language: str,
    settings: FreeMediaSettings,
    sample_rate: int = 48000,
) -> dict[str, Any]:
    """Generate zero-cost narration WAV via edge-tts (dynamic voice lookup) with gTTS fallback."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty voiceover text.")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = output_wav.with_suffix(".tmp.mp3")
    locale = "en-IN" if language == "en" else settings.edge_tts_locale
    preferred = (
        ["en-IN-PrabhatNeural", "en-IN-NeerjaNeural"]
        if language == "en"
        else list(settings.edge_tts_preferred_voices)
    )

    if settings.tts_provider == "edge_tts":
        try:
            voice = select_edge_tts_voice(locale=locale, preferred_voices=preferred)
            asyncio.run(
                _save_edge_tts_async(
                    text=clean_text,
                    voice=voice,
                    output_mp3=tmp_mp3,
                    rate=settings.edge_tts_rate,
                    pitch=settings.edge_tts_pitch,
                )
            )
            if tmp_mp3.exists() and tmp_mp3.stat().st_size > 0:
                _convert_audio_to_wav(tmp_mp3, output_wav, sample_rate=sample_rate)
                tmp_mp3.unlink(missing_ok=True)
                return {
                    "provider": "edge_tts",
                    "voice": voice,
                    "fallback_used": False,
                    "output_wav": str(output_wav),
                    "cost_usd": 0.0,
                }
        except Exception as exc:
            edge_err = f"{type(exc).__name__}: {exc}"
        else:
            edge_err = "edge-tts produced empty audio file"
    else:
        edge_err = "edge-tts skipped by config"

    # Graceful free fallback: gTTS
    _synthesize_gtts(clean_text, lang=language, output_mp3=tmp_mp3)
    _convert_audio_to_wav(tmp_mp3, output_wav, sample_rate=sample_rate)
    tmp_mp3.unlink(missing_ok=True)
    return {
        "provider": "gtts",
        "voice": "gTTS-" + ("en" if language == "en" else "hi"),
        "fallback_used": True,
        "edge_tts_error": edge_err,
        "output_wav": str(output_wav),
        "cost_usd": 0.0,
    }
