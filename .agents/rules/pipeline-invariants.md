---
trigger: always_on
description: Enforce ShortsFactory AI line-wise pipeline execution, locking, retries, budget caps, and zero-spend dry-run invariants.
---

# Pipeline Invariants

1. **Line-Wise Sequential Execution**: Execute stages strictly in order: `topic_scout` → `script_writer` → `video_creator` → `video_editor` → `thumbnail_creator` → `video_publisher`. Every stage MUST pass `qa_critic` before the next stage starts.
2. **File Locking & Idempotency**: Acquire an exclusive file lock (`fcntl.flock`) before mutating `runs/<run_id>/state.json` so concurrent triggers never collide.
3. **Budget Guard**: Before every paid Gemini API call, check `cost_estimator.can_afford(daily_spend, estimated_cost, daily_budget_usd)`. If the call would exceed `daily_budget_usd`, halt cleanly with status `halted_budget` and notify the Boss.
4. **Retry Discipline**:
   - Transient network / HTTP 5xx errors: up to 3 retries with exponential backoff.
   - Schema / QA Critic failures: up to 2 repair attempts.
   - Budget cap or YouTube `quotaExceeded` errors: immediate terminal halt; do not retry.
5. **Resume Without Re-Spending**: `--from-stage <stage>` MUST load validated artifacts from earlier passed stages without re-running them.
6. **Zero-Cost Dry Runs**: `--mock` / `DRY_RUN=true` MUST make zero external API calls and incur `$0.00` spend across every worker.
7. **PRIVATE_REVIEW Gate**: On live runs with `publish_mode == "PRIVATE_REVIEW"`, pause with status `waiting_approval` before Stage 5 (`video_publisher`) until Boss approval is recorded.
