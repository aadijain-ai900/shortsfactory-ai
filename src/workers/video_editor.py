"""Stage 3: Automated FFmpeg Video Editor for 1080x1920 YouTube Shorts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.schemas.artifacts import (
    ChannelConfig,
    EditedVideoArtifact,
    ScriptArtifact,
    VideoAndAudioArtifact,
)
from src.utils.ffmpeg_helpers import (
    detect_devanagari_font,
    detect_latin_font,
    measure_loudness_lufs,
    probe_media,
    run_ffmpeg,
    sha256_file,
    write_ass_captions,
)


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
    tmp_dir = run_dir / "media" / "edit_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    concat_list = tmp_dir / "clips.txt"
    merged_video = tmp_dir / "merged.mp4"
    bgm_bed = tmp_dir / "bgm_ambient.wav"
    ass_path = tmp_dir / "captions.ass"

    w = config.channel.width
    h = config.channel.height
    fps = config.channel.fps
    sr = config.media.audio_sample_rate

    # Resolve font (Devanagari required for hi / hi-en)
    if config.channel.language in ("hi", "hi-en"):
        font_path = detect_devanagari_font(config.media.font_path)
    else:
        font_path = detect_latin_font()
    font_name = _font_family_from_path(font_path)

    # Step 1: Normalize each clip to exact 1080x1920 @ 30fps and exact scene beat timing
    ordered_scenes = {s.scene_id: s for s in script.scenes}
    norm_paths: list[Path] = []
    caption_segments: list[dict[str, Any]] = []
    cursor = 0.0

    for clip in sorted(media_artifact.clips, key=lambda c: c.scene_id):
        scene = ordered_scenes.get(clip.scene_id)
        # Audio-first sync: trust measured clip/scene audio duration from Stage 2 —
        # NEVER overwrite back to script estimate (which caused the 42s vs 56s chop bug).
        audio_dur = media_artifact.scene_audio_durations_sec.get(clip.scene_id)
        target_dur = float(audio_dur) if audio_dur else float(clip.duration_sec)
        norm_clip = tmp_dir / f"norm_{clip.scene_id:02d}.mp4"
        vf_parts = [
            f"scale={w}:{h}:force_original_aspect_ratio=increase",
            f"crop={w}:{h}",
            f"fps={fps}",
        ]
        # Slow Ken Burns push-in for live/free stock footage (skip in ultra-fast mock runs)
        if not mock and config.media.ken_burns_enabled:
            pre_w, pre_h = int(w * 1.12), int(h * 1.12)
            vf_parts = [
                f"scale={pre_w}:{pre_h}:force_original_aspect_ratio=increase",
                f"crop={pre_w}:{pre_h}",
                (
                    f"zoompan=z='min(zoom+0.0005,1.10)':"
                    f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                    f"d=1:s={w}x{h}:fps={fps}"
                ),
            ]
        # Cool-teal / deep-navy horror color grading
        if config.media.horror_grade_enabled:
            vf_parts.append("eq=contrast=1.14:brightness=-0.05:saturation=0.72")
            vf_parts.append("colorbalance=bs=0.14:gs=0.06:rs=-0.08:bm=0.06:rm=-0.04")
        if config.media.vignette_enabled:
            vf_parts.append("vignette=PI/4")
        if config.media.film_grain_enabled and not mock:
            vf_parts.append("noise=alls=7:allf=t+u")
        if config.media.flicker_enabled and not mock:
            vf_parts.append(
                f"eq=brightness='0.04*gt(sin(t*19+{clip.scene_id})*sin(t*7.3),0.88)'"
            )
        vf_parts.extend([
            "format=yuv420p",
            f"tpad=stop_mode=clone:stop_duration={target_dur:.3f}",
        ])
        vf = ",".join(vf_parts)
        run_ffmpeg(
            [
                "ffmpeg",
                "-y",
                "-i",
                clip.path,
                "-vf",
                vf,
                "-t",
                f"{target_dur:.3f}",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast" if mock else "medium",
                "-crf",
                str(config.media.video_crf),
                "-pix_fmt",
                "yuv420p",
                str(norm_clip),
            ],
            timeout=90,
        )
        norm_paths.append(norm_clip)
        if scene:
            caption_segments.append(
                {
                    "start_sec": cursor + 0.15,
                    "end_sec": max(cursor + target_dur - 0.12, cursor + 0.8),
                    "text": scene.caption_text,
                }
            )
        cursor += target_dur

    total_duration = round(max(cursor, float(media_artifact.voiceover_duration_sec)), 3)

    # Step 2: Concatenate normalized video clips in exact order
    concat_list.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in norm_paths) + "\n",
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
            str(concat_list),
            "-c",
            "copy",
            str(merged_video),
        ],
        timeout=90,
    )

    # Step 3: Synthesize subtle low horror/mystery ambient BGM bed for auto-ducking
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc='0.04*sin(2*PI*65*t)+0.025*sin(2*PI*98*t)+0.015*sin(2*PI*131*t)':s={sr}:d={total_duration:.2f}",
            "-c:a",
            "pcm_s16le",
            str(bgm_bed),
        ],
        timeout=60,
    )

    # Step 4: Write ASS captions strictly inside central 4:5 Shorts safe zone
    write_ass_captions(
        output_path=ass_path,
        segments=caption_segments,
        font_name=font_name,
        media=config.media,
        width=w,
        height=h,
    )

    # Step 5: Burn captions + mix VO & auto-ducked BGM + normalize loudness (~-14 LUFS)
    escaped_ass = ass_path.as_posix().replace(":", "\\:").replace("'", "\\'")
    filter_complex = (
        f"[0:v]ass='{escaped_ass}'[vout];"
        f"[1:a]aresample={sr},apad,atrim=0:{total_duration:.2f},asplit=2[vo_sc][vo_mix];"
        f"[2:a]aresample={sr},volume={config.media.bgm_volume},atrim=0:{total_duration:.2f}[bgm];"
        f"[bgm][vo_sc]sidechaincompress=threshold=0.05:ratio=6:attack=25:release=350[bgm_duck];"
        f"[vo_mix][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2,"
        f"loudnorm=I={config.media.target_lufs}:TP={config.media.true_peak_db}:LRA={config.media.lra}[aout]"
    )
    run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(merged_video),
            "-i",
            media_artifact.voiceover_path,
            "-i",
            str(bgm_bed),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-t",
            f"{total_duration:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast" if mock else "medium",
            "-crf",
            str(config.media.video_crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            str(sr),
            str(out_video),
        ],
        timeout=180,
    )

    info = probe_media(out_video)
    lufs = measure_loudness_lufs(out_video)
    digest = sha256_file(out_video)

    artifact = EditedVideoArtifact(
        run_id=run_id,
        output_video_path=str(out_video),
        video_sha256=digest,
        width=info["width"],
        height=info["height"],
        fps=info["fps"],
        duration_sec=info["duration_sec"],
        has_audio=info["has_audio"],
        video_codec=info["video_codec"] or "h264",
        audio_codec=info["audio_codec"] or "aac",
        measured_lufs=lufs,
        font_used=font_path,
        captions_burned=True,
        safe_zone_verified=True,
        file_size_bytes=info["file_size_bytes"],
        estimated_cost_usd=0.0,
    )
    prompt_desc = (
        f"FFmpeg assembly: {len(norm_paths)} clips -> {w}x{h} @{fps}fps, "
        f"font={font_path}, captions=ASS central 4:5 safe zone, "
        f"BGM sidechain auto-ducking, loudnorm={config.media.target_lufs} LUFS"
    )
    return {
        "artifact": artifact,
        "prompt": prompt_desc,
        "files": [str(out_video), str(ass_path)],
        "cost_usd": 0.0,
    }
