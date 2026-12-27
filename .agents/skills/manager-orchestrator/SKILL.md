---
name: manager-orchestrator
description: Use this skill to run, resume, pause, abort, or inspect the ShortsFactory AI line-wise daily pipeline via the Manager Agent.
---

# Manager Orchestrator Skill

Coordinates all worker stages sequentially (`topic_scout` → `script_writer` → `video_creator` → `video_editor` → `thumbnail_creator` → `video_publisher`), gating every handoff with `qa_critic`.

## Execution Commands

```bash
# Dry run (zero spend, auto-approve stage 5, write sample proof)
python3 scripts/run_daily.py --mock --sample --auto-approve

# Live daily run (pauses before video_publisher when publish_mode=PRIVATE_REVIEW)
python3 scripts/run_daily.py --live

# Resume from a failed/paused stage without re-running earlier paid stages
python3 scripts/run_daily.py --live --run-id <RUN_ID> --from-stage <STAGE>

# Approve stage 5 for a run waiting in PRIVATE_REVIEW
python3 scripts/run_daily.py --live --run-id <RUN_ID> --from-stage video_publisher --approve
```

## Input / Output Contract

- **Input**: `config/channel.yaml`, `config/character_bible.json`, optional `--run-id`, `--from-stage`, `--mock`/`--live`.
- **Output**:
  - `runs/<run_id>/state.json` (complete `RunState` with per-worker status, prompts, outputs, elapsed time, costs, and artifacts)
  - `runs/<run_id>/logs.jsonl` (structured event stream)
  - `runs/<run_id>/daily_summary.md` (human-readable Boss summary)

## Failure Recovery

- **Lock contention**: Wait for the active run or inspect `runs/.locks/`. Never delete a live PID lock.
- **`halted_budget`**: Daily spend reached `daily_budget_usd`. Wait for UTC/IST day rollover or adjust budget in `config/channel.yaml` after Boss approval.
- **`halted_quota`**: YouTube `quotaExceeded` hit. Wait until midnight `America/Los_Angeles` (PT). Re-run `--from-stage video_publisher` next day without re-spending Gemini budget.
- **`waiting_approval`**: Boss reviews script/video in the Control Center dashboard and clicks Approve & Publish.
