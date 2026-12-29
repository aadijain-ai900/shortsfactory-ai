"""Free zero-cost Hindi/English voiceover synthesis using edge-tts (multi-voice per-scene) with gTTS fallback."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from src.schemas.artifacts import FreeMediaSettings
from src.utils.ffmpeg_helpers import probe_media, run_ffmpeg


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


def resolve_speaker_profile(
    speaker: str,
    language: str,
    settings: FreeMediaSettings,
) -> tuple[list[str], str, str]:
    """Return (preferred_voices, rate, pitch) for a scene speaker role."""
    role = (speaker or "narrator").strip().lower()
    profile = settings.speaker_profiles.get(role) or settings.speaker_profiles.get("narrator") or {}
    if language == "en":
        if role == "character_a":
            preferred = ["en-IN-NeerjaNeural", "en-IN-PrabhatNeural"]
        else:
            preferred = ["en-IN-PrabhatNeural", "en-IN-NeerjaNeural"]
    else:
        preferred = list(profile.get("preferred_voices") or settings.edge_tts_preferred_voices)
    rate = str(profile.get("rate") or settings.edge_tts_rate)
    pitch = str(profile.get("pitch") or settings.edge_tts_pitch)
    return preferred, rate, pitch


async def _save_edge_tts_async(
    text: str,
    voice: str,
    output_mp3: Path,
    rate: str = "-4%",
    pitch: str = "-6Hz",
) -> Path:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(output_mp3))
    return output_mp3


def _convert_audio_to_wav(
    input_audio: Path,
    output_wav: Path,
    sample_rate: int = 48000,
    pad_sec: float = 0.0,
) -> Path:
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_audio),
    ]
    if pad_sec > 0.0:
        cmd.extend(["-af", f"apad=pad_dur={pad_sec:.3f}"])
    cmd.extend([
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "-c:a",
        "pcm_s16le",
        str(output_wav),
    ])
    run_ffmpeg(cmd, timeout=60)
    return output_wav


def _synthesize_gtts(text: str, lang: str, output_mp3: Path) -> Path:
    from gtts import gTTS

    gtts_lang = "en" if lang == "en" else "hi"
    tts = gTTS(text=text, lang=gtts_lang, slow=False)
    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    tts.save(str(output_mp3))
    return output_mp3


def find_manual_voiceover(custom_audio_dir: Path | None) -> Path | None:
    """Locate optional manual voiceover override in assets/audio/ (voiceover.wav or .mp3)."""
    if custom_audio_dir is None or not custom_audio_dir.exists() or not custom_audio_dir.is_dir():
        return None
    for name in ("voiceover.wav", "voiceover.mp3", "voiceover.m4a"):
        candidate = custom_audio_dir / name
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def convert_manual_voiceover(
    source_path: Path,
    output_wav: Path,
    sample_rate: int = 48000,
) -> float:
    """Convert custom voiceover file to 48 kHz mono PCM WAV and return exact duration in seconds."""
    _convert_audio_to_wav(source_path, output_wav, sample_rate=sample_rate, pad_sec=0.0)
    return float(probe_media(output_wav)["duration_sec"])


def allocate_durations_by_word_count(
    scenes: list[Any],
    total_duration_sec: float,
) -> dict[int, float]:
    """Proportionally split a manual voiceover's exact duration across scenes by spoken word count."""
    if not scenes:
        return {}
    weights = [max(len(str(getattr(s, "voiceover_text", "")).split()), 1) for s in scenes]
    total_w = float(sum(weights))
    durations: dict[int, float] = {}
    running = 0.0
    for idx, (scene, w) in enumerate(zip(scenes, weights)):
        sid = int(scene.scene_id)
        if idx == len(scenes) - 1:
            dur = max(round(total_duration_sec - running, 3), 0.5)
        else:
            dur = max(round(total_duration_sec * (w / total_w), 3), 0.5)
        durations[sid] = dur
        running += dur
    return durations


def synthesize_free_voiceover(
    *,
    text: str,
    output_wav: Path,
    language: str,
    settings: FreeMediaSettings,
    sample_rate: int = 48000,
    speaker: str = "narrator",
    pad_sec: float = 0.0,
    available_voices: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate zero-cost narration WAV via edge-tts (speaker profile + dynamic lookup) with gTTS fallback."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty voiceover text.")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = output_wav.with_suffix(".tmp.mp3")
    locale = "en-IN" if language == "en" else settings.edge_tts_locale
    preferred, rate, pitch = resolve_speaker_profile(speaker, language, settings)

    if settings.tts_provider == "edge_tts":
        try:
            voice = select_edge_tts_voice(
                locale=locale,
                preferred_voices=preferred,
                available_voices=available_voices,
            )
            asyncio.run(
                _save_edge_tts_async(
                    text=clean_text,
                    voice=voice,
                    output_mp3=tmp_mp3,
                    rate=rate,
                    pitch=pitch,
                )
            )
            if tmp_mp3.exists() and tmp_mp3.stat().st_size > 0:
                _convert_audio_to_wav(tmp_mp3, output_wav, sample_rate=sample_rate, pad_sec=pad_sec)
                tmp_mp3.unlink(missing_ok=True)
                return {
                    "provider": "edge_tts",
                    "voice": voice,
                    "speaker": speaker,
                    "rate": rate,
                    "pitch": pitch,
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
    _convert_audio_to_wav(tmp_mp3, output_wav, sample_rate=sample_rate, pad_sec=pad_sec)
    tmp_mp3.unlink(missing_ok=True)
    return {
        "provider": "gtts",
        "voice": "gTTS-" + ("en" if language == "en" else "hi"),
        "speaker": speaker,
        "rate": "default",
        "pitch": "default",
        "fallback_used": True,
        "edge_tts_error": edge_err,
        "output_wav": str(output_wav),
        "cost_usd": 0.0,
    }


def concat_wavs(wav_paths: list[Path], output_wav: Path, sample_rate: int = 48000) -> Path:
    """Concatenate ordered PCM WAV files losslessly into a single master narration WAV."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    list_file = output_wav.parent / "vo_concat.txt"
    list_file.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in wav_paths) + "\n",
        encoding="utf-8",
    )
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-ar",
            str(sample_rate),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        timeout=90,
    )
    return output_wav


def synthesize_free_voiceover_scenes(
    *,
    scenes: list[dict[str, Any]],
    output_dir: Path,
    master_wav: Path,
    language: str,
    settings: FreeMediaSettings,
    sample_rate: int = 48000,
) -> dict[str, Any]:
    """Audio-first per-scene synthesis with multi-voice speaker mapping and breathing pauses.

    Synthesizes each scene separately, pads `settings.scene_pause_sec`, measures each scene
    WAV via ffprobe, and concatenates them into `master_wav`. Never warps or trims speech.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    # Fetch available edge-tts voices ONCE per run (avoids redundant network calls)
    available_voices: list[dict[str, Any]] | None = None
    if settings.tts_provider == "edge_tts":
        try:
            available_voices = asyncio.run(_list_edge_voices_async())
        except Exception:
            available_voices = None

    pause = float(settings.scene_pause_sec)
    scene_wavs: list[Path] = []
    scene_durations: dict[int, float] = {}
    segments_meta: list[dict[str, Any]] = []
    voices_used: list[str] = []
    any_fallback = False

    for idx, scene in enumerate(scenes):
        sid = int(scene["scene_id"])
        text = str(scene["text"]).strip()
        speaker = str(scene.get("speaker") or "narrator")
        # Small breathing pause after every scene except optionally still kept tiny on last
        pad = pause if idx < len(scenes) - 1 else min(pause, 0.25)
        scene_wav = output_dir / f"scene_{sid:02d}_vo.wav"
        meta = synthesize_free_voiceover(
            text=text,
            output_wav=scene_wav,
            language=language,
            settings=settings,
            sample_rate=sample_rate,
            speaker=speaker,
            pad_sec=pad,
            available_voices=available_voices,
        )
        dur = round(float(probe_media(scene_wav)["duration_sec"]), 3)
        scene_wavs.append(scene_wav)
        scene_durations[sid] = dur
        meta["scene_id"] = sid
        meta["duration_sec"] = dur
        segments_meta.append(meta)
        voices_used.append(f"{meta['provider']}:{meta['voice']}")
        if meta.get("fallback_used"):
            any_fallback = True

    concat_wavs(scene_wavs, master_wav, sample_rate=sample_rate)
    master_dur = round(float(probe_media(master_wav)["duration_sec"]), 3)
    return {
        "provider": "edge_tts" if not any_fallback else "edge_tts+gtts",
        "voices_used": list(dict.fromkeys(voices_used)),
        "fallback_used": any_fallback,
        "output_wav": str(master_wav),
        "voiceover_duration_sec": master_dur,
        "scene_wavs": [str(p) for p in scene_wavs],
        "scene_durations_sec": scene_durations,
        "segments_meta": segments_meta,
        "cost_usd": 0.0,
    }
