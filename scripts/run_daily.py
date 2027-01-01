#!/usr/bin/env python3
"""Single-command daily Manager Agent trigger for ShortsFactory AI."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.orchestrator.manager import ManagerOrchestrator
from src.schemas.artifacts import PIPELINE_STAGES, PublishMode, RunStatus
from src.utils.config import load_channel_config, load_character_bible


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run ShortsFactory AI daily YouTube Shorts pipeline.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--mock", action="store_true", help="Zero-cost dry run with synthetic media.")
    mode_group.add_argument("--live", action="store_true", help="Live run using Gemini & YouTube APIs.")
    parser.add_argument("--run-id", default=None, help="Explicit run ID (default: YYYY-MM-DD_001 in IST).")
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Write dry-run proof output into runs/_sample_dry_run (implies --mock).",
    )
    parser.add_argument(
        "--from-stage",
        choices=PIPELINE_STAGES,
        default=None,
        help="Resume from a specific stage without re-running earlier passed stages.",
    )
    parser.add_argument(
        "--publish-mode",
        choices=[m.value for m in PublishMode],
        default=None,
        help="Override channel.yaml publish_mode.",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Auto-approve Stage 5 (video_publisher) without pausing in PRIVATE_REVIEW.",
    )
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Alias for --auto-approve when resuming Stage 5 after Boss review.",
    )
    parser.add_argument(
        "--scheduled-at",
        default=None,
        help="RFC3339 timestamp for SCHEDULED publish mode (e.g. 2026-12-28T09:00:00+05:30).",
    )
    parser.add_argument(
        "--force-run",
        action="store_true",
        help="Override IST daily lock (state/daily_lock.json) for manual retries.",
    )
    parser.add_argument(
        "--no-mock-fallback",
        action="store_true",
        help="Refuse mock mode or silent mock fallbacks; fail loudly (exit 1) on errors.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.no_mock_fallback and not args.live:
        print("ERROR: --no-mock-fallback requires --live (refusing mock run).", file=sys.stderr)
        return 1

    env_dry = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")
    mock = True if args.sample else (args.mock or (not args.live and env_dry) or (not args.live))
    if args.live and not args.sample:
        mock = False

    run_id = "_sample_dry_run" if args.sample else args.run_id
    auto_approve = args.auto_approve or args.approve or (args.sample and mock)
    publish_mode = PublishMode(args.publish_mode) if args.publish_mode else (
        PublishMode.DRY_RUN if args.sample else None
    )

    cfg = load_channel_config()
    bible = load_character_bible()
    manager = ManagerOrchestrator(config=cfg, bible=bible)

    state = manager.run(
        mock=mock,
        run_id=run_id,
        from_stage=args.from_stage,
        publish_mode=publish_mode,
        auto_approve=auto_approve,
        scheduled_publish_at=args.scheduled_at,
        force_run=args.force_run,
        no_mock_fallback=args.no_mock_fallback,
    )

    print(f"Run ID:        {state.run_id}")
    print(f"Mode:          {state.mode}")
    print(f"Publish Mode:  {state.publish_mode.value}")
    print(f"Status:        {state.status.value}")
    print(f"Total Spend:   ${state.total_estimated_cost_usd:.4f} / ${state.daily_budget_usd:.2f}")
    if state.summary_markdown_path:
        print(f"Summary:       {state.summary_markdown_path}")
    if state.error_reason:
        print(f"Note/Error:    {state.error_reason}")

    if state.status in (RunStatus.PASSED, RunStatus.WAITING_APPROVAL):
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
