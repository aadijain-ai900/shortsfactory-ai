"""Stage 2: Visuals & Voiceover Creator (Free ₹0 default or opt-in paid Gemini).

In cost_mode == "free" (default):
- Zero paid API calls: NEVER calls gemini-omni-*, gemini-nano-banana-*, or gemini-3.8-flash-tts.
- Voiceover: edge-tts (dynamic hi-IN voice selection) with graceful gTTS fallback.
- Visuals: Pixabay API (primary, PIXABAY_API_KEY) -> Pexels API (optional, PEXELS_API_KEY)
  -> procedural dark atmospheric vertical FFmpeg fallback.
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
    synthesize_atmospheric_horror_clip,
    synthesize_mock_clip,
    synthesize_mock_voiceover,
)
from src.utils.free_tts import synthesize_free_voiceover
from src.utils.stock_media import build_stock_query, fetch_free_stock_asset
from src.workers.gemini_client import GeminiClientWrapper


def _build_local_character_sheet(output_path: Path, bible: CharacterBible) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1920), (11, 36, 48))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 80, 1020, 1840], outline=(232, 155, 60), width=4)
    font_path = detect_latin_font()
    title_font = ImageFont.truetype(font_path, 52) if font_path else ImageFont.load_default()
    body_font = ImageFont.truetype(font_path, 34) if font_path else ImageFont.load_default()
    draw.text((100, 130), f"CHARACTER BIBLE v{bible.bible_version}", fill=(232, 155, 60), font=title_font)
    draw.text((100, 210), f"Series: {bible.active_series.series_name}", fill=(235, 240, 245), font=body_font)
    y = 330
    for ch in bible.characters:
        draw.rectangle([100, y, 980, y + 260], fill=(19, 32, 44), outline=(72, 128, 148), width=2)
        draw.text((130, y + 24), f"{ch.name} ({ch.role})", fill=(232, 155, 60), font=body_font)
        draw.text((130, y + 84), ch.appearance[:52], fill=(215, 224, 232), font=body_font)
        draw.text((130, y + 132), ch.appearance[52:104], fill=(215, 224, 232), font=body_font)
        draw.text((130, y + 188), f"Speaker: {ch.voice_speaker}", fill=(128, 203, 196), font=body_font)
        y += 310
    img.save(output_path, format="PNG")
    return output_path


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
    clips_dir.mkdir(parents=True, exist_ok=True)
    stock_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = assets_dir / "character_sheet.png"
    vo_path = assets_dir / "voiceover.wav"

    tts_segments = [
        {
            "text": scene.voiceover_text,
            "style": scene.voice_style,
            "speaker": bible.characters[0].voice_speaker if bible.characters else "",
        }
        for scene in script.scenes
    ]
    total_video_sec = sum(s.duration_sec for s in script.scenes)
    total_tts_chars = sum(len(seg["text"]) for seg in tts_segments)

    if config.is_free_mode:
        prompt_summary = (
            f"cost_mode=free (₹0 spend enforced — paid Gemini media APIs hard-blocked)\n"
            f"Visuals: Unsplash API (primary) -> Pixabay -> Pexels -> assets/backgrounds/ -> FFmpeg procedural horror\n"
            f"TTS: edge-tts ({config.free_media.edge_tts_locale}, dynamic voice selection) -> gTTS fallback\n"
            f"Scenes: {len(script.scenes)} clips, {total_video_sec}s total"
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
            clip_assets.append(
                ClipAsset(
                    scene_id=scene.scene_id,
                    path=str(clip_file),
                    duration_sec=info["duration_sec"],
                    width=info["width"],
                    height=info["height"],
                    has_audio=info["has_audio"],
                    model_used="ffmpeg-procedural (mock)" if config.is_free_mode else f"{config.models.video_model} (mock)",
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
            {"scene_id": s.scene_id, "speech_metadata": {"style": s.voice_style}}
            for s in script.scenes
        ]
        artifact = VideoAndAudioArtifact(
            run_id=run_id,
            character_sheet_path=str(sheet_path),
            clips=clip_assets,
            voiceover_path=str(vo_path),
            voiceover_duration_sec=vo_info["duration_sec"],
            tts_model_used="edge-tts (mock)" if config.is_free_mode else config.models.tts_model,
            video_model_used="unsplash+ffmpeg-procedural (mock)" if config.is_free_mode else config.models.video_model,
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

    # --- ZERO-COST FREE LIVE MODE (default; ZERO paid Gemini API calls) ---
    if config.is_free_mode:
        from src.utils.config import REPO_ROOT

        _build_local_character_sheet(sheet_path, bible)
        clip_assets = []
        providers_used: list[str] = []
        attributions: list[str] = []
        default_queries = config.free_media.default_stock_queries
        local_bg_cfg = Path(config.free_media.local_backgrounds_dir)
        local_bg_dir = local_bg_cfg if local_bg_cfg.is_absolute() else (REPO_ROOT / local_bg_cfg)

        for idx, scene in enumerate(script.scenes):
            clip_file = clips_dir / f"scene_{scene.scene_id:02d}.mp4"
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
                clip_path = Path(stock_hit["path"])
                info = probe_media(clip_path)
                if info["height"] <= info["width"]:
                    from src.utils.ffmpeg_helpers import run_ffmpeg

                    run_ffmpeg(
                        [
                            "ffmpeg",
                            "-y",
                            "-i",
                            str(clip_path),
                            "-vf",
                            (
                                f"scale={config.channel.width}:{config.channel.height}:"
                                f"force_original_aspect_ratio=increase,"
                                f"crop={config.channel.width}:{config.channel.height},"
                                f"fps={config.channel.fps},format=yuv420p"
                            ),
                            "-t",
                            f"{float(scene.duration_sec):.2f}",
                            "-an",
                            "-c:v",
                            "libx264",
                            "-preset",
                            "ultrafast",
                            "-pix_fmt",
                            "yuv420p",
                            str(clip_file),
                        ],
                        timeout=120,
                    )
                    clip_path = clip_file
                    info = probe_media(clip_path)
                else:
                    clip_file = clip_path
                model_label = f"{stock_hit['provider']}-video (free)"
                providers_used.append(stock_hit["provider"])
            elif stock_hit and stock_hit["media_type"] == "image":
                render_image_to_ken_burns_clip(
                    image_path=Path(stock_hit["path"]),
                    output_path=clip_file,
                    duration_sec=float(scene.duration_sec),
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
                    duration_sec=float(scene.duration_sec),
                    scene_id=scene.scene_id,
                    width=config.channel.width,
                    height=config.channel.height,
                    fps=config.channel.fps,
                )
                info = probe_media(clip_file)
                model_label = "ffmpeg-procedural-horror (free)"
                providers_used.append("ffmpeg-procedural")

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

        # Free Hindi/English narration via edge-tts (dynamic voice selection) + gTTS fallback
        full_narration = " ".join(s.voiceover_text.strip() for s in script.scenes if s.voiceover_text.strip())
        tts_meta = synthesize_free_voiceover(
            text=full_narration,
            output_wav=vo_path,
            language=script.language,
            settings=config.free_media,
            sample_rate=config.media.audio_sample_rate,
        )
        vo_info = probe_media(vo_path)
        meta_log = [
            {
                "tts_provider": tts_meta["provider"],
                "voice": tts_meta["voice"],
                "fallback_used": tts_meta["fallback_used"],
                "visual_providers": providers_used,
                "attributions": attributions,
            }
        ]
        artifact = VideoAndAudioArtifact(
            run_id=run_id,
            character_sheet_path=str(sheet_path),
            clips=sorted(clip_assets, key=lambda c: c.scene_id),
            voiceover_path=str(vo_path),
            voiceover_duration_sec=vo_info["duration_sec"],
            tts_model_used=f"{tts_meta['provider']}:{tts_meta['voice']}",
            video_model_used=",".join(dict.fromkeys(providers_used)),
            speech_metadata_used=meta_log,
            attributions=attributions,
            estimated_cost_usd=0.0,
        )
        return {
            "artifact": artifact,
            "prompt": prompt_summary,
            "files": [str(sheet_path), str(vo_path)] + [c.path for c in clip_assets],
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
