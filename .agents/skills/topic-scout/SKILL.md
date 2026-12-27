---
name: topic-scout
description: Use this skill to propose a fresh non-repeating YouTube Short topic or continue the active multi-part horror/mystery series using run history.
---

# Topic & Trend Scout Skill

Selects today's Short topic before scripting. Checks `runs/topic_history.json` so no topic is ever repeated, and prioritizes continuing active multi-part series until `part == total_parts`.

## Output Contract (`TopicProposal`)

```json
{
  "run_id": "2026-12-27_001",
  "stage": "topic_scout",
  "status": "passed",
  "topic_id": "rat-ka-safar-pt1",
  "title_idea": "ट्रेन के खाली डिब्बे में कौन था?",
  "hook_angle": "Midnight reflection in an empty S-7 sleeper coach moves on its own.",
  "series_info": { "series_name": "Rat ka Safar", "part": 1, "total_parts": 3 },
  "language": "hi",
  "niche": "3D stylized animated horror & mystery stories",
  "keywords": ["hindi horror", "train mystery", "3d animation", "shorts"],
  "rationale": "Strong curiosity gap inside 0-3s and cliffhanger setup for Part 2.",
  "estimated_cost_usd": 0.0
}
```

## Recovery Steps

- If `qa_critic` flags a duplicate topic (`topic_id` or normalized title similarity >= 0.85 against archive), request a repair attempt with the rejected titles explicitly added to the exclusion list (max 2 repair attempts).
- If Gemini is unreachable on a live run, retry up to 3 times with exponential backoff, then halt cleanly.
