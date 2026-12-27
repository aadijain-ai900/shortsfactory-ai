---
name: video-creator-3d
description: Use this skill to maintain the Character & Style Bible, generate 9:16 animated video clips with gemini-omni-1.2-flash, and synthesize narration with gemini-3.8-flash-tts.
---

# 3D Video & TTS Creator Skill

Reads `ScriptArtifact` and `config/character_bible.json` to generate:
1. Optional character/scene reference sheet updates (`gemini-nano-banana-2.1`) for visual consistency.
2. Vertical `9:16` animated video clips (3–15s per scene) via `gemini-omni-1.2-flash` (Interactions API).
3. Voiceover audio via `gemini-3.8-flash-tts` (`api_version="v1beta"`), passing `voice_style` and `speaker` strictly inside `speech_metadata` — never inline in the transcript text.

## Output Contract (`VideoAndAudioArtifact`)

- `clips`: ordered list of `{ scene_id, path, duration_sec, width, height, cost_usd }`
- `voiceover_path`: path to master WAV/MP3 narration file
- `voiceover_duration_sec`: measured duration
- `character_sheet_path`: path to active reference sheet (if generated/referenced)
- `estimated_cost_usd`: sum of video + TTS + reference-image costs

## Banned Models & Recovery

- NEVER call `veo-3.1-*`, legacy `imagen-*`, or `gemini-4-argon`.
- Enforce `cost_estimator.can_afford(...)` before every clip generation call.
- Use bounded parallelism (`max_parallel_clips` in `channel.yaml`, default `1` sequential or `2`).
- Transient 5xx / timeout errors retry up to 3 times with exponential backoff. If one scene fails permanently, record the failed `scene_id` so retry resumes cleanly.
