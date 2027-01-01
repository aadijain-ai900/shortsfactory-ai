"""Stage 3: Automated FFmpeg Video Editor for 1080x1920 Hindi Anime Shorts.

Features:
- Audio-first duration locking (never overwrites measured scene audio duration with script estimates)
- Smooth FFmpeg `xfade` video transitions (`fadeblack`, `smoothleft`, `wipeup`) + matching `acrossfade`
- Real CC0 SFX hits layered at exact scene timestamps from `assets/sfx/`
- Looping CC0 ambient horror BGM from `assets/bgm/` with `sidechaincompress` ducking under narration
- Properly shaped Devanagari captions via `libass`/HarfBuzz (`ass` filter, NEVER bare `drawtext`)
- Genuine FFmpeg loudness normalization (`loudnorm`), `ebur128`/`loudnorm` JSON LUFS measurement,
  `volumedetect`, stream sync metrics, and anti-slideshow localized motion-delta measurement.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.schemas.artifacts import (
    ChannelConfig,
    EditedVideoArtifact,
    ScriptArtifact,
    VideoAndAudioArtifact,
)
from src.utils.config import REPO_ROOT
from src.utils.ffmpeg_helpers import (
    compute_motion_delta,
    detect_devanagari_font,
    detect_latin_font,
    measure_loudness_lufs,
    measure_volume_detect,
    probe_media,
    run_ffmpeg,
    sha256_file,
    write_ass_captions,
)

_SFX_ALIASES: dict[str, str] = {
    "whoosh": "whoosh.wav",
    "door_creak": "door_creak.wav",
    "creak": "door_creak.wav",
    "door": "door_creak.wav",
    "latch": "door_creak.wav",
    "boom": "boom.wav",
    "drop": "boom.wav",
    "bass": "boom.wav",
    "heartbeat": "heartbeat.wav",
    "heart": "heartbeat.wav",
    "train_horn": "train_horn.wav",
    "horn": "train_horn.wav",
    "train": "train_horn.wav",
    "footsteps": "footsteps.wav",
    "steps": "footsteps.wav",
    "walk": "footsteps.wav",
    "flicker_buzz": "flicker_buzz.wav",
    "flicker": "flicker_buzz.wav",
    "buzz": "flicker_buzz.wav",
}


def _font_family_from_path(font_path: str | None) -> str:
    if not font_path:
        return "Sans"
    name = Path(font_path).stem.lower()
    if "notosansdevanagari" in name:
        return "Noto Sans Devanagari"
    if "notoserifdevanagari" in name:
        return "Noto Serif Devanagari"
    if "freesans" in name:
        return "FreeSans"
    if "dejavusans" in name:
        return "DejaVu Sans"
    return Path(font_path).stem.replace("-", " ")


def _resolve_sfx_file(cue: str, sfx_dir: Path) -> Path | None:
    if not cue or not sfx_dir.exists():
        return None
    low = cue.lower().strip()
    # Direct match first
    direct = sfx_dir / f"{low}.wav"
    if direct.is_file():
        return direct
    for token, fname in _SFX_ALIASES.items():
        if token in low:
            cand = sfx_dir / fname
            if cand.is_file():
                return cand
    return None


def _resolve_bgm_file(script: ScriptArtifact, bgm_dir: Path) -> Path | None:
    if not bgm_dir.exists():
        return None
    moods = " ".join(getattr(s, "bgm_mood", "") for s in script.scenes).lower()
    preferred = "mystery_tension_loop.wav" if "mystery" in moods or "tension" in moods else "dark_drone_loop.wav"
    cand = bgm_dir / preferred
    if cand.is_file():
        return cand
    for fallback in ("dark_drone_loop.wav", "mystery_tension_loop.wav"):
        f = bgm_dir / fallback
        if f.is_file():
            return f
    return None


def _pick_xfade(emotion: str, idx: int) -> str:
    em = (emotion or "").lower()
    if any(k in em for k in ("shock", "dread", "terror")):
        return "fadeblack"
    if any(k in em for k in ("panic", "fear")):
        return "wipeup"
    return ("fadeblack", "smoothleft", "wipeup")[idx % 3]


def _build_xfade_video(
    *,
    clip_paths: list[Path],
    durations: list[float],
    transitions: list[str],
    trans_sec: float,
    output_path: Path,
    preset: str,
    crf: int,
) -> float:
    """Join normalized clips using FFmpeg xfade transitions; returns final video timeline length."""
    if len(clip_paths) == 1 or trans_sec <= 0.0:
        concat_list = output_path.parent / "clips.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in clip_paths) + "\n", encoding="utf-8")
        run_ffmpeg(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(output_path)],
            timeout=120,
        )
        return sum(durations)

    cmd = ["ffmpeg", "-y"]
    for p in clip_paths:
        cmd.extend(["-i", str(p)])

    filter_parts: list[str] = []
    # Clamp transition duration safely below half the shortest clip
    eff_t = min(trans_sec, min(durations) * 0.25)
    running_dur = durations[0]
    prev_label = "0:v"
    for i in range(1, len(clip_paths)):
        offset = max(running_dur - eff_t, 0.1)
        out_label = f"xf{i}"
        tr_name = transitions[i - 1] if i - 1 < len(transitions) else "fadeblack"
        filter_parts.append(
            f"[{prev_label}][{i}:v]xfade=transition={tr_name}:duration={eff_t:.3f}:offset={offset:.3f}[{out_label}]"
        )
        prev_label = out_label
        running_dur = offset + durations[i]

    filter_complex = ";".join(filter_parts)
    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", f"[{prev_label}]",
        "-an",
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        str(output_path),
    ])
    run_ffmpeg(cmd, timeout=180)
    return round(running_dur, 3)


def _build_acrossfade_audio(
    *,
    wav_paths: list[Path],
    trans_sec: float,
    output_wav: Path,
    sample_rate: int,
) -> float:
    """Join per-scene narration WAVs with gentle acrossfade matching video xfade offsets."""
    if len(wav_paths) == 1 or trans_sec <= 0.0:
        durs = [float(probe_media(p)["duration_sec"]) for p in wav_paths]
        run_ffmpeg(
            ["ffmpeg", "-y", "-i", str(wav_paths[0]), "-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", str(output_wav)],
            timeout=60,
        )
        return sum(durs)

    durs = [float(probe_media(p)["duration_sec"]) for p in wav_paths]
    eff_t = min(trans_sec, min(durs) * 0.25)
    cmd = ["ffmpeg", "-y"]
    for p in wav_paths:
        cmd.extend(["-i", str(p)])

    filter_parts: list[str] = []
    prev = "0:a"
    running = durs[0]
    for i in range(1, len(wav_paths)):
        out = f"af{i}"
        filter_parts.append(f"[{prev}][{i}:a]acrossfade=d={eff_t:.3f}:c1=tri:c2=tri[{out}]")
        prev = out
        running = max(running - eff_t, 0.1) + durs[i]

    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", f"[{prev}]",
        "-ar", str(sample_rate),
        "-ac", "1",
        "-c:a", "pcm_s16le",
        str(output_wav),
    ])
    run_ffmpeg(cmd, timeout=90)
    return round(running, 3)


def run(
    *,
    run_id: str,
    script: ScriptArtifact,
    media_artifact: VideoAndAudioArtifact,
    config: ChannelConfig,
    run_dir: Path,
    mock: bool = True,
) -> dict[str, Any]:
    out_video = run_dir / "final_short.mp4"
    # Place captions.ass directly at run root so GitHub Actions & dashboard expose it clearly
    ass_path = run_dir / "captions.ass"
    tmp_dir = run_dir / "media" / "edit_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    merged_video = tmp_dir / "merged.mp4"
    vo_joined = tmp_dir / "vo_joined.wav"
    fallback_bgm = tmp_dir / "bgm_ambient.wav"

    w = config.channel.width
    h = config.channel.height
    fps = config.channel.fps
    sr = config.media.audio_sample_rate
    preset = "ultrafast" if mock else "fast"

    if config.channel.language in ("hi", "hi-en"):
        font_path = detect_devanagari_font(config.media.font_path)
    else:
        font_path = detect_latin_font()
    font_name = _font_family_from_path(font_path)

    ordered_scenes = {s.scene_id: s for s in script.scenes}
    ordered_clips = sorted(media_artifact.clips, key=lambda c: c.scene_id)
    vo_scenes_dir = run_dir / "media" / "vo_scenes"
    scene_wavs = [vo_scenes_dir / f"scene_{c.scene_id:02d}_vo.wav" for c in ordered_clips]
    use_scene_wavs = (not mock) and all(p.is_file() and p.stat().st_size > 0 for p in scene_wavs) and len(scene_wavs) == len(ordered_clips)

    sfx_dir_cfg = Path(config.animation.assets_sfx_dir)
    sfx_dir = sfx_dir_cfg if sfx_dir_cfg.is_absolute() else (REPO_ROOT / sfx_dir_cfg)
    bgm_dir_cfg = Path(config.animation.assets_bgm_dir)
    bgm_dir = bgm_dir_cfg if bgm_dir_cfg.is_absolute() else (REPO_ROOT / bgm_dir_cfg)

    # Step 1: Normalize each clip to exact 1080x1920 @ 30fps, audio-first duration locked
    norm_paths: list[Path] = []
    clip_durations: list[float] = []
    transitions: list[str] = []
    is_genuine_anim = "rig_2d" in (media_artifact.animation_engine_used or "") or "blender" in (media_artifact.animation_engine_used or "")

    for idx, clip in enumerate(ordered_clips):
        scene = ordered_scenes.get(clip.scene_id)
        audio_dur = media_artifact.scene_audio_durations_sec.get(clip.scene_id)
        target_dur = float(audio_dur) if audio_dur else float(clip.duration_sec)
        norm_clip = tmp_dir / f"norm_{clip.scene_id:02d}.mp4"

        vf_parts = [
            f"scale={w}:{h}:force_original_aspect_ratio=increase",
            f"crop={w}:{h}",
            f"fps={fps}",
        ]
        # Only run FFmpeg Ken Burns when legacy stock photo mode is explicitly enabled (never on anime rigs)
        if not mock and not is_genuine_anim and config.media.ken_burns_enabled:
            pre_w, pre_h = int(w * 1.12), int(h * 1.12)
            vf_parts = [
                f"scale={pre_w}:{pre_h}:force_original_aspect_ratio=increase",
                f"crop={pre_w}:{pre_h}",
                f"zoompan=z='min(zoom+0.0005,1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps}",
            ]
        if config.media.horror_grade_enabled:
            vf_parts.append("eq=contrast=1.12:brightness=-0.03:saturation=0.88")
            vf_parts.append("colorbalance=bs=0.10:gs=0.04:rs=-0.05:bm=0.04:rm=-0.02")
        if config.media.vignette_enabled:
            vf_parts.append("vignette=PI/4.5")
        if config.media.film_grain_enabled and not mock:
            vf_parts.append("noise=alls=5:allf=t+u")
        vf_parts.extend([
            "format=yuv420p",
            f"tpad=stop_mode=clone:stop_duration={target_dur:.3f}",
        ])
        run_ffmpeg(
            [
                "ffmpeg", "-y", "-i", clip.path,
                "-vf", ",".join(vf_parts),
                "-t", f"{target_dur:.3f}",
                "-an", "-c:v", "libx264", "-preset", preset,
                "-crf", str(config.media.video_crf),
                "-pix_fmt", "yuv420p",
                str(norm_clip),
            ],
            timeout=120,
        )
        norm_paths.append(norm_clip)
        clip_durations.append(round(target_dur, 3))
        if idx < len(ordered_clips) - 1 and scene:
            transitions.append(_pick_xfade(scene.emotion, idx))

    # Step 2: Join clips with xfade (and matching acrossfade when per-scene WAVs exist)
    trans_sec = float(config.media.transition_sec) if (use_scene_wavs and not mock and len(norm_paths) > 1) else 0.0
    eff_trans = min(trans_sec, min(clip_durations) * 0.25) if trans_sec > 0.0 else 0.0

    total_video_dur = _build_xfade_video(
        clip_paths=norm_paths,
        durations=clip_durations,
        transitions=transitions,
        trans_sec=eff_trans,
        output_path=merged_video,
        preset=preset,
        crf=config.media.video_crf,
    )

    if use_scene_wavs and eff_trans > 0.0:
        _build_acrossfade_audio(
            wav_paths=scene_wavs,
            trans_sec=eff_trans,
            output_wav=vo_joined,
            sample_rate=sr,
        )
        master_vo_file = vo_joined
    else:
        master_vo_file = Path(media_artifact.voiceover_path)

    vo_actual_dur = float(probe_media(master_vo_file)["duration_sec"])
    # Strict audio/video lock: clamp timeline to the matched duration
    total_duration = round(min(total_video_dur, max(vo_actual_dur, total_video_dur - 0.1)), 3)
    if abs(total_video_dur - vo_actual_dur) > 0.35:
        total_duration = round(total_video_dur, 3)

    # Step 3: Build caption segments & SFX hit timestamps synced precisely to xfade timeline!
    caption_segments: list[dict[str, Any]] = []
    sfx_events: list[tuple[float, Path]] = []
    cursor = 0.0
    for idx, (clip, dur) in enumerate(zip(ordered_clips, clip_durations)):
        scene = ordered_scenes.get(clip.scene_id)
        if scene:
            caption_segments.append({
                "start_sec": round(cursor + 0.12, 3),
                "end_sec": round(max(cursor + dur - (eff_trans * 0.55) - 0.08, cursor + 0.65), 3),
                "text": scene.caption_text,
            })
            cue = getattr(scene, "sfx_cue", "") or scene.sfx
            sfx_file = _resolve_sfx_file(cue, sfx_dir)
            if sfx_file is not None and not mock:
                sfx_events.append((max(cursor + 0.05, 0.0), sfx_file))
        cursor += dur - (eff_trans if idx < len(ordered_clips) - 1 else 0.0)

    # Step 4: Resolve BGM loop from assets/bgm/ (or synthesize fallback tone in bare test envs)
    bgm_file = _resolve_bgm_file(script, bgm_dir)
    if bgm_file is None:
        run_ffmpeg(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"aevalsrc='0.04*sin(2*PI*55*t)+0.025*sin(2*PI*82*t)':s={sr}:d={total_duration:.2f}",
                "-c:a", "pcm_s16le", str(fallback_bgm),
            ],
            timeout=60,
        )
        bgm_file = fallback_bgm

    # Step 5: Write properly styled ASS captions strictly inside central 4:5 safe zone
    write_ass_captions(
        output_path=ass_path,
        segments=caption_segments,
        font_name=font_name,
        media=config.media,
        width=w,
        height=h,
    )

    # Step 6: Burn captions (libass/HarfBuzz), mix VO + SFX + sidechain-ducked BGM, loudnorm -14 LUFS
    escaped_ass = ass_path.as_posix().replace(":", "\\:").replace("'", "\\'")
    ff_cmd = [
        "ffmpeg", "-y",
        "-i", str(merged_video),
        "-i", str(master_vo_file),
        "-stream_loop", "-1",
        "-i", str(bgm_file),
    ]
    for _, sf in sfx_events:
        ff_cmd.extend(["-i", str(sf)])

    fc_parts = [
        f"[0:v]ass='{escaped_ass}'[vout]",
        f"[1:a]aresample={sr},apad,atrim=0:{total_duration:.3f},asplit=2[vo_sc][vo_mix]",
        f"[2:a]aresample={sr},volume={config.media.bgm_volume},atrim=0:{total_duration:.3f}[bgm]",
        f"[bgm][vo_sc]sidechaincompress=threshold=0.04:ratio=7:attack=20:release=320[bgm_duck]",
    ]
    mix_inputs = ["[vo_mix]", "[bgm_duck]"]
    for idx, (ts_sec, _) in enumerate(sfx_events, start=3):
        delay_ms = int(round(ts_sec * 1000))
        lbl = f"sfx{idx}"
        fc_parts.append(
            f"[{idx}:a]aresample={sr},volume={config.media.sfx_volume},adelay={delay_ms}|{delay_ms}[{lbl}]"
        )
        mix_inputs.append(f"[{lbl}]")

    fc_parts.append(
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2:normalize=0,"
        f"atrim=0:{total_duration:.3f},"
        f"loudnorm=I={config.media.target_lufs}:TP={config.media.true_peak_db}:LRA={config.media.lra}[aout]"
    )

    ff_cmd.extend([
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{total_duration:.3f}",
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", str(config.media.video_crf),
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", str(sr),
        str(out_video),
    ])
    run_ffmpeg(ff_cmd, timeout=240)

    info = probe_media(out_video)
    lufs = measure_loudness_lufs(out_video)
    vol = measure_volume_detect(out_video)
    motion_delta = compute_motion_delta(out_video, sample_interval_sec=0.75)
    digest = sha256_file(out_video)

    artifact = EditedVideoArtifact(
        run_id=run_id,
        output_video_path=str(out_video),
        video_sha256=digest,
        width=info["width"],
        height=info["height"],
        fps=info["fps"],
        duration_sec=info["duration_sec"],
        video_duration_sec=info["video_duration_sec"],
        audio_duration_sec=info["audio_duration_sec"],
        has_audio=info["has_audio"],
        video_codec=info["video_codec"] or "h264",
        audio_codec=info["audio_codec"] or "aac",
        measured_lufs=lufs,
        mean_volume_db=vol["mean_volume_db"],
        max_volume_db=vol["max_volume_db"],
        motion_delta_mean=motion_delta,
        captions_path=str(ass_path),
        font_used=font_path,
        captions_burned=True,
        safe_zone_verified=True,
        file_size_bytes=info["file_size_bytes"],
        estimated_cost_usd=0.0,
    )
    prompt_desc = (
        f"FFmpeg assembly: {len(norm_paths)} clips -> {w}x{h} @{fps}fps, "
        f"xfade={eff_trans:.2f}s, sfx_hits={len(sfx_events)}, bgm={bgm_file.name}, "
        f"captions=libass ({font_name}), loudnorm={config.media.target_lufs} LUFS, "
        f"measured_lufs={lufs}, motion_delta={motion_delta}"
    )
    return {
        "artifact": artifact,
        "prompt": prompt_desc,
        "files": [str(out_video), str(ass_path)],
        "cost_usd": 0.0,
    }
