---
name: thumbnail-creator
description: Use this skill to create a high-contrast 9:16 YouTube Shorts thumbnail using gemini-nano-banana-2.1, run a readability check, and prepare a hero-frame fallback.
---

# Thumbnail Creator Skill

Generates `runs/<run_id>/thumbnail.png` (and fallback `runs/<run_id>/hero_frame.png`) from `ScriptArtifact` + `EditedVideoArtifact`.

## Output Contract (`ThumbnailArtifact`)

- `thumbnail_path`: path to custom PNG thumbnail
- `hero_frame_path`: path to extracted hero frame from `final_short.mp4`
- `hero_frame_timestamp_sec`: timestamp chosen for fallback
- `width` / `height`: dimensions
- `hook_text`: short 2–5 word bold cover hook
- `readability_score`: float (`0.0–1.0`, contrast/luminance check via Pillow)
- `readability_passed`: bool
- `estimated_cost_usd`: image model cost (`0.0` in mock)

## Recovery Steps

- If `readability_score < 0.45`, retry once with stronger dark vignette overlay and higher-contrast bold hook typography.
- Never block the pipeline if YouTube rejects custom Shorts thumbnails later — `hero_frame_timestamp_sec` is already saved for Stage 5 fallback logging.
