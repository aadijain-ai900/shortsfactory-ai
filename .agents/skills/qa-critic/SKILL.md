---
name: qa-critic
description: Use this skill to gate every worker handoff by validating JSON schemas, duration, 9:16 aspect ratio, audio presence, Devanagari/English caption rendering, policy risk, and duplicate protection.
---

# QA Critic Gate Skill

Runs automatically after **every** worker stage (0–5) before the Manager advances to the next stage.

## Stage Checks

- **After `topic_scout`**: Schema valid, non-empty hook angle, topic not duplicated in `runs/topic_history.json`, series part bounds valid.
- **After `script_writer`**: Schema valid, `#Shorts` present, `contains_synthetic_media == true`, every scene 3–15s, total duration within `[min_duration_sec, max_duration_sec]`, no banned policy terms or copyrighted IP claims.
- **After `video_creator`**: All scene clips exist on disk, non-zero bytes, `9:16` vertical orientation, voiceover file exists and duration > 0.
- **After `video_editor`**: `final_short.mp4` exists, `1080x1920`, H.264/AAC, audio stream present, duration within allowed range, verified Devanagari-capable font used when language is `hi` or `hi-en`.
- **After `thumbnail_creator`**: PNG exists, non-empty, readability check passes (`>= 0.45`), hero-frame fallback saved.
- **After `video_publisher`**: Payload includes `containsSyntheticMedia: true`, `#Shorts` present, duplicate registry updated (on live upload), no secret values leaked in payload or logs.

## Output Contract (`QAReport`)

Returns `{ stage, passed, checks: [{ name, passed, detail, severity }], blocking_issues, warnings }`. If `passed == false`, Manager runs up to 2 repair attempts on the upstream worker before halting cleanly.
