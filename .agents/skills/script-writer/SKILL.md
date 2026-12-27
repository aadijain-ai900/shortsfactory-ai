---
name: script-writer
description: Use this skill to generate a tight vertical YouTube Short script with 0-3s hook, shot list, voiceover lines, captions, SFX/BGM cues, and YouTube metadata.
---

# Script Writer Skill

Consumes `TopicProposal` and `config/character_bible.json` to produce a production-ready `ScriptArtifact` targeting `config/channel.yaml:target_duration_sec` (30–55s).

## Output Contract (`ScriptArtifact`)

```json
{
  "run_id": "2026-12-27_001",
  "stage": "script_writer",
  "status": "passed",
  "title": "ट्रेन के खाली डिब्बे में कौन था? #Shorts",
  "series_info": { "series_name": "Rat ka Safar", "part": 1, "total_parts": 3 },
  "language": "hi",
  "target_duration_sec": 42,
  "hook": "रात 1:15 बजे S-7 डिब्बे में कोई नहीं था... सिवाय शीशे के।",
  "scenes": [
    {
      "scene_id": 1,
      "duration_sec": 7,
      "visual_prompt": "9:16 vertical 3D stylized horror animation...",
      "voiceover_text": "जब ट्रेन आधी रात को खाली हुई...",
      "voice_style": "whispered tense suspense, slow pacing",
      "caption_text": "रात 1:15 बजे...",
      "sfx": "distant train clatter, faint wind"
    }
  ],
  "youtube_metadata": {
    "description": "...",
    "tags": ["shorts", "hindi horror", "3d animation"],
    "category_id": "24",
    "contains_synthetic_media": true
  },
  "estimated_cost_usd": 0.02
}
```

## Rules & Recovery

- Every scene duration MUST be between 3 and 15 seconds (matching `gemini-omni-1.2-flash` clip bounds).
- Total scene durations must sum within ±4s of `target_duration_sec` and stay strictly under 60s.
- Keep `voice_style` separate from `voiceover_text` so Stage 2 passes style directions via `speech_metadata`.
- Include `#Shorts` in title or description and always set `contains_synthetic_media: true`.
- On QA failure (duration drift, missing hook, unsafe content), repair up to 2 times with the exact QA findings appended to the prompt.
