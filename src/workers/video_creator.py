"""Stage 2: Visuals & Voiceover Creator (Audio-First Free ₹0 default or opt-in paid Gemini).

In cost_mode == "free" (default):
- Zero paid API calls: NEVER calls gemini-omni-*, gemini-nano-banana-*, or gemini-3.8-flash-tts.
- Audio-First Sync:
  1. Checks manual override assets/audio/voiceover.{wav,mp3} first.
  2. Otherwise generates voiceover PER SCENE via edge-tts (speaker role -> voice/rate/pitch)
     with gTTS fallback and 0.2-0.3s breathing pause, measuring exact WAV duration via ffprobe.
  3. Renders/loops/crops each scene's video clip to match its EXACT scene audio duration
     before concatenation. Never speeds up, warps, or chops narration.
- Visuals priority:
  1. Scene-numbered local override (assets/backgrounds/scene_01.mp4 / .png / .jpg ...)
  2. Unsplash API (primary remote)
  3. Pixabay API (optional secondary)
  4. Pexels API (optional secondary)
  5. Generic local file in assets/backgrounds/
  6. Procedural dark atmospheric vertical FFmpeg clip
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from src.schemas.artifacts import (
    ChannelConfig,
    CharacterBible,
    ClipAsset,
    ScriptArtifact,
    VideoAndAudioArtifact,
)
from src.utils.cost_estimator import (
    BudgetGuard,
    estimate_tts_cost,
    estimate_video_cost,
)
from src.utils.ffmpeg_helpers import (
    detect_latin_font,
    probe_media,
    render_image_to_ken_burns_clip,
    run_ffmpeg,
    synthesize_atmospheric_horror_clip,
    synthesize_mock_clip,
    synthesize_mock_voiceover,
)
from src.utils.free_tts import (
    allocate_durations_by_word_count,
    convert_manual_voiceover,
    extract_lipsync_envelope,
    find_manual_voiceover,
    synthesize_free_voiceover_scenes,
)
from src.utils.stock_media import build_stock_query, fetch_free_stock_asset, pick_scene_local_override
from src.workers.animation_engine import render_animated_scene
from src.workers.gemini_client import GeminiClientWrapper


def _build_local_character_sheet(output_path: Path, bible: CharacterBible) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1920), (11, 19, 32))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 80, 1020, 1840], outline=(232, 168, 56), width=4)
    font_path = detect_latin_font()
    title_font = ImageFont.truetype(font_path, 50) if font_path else ImageFont.load_default()
    body_font = ImageFont.truetype(font_path, 32) if font_path else ImageFont.load_default()
    draw.text((100, 130), f"CHARACTER BIBLE v{bible.bible_version}", fill=(232, 168, 56), font=title_font)
    draw.text((100, 210), f"Series: {bible.active_series.series_name}", fill=(235, 240, 245), font=body_font)
    y = 320
    for ch in bible.characters[:4]:
        draw.rectangle([100, y, 980, y + 260], fill=(19, 32, 44), outline=(31, 78, 95), width=2)
        draw.text((130, y + 24), f"{ch.name} ({ch.role})", fill=(232, 168, 56), font=body_font)
        draw.text((130, y + 84), ch.appearance[:54], fill=(215, 224, 232), font=body_font)
        draw.text((130, y + 132), ch.appearance[54:108], fill=(215, 224, 232), font=body_font)
        draw.text((130, y + 188), f"Speaker: {ch.voice_speaker}", fill=(128, 203, 196), font=body_font)
        y += 300
    img.save(output_path, format="PNG")
    return output_path


def _fit_video_to_duration(
    *,
    src_path: Path,
    dest_path: Path,
    target_dur: float,
    width: int,
    height: int,
    fps: int,
) -> dict[str, Any]:
    """Scale/center-crop a video clip to 9:16 vertical and loop/trim cleanly to target_dur."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    src_info = probe_media(src_path)
    cmd = ["ffmpeg", "-y"]
    if src_info["duration_sec"] < target_dur - 0.05:
        cmd.extend(["-stream_loop", "-1"])
    cmd.extend([
        "-i",
        str(src_path),
        "-vf",
        (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},format=yuv420p"
        ),
        "-t",
        f"{target_dur:.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(dest_path),
    ])
    run_ffmpeg(cmd, timeout=120)
    return probe_media(dest_path)


def run(
    *,
    run_id: str,
    script: ScriptArtifact,
    config: ChannelConfig,
    bible: CharacterBible,
    run_dir: Path,
    budget: BudgetGuard,
    mock: bool = True,
    qa_feedback: str | None = None,
) -> dict[str, Any]:
    assets_dir = run_dir / "media"
    clips_dir = assets_dir / "clips"
    stock_dir = assets_dir / "stock"
    vo_scenes_dir = assets_dir / "vo_scenes"
    anim_work_dir = assets_dir / "anim_work"
    clips_dir.mkdir(parents=True, exist_ok=True)
    stock_dir.mkdir(parents=True, exist_ok=True)
    vo_scenes_dir.mkdir(parents=True, exist_ok=True)
    anim_work_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = assets_dir / "character_sheet.png"
    vo_path = assets_dir / "voiceover.wav"

    tts_segments = [
        {
            "scene_id": scene.scene_id,
            "text": scene.voiceover_text,
            "speaker": getattr(scene, "speaker", "narrator"),
            "emotion": getattr(scene, "emotion", "tense"),
            "style": scene.voice_style,
        }
        for scene in script.scenes
    ]
    total_video_sec = sum(s.duration_sec for s in script.scenes)
    total_tts_chars = sum(len(seg["text"]) for seg in tts_segments)

    if config.is_free_mode:
        prompt_summary = (
            f"cost_mode=free (₹0 spend enforced — paid Gemini media APIs hard-blocked)\n"
            f"Audio-First Sync: per-scene edge-tts -> ffprobe duration + {config.free_media.scene_pause_sec}s pause -> RMS lip-sync\n"
            f"Animation Engine: {config.animation.engine} (strict_genuine_animation={config.animation.strict_genuine_animation}, "
            f"allow_stock_photos={config.animation.allow_stock_photos})\n"
            f"Scenes: {len(script.scenes)} scenes"
        )
    else:
        prompt_summary = (
            f"cost_mode=paid (opt-in)\n"
            f"Style Bible: {bible.studio_style}\n"
            f"Video Model: {config.models.video_model} ({len(script.scenes)} clips, {total_video_sec}s total)\n"
            f"TTS Model: {config.models.tts_model} ({config.models.tts_api_version}, speech_metadata separated)\n"
            f"Character Reference: {bible.characters[0].name if bible.characters else 'default'}"
        )
    if qa_feedback:
        prompt_summary += f"\n\nREPAIR THESE QA ISSUES: {qa_feedback}"

    if mock:
        _build_local_character_sheet(sheet_path, bible)
        clip_assets: list[ClipAsset] = []
        scene_durs: dict[int, float] = {}
        for scene in script.scenes:
            clip_file = clips_dir / f"scene_{scene.scene_id:02d}.mp4"
            synthesize_mock_clip(
                output_path=clip_file,
                duration_sec=float(scene.duration_sec),
                scene_id=scene.scene_id,
                label=scene.caption_text,
                width=config.channel.width,
                height=config.channel.height,
                fps=config.channel.fps,
                font_path=config.media.font_path,
            )
            info = probe_media(clip_file)
            scene_durs[scene.scene_id] = info["duration_sec"]
            clip_assets.append(
                ClipAsset(
                    scene_id=scene.scene_id,
                    path=str(clip_file),
                    duration_sec=info["duration_sec"],
                    width=info["width"],
                    height=info["height"],
                    has_audio=info["has_audio"],
                    model_used="ffmpeg-procedural (mock)",
                    cost_usd=0.0,
                )
            )
        synthesize_mock_voiceover(
            output_path=vo_path,
            duration_sec=float(total_video_sec),
            sample_rate=config.media.audio_sample_rate,
        )
        vo_info = probe_media(vo_path)
        meta_log = [
            {
                "scene_id": s.scene_id,
                "speaker": getattr(s, "speaker", "narrator"),
                "character": getattr(s, "character", "aarav"),
                "action_pose": getattr(s, "action_pose", "idle_breathe"),
                "duration_sec": scene_durs[s.scene_id],
                "speech_metadata": {"style": s.voice_style},
            }
            for s in script.scenes
        ]
        artifact = VideoAndAudioArtifact(
            run_id=run_id,
            character_sheet_path=str(sheet_path),
            clips=clip_assets,
            voiceover_path=str(vo_path),
            voiceover_duration_sec=vo_info["duration_sec"],
            voiceover_source="mock",
            scene_audio_durations_sec=scene_durs,
            scene_lipsync_envelopes={},
            animation_engine_used="mock",
            tts_model_used="edge-tts (mock)",
            video_model_used="ffmpeg-procedural (mock)",
            speech_metadata_used=meta_log,
            attributions=[],
            estimated_cost_usd=0.0,
        )
        return {
            "artifact": artifact,
            "prompt": prompt_summary,
            "files": [str(sheet_path), str(vo_path)] + [c.path for c in clip_assets],
            "cost_usd": 0.0,
        }

    # --- ZERO-COST FREE LIVE MODE (AUDIO-FIRST SYNC + GENUINE ANIME ANIMATION) ---
    if config.is_free_mode:
        from src.utils.config import REPO_ROOT

        _build_local_character_sheet(sheet_path, bible)

        custom_audio_cfg = Path(config.free_media.custom_audio_dir)
        custom_audio_dir = custom_audio_cfg if custom_audio_cfg.is_absolute() else (REPO_ROOT / custom_audio_cfg)
        manual_vo = find_manual_voiceover(custom_audio_dir)

        # STEP A: Produce master voiceover FIRST + exact durations + 12fps RMS lip-sync envelopes
        scene_envelopes: dict[int, str] = {}
        if manual_vo is not None:
            master_vo_dur = round(
                convert_manual_voiceover(
                    manual_vo,
                    vo_path,
                    sample_rate=config.media.audio_sample_rate,
                ),
                3,
            )
            scene_audio_durations = allocate_durations_by_word_count(script.scenes, master_vo_dur)
            # Slice full envelope proportionally across scenes
            full_env = extract_lipsync_envelope(vo_path, fps=config.animation.render_fps)
            cursor_f = 0
            import json as _json
            for s in script.scenes:
                n_f = max(int(round(scene_audio_durations[s.scene_id] * config.animation.render_fps)), 1)
                slice_vals = full_env[cursor_f : cursor_f + n_f] or [0.0]
                env_json = vo_scenes_dir / f"scene_{s.scene_id:02d}_lipsync.json"
                env_json.write_text(
                    _json.dumps({"wav_path": str(vo_path), "fps": config.animation.render_fps, "values": slice_vals}) + "\n",
                    encoding="utf-8",
                )
                scene_envelopes[s.scene_id] = str(env_json)
                cursor_f += n_f
            vo_source = "manual_override"
            tts_model_label = f"manual:{manual_vo.name}"
            tts_segments_meta: list[dict[str, Any]] = [
                {
                    "scene_id": s.scene_id,
                    "speaker": getattr(s, "speaker", "narrator"),
                    "emotion": getattr(s, "emotion", "tense"),
                    "duration_sec": scene_audio_durations[s.scene_id],
                    "lipsync_json": scene_envelopes[s.scene_id],
                    "source": str(manual_vo),
                }
                for s in script.scenes
            ]
        else:
            tts_result = synthesize_free_voiceover_scenes(
                scenes=tts_segments,
                output_dir=vo_scenes_dir,
                master_wav=vo_path,
                language=script.language,
                settings=config.free_media,
                sample_rate=config.media.audio_sample_rate,
                lipsync_fps=config.animation.render_fps,
                strict_edge=config.free_media.tts_strict_edge_in_live,
            )
            master_vo_dur = float(tts_result["voiceover_duration_sec"])
            scene_audio_durations = tts_result["scene_durations_sec"]
            scene_envelopes = tts_result["scene_envelopes"]
            vo_source = "tts"
            tts_model_label = ",".join(tts_result["voices_used"])
            tts_segments_meta = tts_result["segments_meta"]

        # STEP B: Render genuine animated clip per scene matching EXACT measured audio duration
        clip_assets = []
        engines_used: list[str] = []
        providers_used: list[str] = []
        attributions: list[str] = []
        local_bg_cfg = Path(config.free_media.local_backgrounds_dir)
        local_bg_dir = local_bg_cfg if local_bg_cfg.is_absolute() else (REPO_ROOT / local_bg_cfg)
        strict_anim = bool(config.animation.strict_genuine_animation)
        allow_stock = bool(config.animation.allow_stock_photos) and not strict_anim

        for idx, scene in enumerate(script.scenes):
            target_dur = float(scene_audio_durations[scene.scene_id])
            clip_file = clips_dir / f"scene_{scene.scene_id:02d}.mp4"
            env_path_str = scene_envelopes.get(scene.scene_id)
            env_path = Path(env_path_str) if env_path_str else None

            # Manual scene-numbered VIDEO override (e.g., user-dropped custom Blender/3D MP4)
            local_override = pick_scene_local_override(local_bg_dir, scene.scene_id)
            if local_override and local_override["media_type"] == "video":
                info = _fit_video_to_duration(
                    src_path=Path(local_override["path"]),
                    dest_path=clip_file,
                    target_dur=target_dur,
                    width=config.channel.width,
                    height=config.channel.height,
                    fps=config.channel.fps,
                )
                model_label = "local_scene_override-video"
                engines_used.append("local_video_override")
                providers_used.append("local_video_override")
            elif allow_stock:
                # Legacy opt-in stock path (NEVER runs in strict_genuine_animation production mode)
                default_queries = config.free_media.default_stock_queries
                fallback_q = default_queries[idx % len(default_queries)] if default_queries else "dark foggy night"
                query = build_stock_query(scene.visual_prompt, fallback_query=fallback_q)
                stock_hit = fetch_free_stock_asset(
                    query=query,
                    dest_dir=stock_dir,
                    scene_id=scene.scene_id,
                    local_backgrounds_dir=local_bg_dir,
                )
                if stock_hit and stock_hit.get("attribution"):
                    attr = str(stock_hit["attribution"])
                    if attr not in attributions:
                        attributions.append(attr)
                if stock_hit and stock_hit["media_type"] == "video":
                    info = _fit_video_to_duration(
                        src_path=Path(stock_hit["path"]),
                        dest_path=clip_file,
                        target_dur=target_dur,
                        width=config.channel.width,
                        height=config.channel.height,
                        fps=config.channel.fps,
                    )
                    model_label = f"{stock_hit['provider']}-video (free)"
                    providers_used.append(stock_hit["provider"])
                elif stock_hit and stock_hit["media_type"] == "image":
                    render_image_to_ken_burns_clip(
                        image_path=Path(stock_hit["path"]),
                        output_path=clip_file,
                        duration_sec=target_dur,
                        width=config.channel.width,
                        height=config.channel.height,
                        fps=config.channel.fps,
                        zoom_in=(scene.scene_id % 2 == 1),
                    )
                    info = probe_media(clip_file)
                    model_label = f"{stock_hit['provider']}-photo-kenburns (free)"
                    providers_used.append(stock_hit["provider"])
                else:
                    synthesize_atmospheric_horror_clip(
                        output_path=clip_file,
                        duration_sec=target_dur,
                        scene_id=scene.scene_id,
                        width=config.channel.width,
                        height=config.channel.height,
                        fps=config.channel.fps,
                    )
                    info = probe_media(clip_file)
                    model_label = "ffmpeg-procedural-horror (free)"
                    providers_used.append("ffmpeg-procedural")
                engines_used.append(model_label)
            else:
                # PRIMARY PRODUCTION PATH: Genuine articulated anime animation (Blender 3D or 2D skeletal rig)
                anim_res = render_animated_scene(
                    scene=scene,
                    duration_sec=target_dur,
                    output_path=clip_file,
                    lipsync_json=env_path,
                    config=config,
                    work_dir=anim_work_dir,
                )
                info = probe_media(clip_file)
                model_label = anim_res["model_used"]
                engines_used.append(anim_res["engine"])
                providers_used.append(anim_res["engine"])

            clip_assets.append(
                ClipAsset(
                    scene_id=scene.scene_id,
                    path=str(clip_file),
                    duration_sec=info["duration_sec"],
                    width=info["width"],
                    height=info["height"],
                    has_audio=info["has_audio"],
                    model_used=model_label,
                    cost_usd=0.0,
                )
            )

        engine_summary = ",".join(dict.fromkeys(engines_used))
        meta_log = [
            {
                "voiceover_source": vo_source,
                "voiceover_duration_sec": master_vo_dur,
                "scene_audio_durations_sec": {str(k): v for k, v in scene_audio_durations.items()},
                "animation_engine_used": engine_summary,
                "segments": tts_segments_meta,
                "visual_providers": providers_used,
                "attributions": attributions,
            }
        ]
        artifact = VideoAndAudioArtifact(
            run_id=run_id,
            character_sheet_path=str(sheet_path),
            clips=sorted(clip_assets, key=lambda c: c.scene_id),
            voiceover_path=str(vo_path),
            voiceover_duration_sec=master_vo_dur,
            voiceover_source=vo_source,
            scene_audio_durations_sec=scene_audio_durations,
            scene_lipsync_envelopes=scene_envelopes,
            animation_engine_used=engine_summary,
            tts_model_used=tts_model_label,
            video_model_used=",".join(dict.fromkeys(providers_used)),
            speech_metadata_used=meta_log,
            attributions=attributions,
            estimated_cost_usd=0.0,
        )
        return {
            "artifact": artifact,
            "prompt": prompt_summary,
            "files": [str(sheet_path), str(vo_path)] + [c.path for c in clip_assets] + list(scene_envelopes.values()),
            "cost_usd": 0.0,
        }

    # --- OPT-IN PAID MODE (only when cost_mode == "paid") ---
    est_video = estimate_video_cost(float(total_video_sec), config.pricing, mock=False)
    est_tts = estimate_tts_cost(total_tts_chars, config.pricing, mock=False)
    budget.assert_can_afford(
        est_video + est_tts,
        reason=f"video_creator ({len(script.scenes)} clips + TTS)",
        mock=False,
    )

    client = GeminiClientWrapper(config)
    total_cost = 0.0

    ref_sheet: Path | None = None
    if bible.characters and bible.characters[0].reference_sheet_path:
        candidate = Path(bible.characters[0].reference_sheet_path)
        if candidate.exists():
            ref_sheet = candidate
    if ref_sheet is None:
        sheet_prompt = (
            f"Character & style reference sheet, 9:16 vertical. {bible.studio_style}. "
            f"Main character: {bible.characters[0].appearance if bible.characters else ''} "
            f"Negative: {bible.negative_prompt}"
        )
        ref_sheet, sheet_cost = client.generate_image(sheet_prompt, sheet_path, aspect_ratio="9:16")
        total_cost += sheet_cost

    def _gen_one(scene) -> ClipAsset:
        clip_file = clips_dir / f"scene_{scene.scene_id:02d}.mp4"
        full_prompt = f"{bible.studio_style}\n{scene.visual_prompt}\nNegative: {bible.negative_prompt}"
        _, c_cost = client.generate_video_clip(
            prompt=full_prompt,
            duration_sec=scene.duration_sec,
            output_path=clip_file,
            aspect_ratio=config.channel.aspect_ratio,
            reference_image_path=ref_sheet,
        )
        info = probe_media(clip_file)
        return ClipAsset(
            scene_id=scene.scene_id,
            path=str(clip_file),
            duration_sec=info["duration_sec"],
            width=info["width"],
            height=info["height"],
            has_audio=info["has_audio"],
            model_used=config.models.video_model,
            cost_usd=c_cost,
        )

    max_workers = max(1, min(config.media.max_parallel_clips, len(script.scenes)))
    if max_workers == 1:
        clip_assets = [_gen_one(s) for s in script.scenes]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            clip_assets = list(pool.map(_gen_one, script.scenes))
    total_cost += sum(c.cost_usd for c in clip_assets)

    _, speech_meta, tts_cost = client.generate_tts_audio(tts_segments, vo_path)
    total_cost += tts_cost
    vo_info = probe_media(vo_path)

    artifact = VideoAndAudioArtifact(
        run_id=run_id,
        character_sheet_path=str(ref_sheet) if ref_sheet else None,
        clips=sorted(clip_assets, key=lambda c: c.scene_id),
        voiceover_path=str(vo_path),
        voiceover_duration_sec=vo_info["duration_sec"],
        voiceover_source="tts",
        tts_model_used=config.models.tts_model,
        video_model_used=config.models.video_model,
        speech_metadata_used=speech_meta,
        estimated_cost_usd=round(total_cost, 6),
    )
    return {
        "artifact": artifact,
        "prompt": prompt_summary,
        "files": ([str(ref_sheet)] if ref_sheet else []) + [str(vo_path)] + [c.path for c in clip_assets],
        "cost_usd": round(total_cost, 6),
    }
