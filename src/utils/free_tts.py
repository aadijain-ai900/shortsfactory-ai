"""Free zero-cost Hindi/English voiceover synthesis using edge-tts (multi-voice per-scene),
retries, optional gTTS fallback, and 12 fps RMS mouth-openness lip-sync envelope extraction.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from src.schemas.artifacts import FreeMediaSettings
from src.utils.ffmpeg_helpers import probe_media, run_ffmpeg

logger = logging.getLogger(__name__)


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
    emotion: str = "",
) -> tuple[list[str], str, str]:
    """Return (preferred_voices, rate, pitch) for a scene speaker role & emotion."""
    role = (speaker or "narrator").strip().lower()
    profile = settings.speaker_profiles.get(role) or settings.speaker_profiles.get("narrator") or {}
    if language == "en":
        if role in ("female_lead", "character_a"):
            preferred = ["en-IN-NeerjaNeural", "en-IN-PrabhatNeural"]
        else:
            preferred = ["en-IN-PrabhatNeural", "en-IN-NeerjaNeural"]
    else:
        preferred = list(profile.get("preferred_voices") or settings.edge_tts_preferred_voices)

    is_panic = any(tok in (emotion or "").lower() for tok in ("panic", "scream", "terror", "fear"))
    if is_panic and profile.get("panic_rate"):
        rate = str(profile["panic_rate"])
        pitch = str(profile.get("panic_pitch") or profile.get("pitch") or settings.edge_tts_pitch)
    else:
        rate = str(profile.get("rate") or settings.edge_tts_rate)
        pitch = str(profile.get("pitch") or settings.edge_tts_pitch)
    return preferred, rate, pitch


async def _save_edge_tts_async(
    text: str,
    voice: str,
    output_mp3: Path,
    rate: str = "-2%",
    pitch: str = "-3Hz",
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
    cmd = ["ffmpeg", "-y", "-i", str(input_audio)]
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


def extract_lipsync_envelope(
    wav_path: Path,
    *,
    fps: int = 12,
    output_json: Path | None = None,
) -> list[float]:
    """Compute normalized RMS mouth-openness envelope [0.0..1.0] per frame at `fps`."""
    with wave.open(str(wav_path), "rb") as wf:
        sample_rate = wf.getframerate()
        n_channels = wf.getnchannels()
        samp_width = wf.getsampwidth()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if samp_width == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif samp_width == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0

    if n_channels > 1 and data.size:
        data = data.reshape(-1, n_channels).mean(axis=1)

    if data.size == 0 or sample_rate <= 0:
        env = [0.0]
    else:
        hop = max(int(round(sample_rate / float(fps))), 1)
        rms_vals: list[float] = []
        for start in range(0, data.size, hop):
            chunk = data[start : start + hop]
            if chunk.size == 0:
                continue
            rms = float(np.sqrt(np.mean(chunk * chunk)))
            rms_vals.append(rms)
        if not rms_vals:
            env = [0.0]
        else:
            arr = np.asarray(rms_vals, dtype=np.float32)
            # Robust normalization against 96th percentile so isolated pops don't crush lip-sync
            ref = float(np.percentile(arr, 96)) if arr.size >= 4 else float(np.max(arr))
            if ref < 1e-4:
                env = [0.0] * len(rms_vals)
            else:
                norm = np.clip((arr - ref * 0.06) / (ref * 0.94), 0.0, 1.0)
                # Subtle 3-tap temporal smoothing so mouth doesn't strobe violently
                if norm.size >= 3:
                    kernel = np.array([0.2, 0.6, 0.2], dtype=np.float32)
                    norm = np.convolve(norm, kernel, mode="same")
                env = [round(float(v), 3) for v in norm]

    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "wav_path": str(wav_path),
            "fps": fps,
            "frames": len(env),
            "values": env,
        }
        output_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return env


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
    emotion: str = "",
    pad_sec: float = 0.0,
    available_voices: list[dict[str, Any]] | None = None,
    strict_edge: bool = False,
) -> dict[str, Any]:
    """Generate zero-cost narration WAV via edge-tts (with retries + speaker profile) and optional gTTS fallback."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty voiceover text.")

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = output_wav.with_suffix(".tmp.mp3")
    locale = "en-IN" if language == "en" else settings.edge_tts_locale
    preferred, rate, pitch = resolve_speaker_profile(speaker, language, settings, emotion=emotion)
    max_attempts = max(int(settings.tts_max_attempts), 1)
    edge_err = ""

    if settings.tts_provider == "edge_tts":
        for attempt in range(1, max_attempts + 1):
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
                        "emotion": emotion,
                        "rate": rate,
                        "pitch": pitch,
                        "attempts": attempt,
                        "fallback_used": False,
                        "output_wav": str(output_wav),
                        "cost_usd": 0.0,
                    }
                edge_err = "edge-tts produced empty audio file"
            except Exception as exc:
                edge_err = f"{type(exc).__name__}: {exc}"
            if attempt < max_attempts:
                logger.warning(
                    "edge-tts attempt %d/%d failed for speaker=%s (%s); retrying...",
                    attempt, max_attempts, speaker, edge_err[:180],
                )
                time.sleep(1.5 * attempt)
    else:
        edge_err = "edge-tts skipped by config"

    if strict_edge or settings.tts_strict_edge_in_live:
        raise RuntimeError(
            f"edge-tts failed after {max_attempts} attempt(s) for speaker='{speaker}' "
            f"(strict_edge enabled, refusing silent gTTS fallback): {edge_err}"
        )

    logger.warning(
        "LOUD WARNING: edge-tts failed (%s); falling back to gTTS for speaker='%s'. "
        "Voice expressiveness will be degraded.",
        edge_err[:200],
        speaker,
    )
    _synthesize_gtts(clean_text, lang=language, output_mp3=tmp_mp3)
    _convert_audio_to_wav(tmp_mp3, output_wav, sample_rate=sample_rate, pad_sec=pad_sec)
    tmp_mp3.unlink(missing_ok=True)
    return {
        "provider": "gtts",
        "voice": "gTTS-" + ("en" if language == "en" else "hi"),
        "speaker": speaker,
        "emotion": emotion,
        "rate": "default",
        "pitch": "default",
        "attempts": max_attempts,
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
    lipsync_fps: int = 12,
    strict_edge: bool = False,
) -> dict[str, Any]:
    """Audio-first per-scene synthesis with multi-voice speaker mapping, breathing pauses,
    and 12 fps RMS mouth-openness lip-sync envelope JSON per scene.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    available_voices: list[dict[str, Any]] | None = None
    if settings.tts_provider == "edge_tts":
        try:
            available_voices = asyncio.run(_list_edge_voices_async())
        except Exception:
            available_voices = None

    pause = float(settings.scene_pause_sec)
    scene_wavs: list[Path] = []
    scene_durations: dict[int, float] = {}
    scene_envelopes: dict[int, str] = {}
    segments_meta: list[dict[str, Any]] = []
    voices_used: list[str] = []
    any_fallback = False

    for idx, scene in enumerate(scenes):
        sid = int(scene["scene_id"])
        text = str(scene["text"]).strip()
        speaker = str(scene.get("speaker") or "narrator")
        emotion = str(scene.get("emotion") or "")
        pad = pause if idx < len(scenes) - 1 else min(pause, 0.20)
        scene_wav = output_dir / f"scene_{sid:02d}_vo.wav"
        env_json = output_dir / f"scene_{sid:02d}_lipsync.json"
        meta = synthesize_free_voiceover(
            text=text,
            output_wav=scene_wav,
            language=language,
            settings=settings,
            sample_rate=sample_rate,
            speaker=speaker,
            emotion=emotion,
            pad_sec=pad,
            available_voices=available_voices,
            strict_edge=strict_edge,
        )
        dur = round(float(probe_media(scene_wav)["duration_sec"]), 3)
        extract_lipsync_envelope(scene_wav, fps=lipsync_fps, output_json=env_json)
        scene_wavs.append(scene_wav)
        scene_durations[sid] = dur
        scene_envelopes[sid] = str(env_json)
        meta["scene_id"] = sid
        meta["duration_sec"] = dur
        meta["lipsync_json"] = str(env_json)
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
        "scene_envelopes": scene_envelopes,
        "segments_meta": segments_meta,
        "cost_usd": 0.0,
    }
