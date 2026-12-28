"""Stage 4: Video Thumbnail Creator with readability check & hero-frame fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageStat

from src.schemas.artifacts import (
    ChannelConfig,
    CharacterBible,
    EditedVideoArtifact,
    ScriptArtifact,
    ThumbnailArtifact,
)
from src.utils.cost_estimator import BudgetGuard, estimate_image_cost
from src.utils.ffmpeg_helpers import (
    detect_devanagari_font,
    detect_latin_font,
    extract_hero_frame,
)
from src.workers.gemini_client import GeminiClientWrapper


def _short_hook_text(script: ScriptArtifact) -> str:
    clean = script.title.replace("#Shorts", "").replace("#shorts", "").strip()
    words = clean.split()
    return " ".join(words[:5]) if len(words) > 5 else clean


def _compute_readability_score(image_path: Path) -> float:
    """Quick luminance-contrast heuristic across center hook band vs background."""
    img = Image.open(image_path).convert("L")
    w, h = img.size
    center_band = img.crop((int(w * 0.08), int(h * 0.30), int(w * 0.92), int(h * 0.72)))
    stat_all = ImageStat.Stat(img)
    stat_center = ImageStat.Stat(center_band)
    std_norm = min(stat_center.stddev[0] / 75.0, 1.0)
    contrast_norm = min(abs(stat_center.mean[0] - stat_all.mean[0]) / 60.0 + 0.35, 1.0)
    return round(0.65 * std_norm + 0.35 * contrast_norm, 3)


def _render_mock_thumbnail(
    output_path: Path,
    hero_frame_path: Path,
    hook_text: str,
    width: int,
    height: int,
    language: str,
    font_path: str | None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if hero_frame_path.exists():
        base = Image.open(hero_frame_path).convert("RGBA").resize((width, height))
    else:
        base = Image.new("RGBA", (width, height), (11, 36, 48, 255))

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    # Atmospheric dark vignette band for high-contrast hook text readability
    for i in range(420):
        alpha = int(195 * (1 - i / 420))
        odraw.line([(0, i), (width, i)], fill=(6, 12, 18, alpha))
    odraw.rounded_rectangle(
        [72, 620, width - 72, 1220],
        radius=36,
        fill=(8, 16, 24, 215),
        outline=(232, 155, 60, 255),
        width=6,
    )
    combined = Image.alpha_composite(base, overlay)
    draw = ImageDraw.Draw(combined)

    hook_font_path = (
        detect_devanagari_font(font_path) if language in ("hi", "hi-en") else detect_latin_font()
    )
    latin_font_path = detect_latin_font() or hook_font_path
    big_font = ImageFont.truetype(hook_font_path, 86) if hook_font_path else ImageFont.load_default()
    badge_font = ImageFont.truetype(latin_font_path, 38) if latin_font_path else ImageFont.load_default()

    draw.rounded_rectangle([120, 675, 360, 744], radius=14, fill=(214, 52, 52, 255))
    draw.text((152, 688), "MYSTERY", fill=(255, 255, 255, 255), font=badge_font)

    words = hook_text.split()
    mid = max(len(words) // 2, 1)
    line1 = " ".join(words[:mid])
    line2 = " ".join(words[mid:])

    draw.text((120, 810), line1, fill=(255, 255, 255, 255), font=big_font)
    if line2:
        draw.text((120, 940), line2, fill=(244, 181, 74, 255), font=big_font)
    draw.text((120, 1110), "1:15 AM  |  COACH S-7", fill=(166, 214, 214, 255), font=badge_font)

    combined.convert("RGB").save(output_path, format="PNG")
    return output_path


def run(
    *,
    run_id: str,
    script: ScriptArtifact,
    edited_video: EditedVideoArtifact,
    config: ChannelConfig,
    bible: CharacterBible,
    run_dir: Path,
    budget: BudgetGuard,
    mock: bool = True,
    qa_feedback: str | None = None,
) -> dict[str, Any]:
    thumb_path = run_dir / "thumbnail.png"
    hero_path = run_dir / "hero_frame.png"
    hero_ts = round(min(max(edited_video.duration_sec * 0.35, 1.0), max(edited_video.duration_sec - 0.5, 1.0)), 2)
    extract_hero_frame(Path(edited_video.output_video_path), hero_ts, hero_path)

    hook_text = _short_hook_text(script)
    prompt = (
        f"High-contrast 9:16 vertical YouTube Shorts cover thumbnail. "
        f"Style: {bible.studio_style}. Subject: {script.scenes[0].visual_prompt}. "
        f"Bold readable hook text centered in 4:5 safe zone: '{hook_text}'. "
        f"Negative: {bible.negative_prompt}"
    )
    if qa_feedback:
        prompt += f"\n\nREPAIR THESE QA ISSUES: {qa_feedback}"

    if mock or config.is_free_mode:
        _render_mock_thumbnail(
            output_path=thumb_path,
            hero_frame_path=hero_path,
            hook_text=hook_text,
            width=config.channel.width,
            height=config.channel.height,
            language=script.language,
            font_path=config.media.font_path,
        )
        cost = 0.0
        model_used = "ffmpeg-hero-pillow (free)" if config.is_free_mode else f"{config.models.image_model} (mock)"
    else:
        est_cost = estimate_image_cost(1, config.pricing, mock=False)
        budget.assert_can_afford(est_cost, reason="thumbnail_creator image call", mock=False)
        client = GeminiClientWrapper(config)
        _, cost = client.generate_image(prompt, thumb_path, aspect_ratio=config.channel.aspect_ratio)
        model_used = config.models.image_model

    score = _compute_readability_score(thumb_path)
    passed = score >= 0.45
    if not passed:
        # One contrast reinforcement pass using dark overlay + bold hook typography
        _render_mock_thumbnail(
            output_path=thumb_path,
            hero_frame_path=thumb_path if thumb_path.exists() else hero_path,
            hook_text=hook_text,
            width=config.channel.width,
            height=config.channel.height,
            language=script.language,
            font_path=config.media.font_path,
        )
        score = _compute_readability_score(thumb_path)
        passed = score >= 0.45

    with Image.open(thumb_path) as im:
        tw, th = im.size

    artifact = ThumbnailArtifact(
        run_id=run_id,
        thumbnail_path=str(thumb_path),
        hero_frame_path=str(hero_path),
        hero_frame_timestamp_sec=hero_ts,
        width=tw,
        height=th,
        hook_text=hook_text,
        model_used=model_used,
        readability_score=score,
        readability_passed=passed,
        estimated_cost_usd=cost,
    )
    return {
        "artifact": artifact,
        "prompt": prompt,
        "files": [str(thumb_path), str(hero_path)],
        "cost_usd": cost,
    }
