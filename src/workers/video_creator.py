"""Stage 2: Character & Scene Prep + 3D Animated Video + TTS Voiceover Creator."""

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
    detect_devanagari_font,
    detect_latin_font,
    probe_media,
    synthesize_mock_clip,
    synthesize_mock_voiceover,
)
from src.workers.gemini_client import GeminiClientWrapper


def _build_mock_character_sheet(output_path: Path, bible: CharacterBible) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1920), (11, 36, 48))
    draw = ImageDraw.Draw(img)
    draw.rectangle([60, 80, 1020, 1840], outline=(232, 155, 60), width=4)
    font_path = detect_devanagari_font() or detect_latin_font()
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
    clips_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = assets_dir / "character_sheet.png"
    vo_path = assets_dir / "voiceover.wav"

    # Build structured speech_metadata payloads (NEVER embedded inside spoken transcript)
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

    prompt_summary = (
        f"Style Bible: {bible.studio_style}\n"
        f"Video Model: {config.models.video_model} ({len(script.scenes)} clips, {total_video_sec}s total)\n"
        f"TTS Model: {config.models.tts_model} ({config.models.tts_api_version}, speech_metadata separated)\n"
        f"Character Reference: {bible.characters[0].name if bible.characters else 'default'}"
    )
    if qa_feedback:
        prompt_summary += f"\n\nREPAIR THESE QA ISSUES: {qa_feedback}"

    if mock:
        _build_mock_character_sheet(sheet_path, bible)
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
                    model_used=f"{config.models.video_model} (mock)",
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
            tts_model_used=config.models.tts_model,
            video_model_used=config.models.video_model,
            speech_metadata_used=meta_log,
            estimated_cost_usd=0.0,
        )
        return {
            "artifact": artifact,
            "prompt": prompt_summary,
            "files": [str(sheet_path), str(vo_path)] + [c.path for c in clip_assets],
            "cost_usd": 0.0,
        }

    # Live run: enforce budget cap BEFORE calling paid video & TTS models
    est_video = estimate_video_cost(float(total_video_sec), config.pricing, mock=False)
    est_tts = estimate_tts_cost(total_tts_chars, config.pricing, mock=False)
    budget.assert_can_afford(
        est_video + est_tts,
        reason=f"video_creator ({len(script.scenes)} clips + TTS)",
        mock=False,
    )

    client = GeminiClientWrapper(config)
    total_cost = 0.0

    # Prepare or reuse character sheet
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
