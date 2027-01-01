"""Manager Agent: Line-wise sequential orchestrator for ShortsFactory AI."""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any

from src.orchestrator.retry_policy import (
    AbortRequestedError,
    PausedByBossError,
    call_with_retries,
)
from src.orchestrator.state_machine import (
    DailyLockStore,
    TopicHistoryStore,
    UploadRegistry,
    build_initial_state,
    generate_run_id,
    load_run_state,
    pipeline_file_lock,
    save_run_state,
)
from src.schemas.artifacts import (
    PIPELINE_STAGES,
    ChannelConfig,
    CharacterBible,
    EditedVideoArtifact,
    PublishArtifact,
    PublishMode,
    QAReport,
    RunState,
    RunStatus,
    ScriptArtifact,
    ThumbnailArtifact,
    TopicProposal,
    VideoAndAudioArtifact,
    WorkerStatus,
    utc_now_iso,
)
from src.utils.config import (
    get_runs_dir,
    get_state_dir,
    load_channel_config,
    load_character_bible,
    redact_secrets,
    save_character_bible,
    validate_run_id,
)
from src.utils.cost_estimator import BudgetExceededError, BudgetGuard
from src.utils.logger import RunLogger
from src.utils.notifier import Notifier
from src.utils.quota_tracker import QuotaTracker, YouTubeQuotaExceededError
from src.workers import (
    qa_critic,
    script_writer,
    thumbnail_creator,
    topic_scout,
    video_creator,
    video_editor,
    video_publisher,
)


def _artifact_filename(stage: str) -> str:
    return f"{stage}_output.json"


class ManagerOrchestrator:
    """Runs all ShortsFactory AI worker agents strictly line-wise with QA gates."""

    def __init__(
        self,
        config: ChannelConfig | None = None,
        bible: CharacterBible | None = None,
        runs_dir: Path | None = None,
        state_dir: Path | None = None,
        notifier: Notifier | None = None,
    ) -> None:
        self.config = config or load_channel_config()
        self.bible = bible or load_character_bible()
        self.runs_dir = runs_dir or get_runs_dir()
        # Use tracked repo state/ by default in production, or isolated runs_dir for temp tests
        if state_dir is not None:
            self.state_dir = state_dir
        elif runs_dir is not None:
            self.state_dir = runs_dir / "_state"
        else:
            self.state_dir = get_state_dir()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.budget = BudgetGuard(self.runs_dir, self.config)
        self.quota = QuotaTracker(self.runs_dir, self.config.youtube)
        self.daily_lock = DailyLockStore(self.state_dir)
        self.topics = TopicHistoryStore(
            self.runs_dir,
            state_dir=self.state_dir,
            dedup_days=self.config.channel.topic_dedup_days,
        )
        self.uploads = UploadRegistry(self.runs_dir)
        self.notifier = notifier or Notifier()

    def _load_artifact_json(self, run_dir: Path, stage: str) -> dict[str, Any] | None:
        path = run_dir / _artifact_filename(stage)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_artifact_json(self, run_dir: Path, stage: str, data: dict[str, Any]) -> Path:
        path = run_dir / _artifact_filename(stage)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    def _write_summary(self, run_dir: Path, state: RunState) -> Path:
        lines = [
            f"# ShortsFactory AI Daily Summary — `{state.run_id}`",
            "",
            f"- **Mode:** `{state.mode}`",
            f"- **Publish Mode:** `{state.publish_mode.value}`",
            f"- **Final Status:** `{state.status.value}`",
            f"- **Total Estimated Spend:** `${state.total_estimated_cost_usd:.4f}` / `${state.daily_budget_usd:.2f}`",
            f"- **Updated At:** `{state.updated_at}`",
            "",
            "## Line-Wise Stage Results",
            "",
            "| # | Stage | Status | Attempts | Elapsed (s) | Cost (USD) |",
            "|---|---|---|---|---|---|",
        ]
        for stage in PIPELINE_STAGES:
            w = state.workers.get(stage)
            if not w:
                continue
            lines.append(
                f"| {w.order} | {w.display_name} (`{stage}`) | `{w.status.value}` | "
                f"{w.attempts} | {w.elapsed_sec:.2f} | `${w.estimated_cost_usd:.4f}` |"
            )
        failed_stage = state.current_stage or next(
            (s for s in PIPELINE_STAGES if state.workers.get(s) and state.workers[s].status == WorkerStatus.FAILED),
            None,
        )
        if state.status in (RunStatus.FAILED, RunStatus.HALTED_BUDGET, RunStatus.HALTED_QUOTA) and failed_stage:
            lines.extend(["", f"- **Failed Stage:** `{failed_stage}`"])
        if state.error_reason:
            lines.extend(["", f"> **Halted / Error Reason:** {redact_secrets(state.error_reason)}"])
        summary_path = run_dir / "daily_summary.md"
        summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        state.summary_markdown_path = str(summary_path)
        return summary_path

    def _check_boss_flags(self, run_dir: Path, state: RunState) -> RunState:
        """Reload external pause/abort flags set via Boss Control Center dashboard."""
        state_path = run_dir / "state.json"
        if state_path.exists():
            latest = load_run_state(run_dir)
            state.paused = latest.paused
            state.abort_requested = latest.abort_requested
            state.boss_approved_script = latest.boss_approved_script
            state.boss_approved_publish = latest.boss_approved_publish
            state.scheduled_publish_at = latest.scheduled_publish_at
        if state.abort_requested:
            raise AbortRequestedError("Run aborted by Boss.")
        if state.paused:
            raise PausedByBossError("Run paused by Boss.")
        return state

    def run(
        self,
        *,
        mock: bool = True,
        run_id: str | None = None,
        from_stage: str | None = None,
        publish_mode: PublishMode | None = None,
        auto_approve: bool = False,
        scheduled_publish_at: str | None = None,
        use_lock: bool = True,
        force_run: bool = False,
        no_mock_fallback: bool = False,
    ) -> RunState:
        if from_stage and from_stage not in PIPELINE_STAGES:
            raise ValueError(f"Unknown stage '{from_stage}'. Valid: {PIPELINE_STAGES}")
        if no_mock_fallback and mock:
            raise ValueError("Refusing mock execution because --no-mock-fallback is active.")

        chosen_mode = "mock" if mock else "live"
        eff_publish_mode = publish_mode or (
            PublishMode.DRY_RUN if mock and publish_mode is None else self.config.channel.publish_mode
        )
        target_run_id = validate_run_id(
            run_id or generate_run_id(self.runs_dir, self.config.channel.timezone)
        )
        run_dir = self.runs_dir / target_run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        # IST daily lock check: guarantee at most ONE live Short per IST day unless force_run=True
        if (not mock) and (not from_stage) and (not force_run) and self.daily_lock.is_locked_today(self.config.channel.timezone):
            state = build_initial_state(
                run_id=target_run_id,
                mode=chosen_mode,
                publish_mode=eff_publish_mode,
                daily_budget_usd=self.config.channel.daily_budget_usd,
            )
            lock_info = self.daily_lock.load()
            state.status = RunStatus.PASSED
            state.error_reason = (
                f"Skipped cleanly: IST daily lock already satisfied for "
                f"{lock_info.get('last_success_date_ist')} (run={lock_info.get('last_run_id')}). "
                f"Pass --force-run to override."
            )
            self._write_summary(run_dir, state)
            save_run_state(run_dir, state)
            return state

        def _execute() -> RunState:
            logger = RunLogger(run_dir, target_run_id)
            state_path = run_dir / "state.json"
            if state_path.exists() and from_stage:
                state = load_run_state(run_dir)
                state.mode = chosen_mode
                state.publish_mode = eff_publish_mode
                state.paused = False
                state.abort_requested = False
                state.error_reason = None
                if auto_approve:
                    state.boss_approved_publish = True
                if scheduled_publish_at:
                    state.scheduled_publish_at = scheduled_publish_at
            else:
                state = build_initial_state(
                    run_id=target_run_id,
                    mode=chosen_mode,
                    publish_mode=eff_publish_mode,
                    daily_budget_usd=self.config.channel.daily_budget_usd,
                )
                if auto_approve:
                    state.boss_approved_publish = True
                if scheduled_publish_at:
                    state.scheduled_publish_at = scheduled_publish_at

            state.status = RunStatus.RUNNING
            save_run_state(run_dir, state)
            logger.log(
                "run_started",
                level="INFO",
                message=f"Manager started {target_run_id} ({chosen_mode}, publish={eff_publish_mode.value})",
                data={"from_stage": from_stage, "auto_approve": auto_approve, "no_mock_fallback": no_mock_fallback},
            )
            self.notifier.send(
                event="run_started",
                title="ShortsFactory AI Run Started",
                body=f"Mode: {chosen_mode} | Publish: {eff_publish_mode.value}",
                run_id=target_run_id,
                mock=mock,
            )

            start_idx = PIPELINE_STAGES.index(from_stage) if from_stage else 0
            context: dict[str, Any] = self._hydrate_context(run_dir, start_idx)

            try:
                for idx in range(start_idx, len(PIPELINE_STAGES)):
                    stage = PIPELINE_STAGES[idx]
                    state = self._check_boss_flags(run_dir, state)

                    # Confirmed Boss gate: in PRIVATE_REVIEW on live runs, pause before Stage 5
                    if (
                        stage == "video_publisher"
                        and not mock
                        and state.publish_mode == PublishMode.PRIVATE_REVIEW
                        and not state.boss_approved_publish
                    ):
                        # Hard QA Gate passed through Stages 0-4 — commit topic history + IST daily lock now!
                        topic_art: TopicProposal | None = context.get("topic_scout")
                        if topic_art is not None:
                            self.topics.record(
                                run_id=state.run_id,
                                topic_id=topic_art.topic_id,
                                title=topic_art.title_idea,
                                series_name=topic_art.series_info.series_name,
                                part=topic_art.series_info.part,
                                total_parts=topic_art.series_info.total_parts,
                                premise=topic_art.hook_angle,
                                mock=False,
                            )
                            self.daily_lock.mark_success(
                                run_id=state.run_id,
                                topic_id=topic_art.topic_id,
                                tz_name=self.config.channel.timezone,
                            )
                        worker = state.workers[stage]
                        worker.status = WorkerStatus.WAITING_APPROVAL
                        worker.heartbeat_at = utc_now_iso()
                        state.current_stage = stage
                        state.status = RunStatus.WAITING_APPROVAL
                        state.error_reason = (
                            "Waiting for Boss approval before Stage 5 (video_publisher) in PRIVATE_REVIEW mode."
                        )
                        self._write_summary(run_dir, state)
                        save_run_state(run_dir, state)
                        logger.log(
                            "waiting_approval",
                            stage=stage,
                            message="Paused before Stage 5 awaiting Boss approval (daily lock + topic history recorded).",
                        )
                        self.notifier.send(
                            event="waiting_approval",
                            title="Approval Required — Ready to Publish",
                            body=f"Stages 0–4 passed Hard QA for {target_run_id}. Review and approve Stage 5.",
                            run_id=target_run_id,
                            mock=mock,
                        )
                        return state

                    self._run_stage(
                        stage=stage,
                        state=state,
                        run_dir=run_dir,
                        logger=logger,
                        context=context,
                        mock=mock,
                    )

                if not mock:
                    topic_art = context.get("topic_scout")
                    if topic_art is not None:
                        self.topics.record(
                            run_id=state.run_id,
                            topic_id=topic_art.topic_id,
                            title=topic_art.title_idea,
                            series_name=topic_art.series_info.series_name,
                            part=topic_art.series_info.part,
                            total_parts=topic_art.series_info.total_parts,
                            premise=topic_art.hook_angle,
                            mock=False,
                        )
                        self.daily_lock.mark_success(
                            run_id=state.run_id,
                            topic_id=topic_art.topic_id,
                            tz_name=self.config.channel.timezone,
                        )

                state.current_stage = None
                state.status = RunStatus.PASSED
                state.error_reason = None
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log("run_passed", message="All stages passed line-wise.")
                self.notifier.send(
                    event="run_passed",
                    title="ShortsFactory AI Run Completed",
                    body=(
                        f"Status: PASSED | Spend: ${state.total_estimated_cost_usd:.4f} | "
                        f"Mode: {chosen_mode}"
                    ),
                    run_id=target_run_id,
                    mock=mock,
                )
                return state

            except BudgetExceededError as exc:
                state.status = RunStatus.HALTED_BUDGET
                state.error_reason = str(exc)
                self._mark_current_failed(state, exc)
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log("halted_budget", stage=state.current_stage or "manager", level="ERROR", message=str(exc))
                self.notifier.send(
                    event="halted_budget",
                    title="Run Halted — Daily Budget Cap Hit",
                    body=str(exc),
                    run_id=target_run_id,
                    mock=mock,
                )
                return state

            except YouTubeQuotaExceededError as exc:
                state.status = RunStatus.HALTED_QUOTA
                state.error_reason = str(exc)
                self._mark_current_failed(state, exc)
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log("halted_quota", stage=state.current_stage or "video_publisher", level="ERROR", message=str(exc))
                self.notifier.send(
                    event="halted_quota",
                    title="Run Halted — YouTube Quota Exceeded",
                    body=str(exc),
                    run_id=target_run_id,
                    mock=mock,
                )
                return state

            except PausedByBossError as exc:
                state.status = RunStatus.PAUSED
                state.error_reason = str(exc)
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log("run_paused", stage=state.current_stage or "manager", message=str(exc))
                return state

            except AbortRequestedError as exc:
                state.status = RunStatus.ABORTED
                state.error_reason = str(exc)
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log("run_aborted", stage=state.current_stage or "manager", level="WARN", message=str(exc))
                return state

            except Exception as exc:
                state.status = RunStatus.FAILED
                state.error_reason = redact_secrets(str(exc))
                self._mark_current_failed(state, exc)
                self._write_summary(run_dir, state)
                save_run_state(run_dir, state)
                logger.log(
                    "run_failed",
                    stage=state.current_stage or "manager",
                    level="ERROR",
                    message=str(exc),
                    data={"traceback": redact_secrets(traceback.format_exc())},
                )
                self.notifier.send(
                    event="run_failed",
                    title="ShortsFactory AI Run Failed",
                    body=f"Stage: {state.current_stage} | Error: {redact_secrets(str(exc))}",
                    run_id=target_run_id,
                    mock=mock,
                )
                return state

        if use_lock:
            with pipeline_file_lock(self.runs_dir):
                return _execute()
        return _execute()

    def _mark_current_failed(self, state: RunState, exc: Exception) -> None:
        if state.current_stage and state.current_stage in state.workers:
            w = state.workers[state.current_stage]
            w.status = WorkerStatus.FAILED
            w.error_message = redact_secrets(str(exc))
            w.error_traceback = redact_secrets(traceback.format_exc())
            w.finished_at = utc_now_iso()

    def _hydrate_context(self, run_dir: Path, start_idx: int) -> dict[str, Any]:
        ctx: dict[str, Any] = {}
        stage_models = {
            "topic_scout": TopicProposal,
            "script_writer": ScriptArtifact,
            "video_creator": VideoAndAudioArtifact,
            "video_editor": EditedVideoArtifact,
            "thumbnail_creator": ThumbnailArtifact,
            "video_publisher": PublishArtifact,
        }
        for idx in range(start_idx):
            stage = PIPELINE_STAGES[idx]
            raw = self._load_artifact_json(run_dir, stage)
            if raw is None:
                raise ValueError(
                    f"Cannot resume from '{PIPELINE_STAGES[start_idx]}': "
                    f"missing upstream artifact for '{stage}' in {run_dir}."
                )
            ctx[stage] = stage_models[stage].model_validate(raw)
        return ctx

    def _run_stage(
        self,
        *,
        stage: str,
        state: RunState,
        run_dir: Path,
        logger: RunLogger,
        context: dict[str, Any],
        mock: bool,
    ) -> None:
        worker = state.workers[stage]
        worker.status = WorkerStatus.RUNNING
        worker.started_at = utc_now_iso()
        worker.heartbeat_at = utc_now_iso()
        worker.error_message = None
        worker.error_traceback = None
        worker.repair_attempts = 0
        state.current_stage = stage
        save_run_state(run_dir, state)

        t0 = time.monotonic()
        logger.log("stage_started", stage=stage, message=f"Starting {stage}")

        max_repairs = self.config.retries.schema_repair_max_attempts
        feedback: str | None = None
        last_qa: QAReport | None = None

        for repair_round in range(max_repairs + 1):
            worker.repair_attempts = repair_round

            def _invoke() -> dict[str, Any]:
                return self._invoke_worker(
                    stage=stage,
                    state=state,
                    run_dir=run_dir,
                    context=context,
                    mock=mock,
                    qa_feedback=feedback,
                )

            result_bundle, attempts = call_with_retries(
                _invoke,
                max_attempts=self.config.retries.transient_max_attempts,
                base_delay_sec=self.config.retries.transient_base_delay_sec,
            )
            worker.attempts += attempts
            artifact_obj = result_bundle["artifact"]
            prompt_text = result_bundle.get("prompt", "")
            artifact_paths = result_bundle.get("files", [])
            cost_usd = float(result_bundle.get("cost_usd", 0.0))

            artifact_dict = artifact_obj.model_dump(mode="json")
            self._save_artifact_json(run_dir, stage, artifact_dict)

            # Save cost ledger even if QA requests repair (real spend occurred)
            if cost_usd > 0:
                self.budget.record_spend(
                    cost_usd,
                    run_id=state.run_id,
                    stage=stage,
                    detail=f"round={repair_round}",
                    mock=mock,
                )
            worker.estimated_cost_usd = round(worker.estimated_cost_usd + cost_usd, 6)
            worker.prompt_input = redact_secrets(prompt_text)
            worker.output_json = artifact_dict
            worker.artifacts = [str(p) for p in artifact_paths]
            worker.heartbeat_at = utc_now_iso()

            qa_report = qa_critic.evaluate_stage(
                stage=stage,
                artifact=artifact_obj,
                config=self.config,
                runs_dir=self.runs_dir,
                topic_store=self.topics,
                upload_registry=self.uploads,
                mock=mock,
            )
            worker.qa_report = qa_report
            last_qa = qa_report

            logger.log(
                "qa_evaluated",
                stage=stage,
                level="INFO" if qa_report.passed else "WARN",
                message=f"QA Critic {'PASSED' if qa_report.passed else 'FAILED'} ({len(qa_report.blocking_issues)} blocking)",
                data=qa_report.model_dump(mode="json"),
            )

            if qa_report.passed:
                context[stage] = artifact_obj
                if stage == "video_publisher" and not mock:
                    # Advance series progress only on successful live publish
                    topic_art: TopicProposal | None = context.get("topic_scout")
                    if topic_art and topic_art.series_info.series_name == self.bible.active_series.series_name:
                        if self.bible.active_series.completed_parts < self.bible.active_series.total_parts:
                            self.bible.active_series.completed_parts = max(
                                self.bible.active_series.completed_parts,
                                topic_art.series_info.part,
                            )
                            save_character_bible(self.bible)
                worker.status = WorkerStatus.PASSED
                worker.finished_at = utc_now_iso()
                worker.elapsed_sec = round(time.monotonic() - t0, 3)
                save_run_state(run_dir, state)
                logger.log(
                    "stage_passed",
                    stage=stage,
                    message=f"{stage} passed in {worker.elapsed_sec:.2f}s (${worker.estimated_cost_usd:.4f})",
                )
                return

            feedback = "; ".join(qa_report.blocking_issues)

        # Exhausted QA repair attempts
        worker.status = WorkerStatus.FAILED
        worker.finished_at = utc_now_iso()
        worker.elapsed_sec = round(time.monotonic() - t0, 3)
        worker.error_message = (
            f"QA Critic failed after {max_repairs} repair attempts: "
            f"{'; '.join(last_qa.blocking_issues if last_qa else ['unknown'])}"
        )
        save_run_state(run_dir, state)
        raise RuntimeError(worker.error_message)

    def _invoke_worker(
        self,
        *,
        stage: str,
        state: RunState,
        run_dir: Path,
        context: dict[str, Any],
        mock: bool,
        qa_feedback: str | None,
    ) -> dict[str, Any]:
        if stage == "topic_scout":
            return topic_scout.run(
                run_id=state.run_id,
                config=self.config,
                bible=self.bible,
                topic_history=self.topics.load(),
                budget=self.budget,
                mock=mock,
                qa_feedback=qa_feedback,
            )
        if stage == "script_writer":
            return script_writer.run(
                run_id=state.run_id,
                topic=context["topic_scout"],
                config=self.config,
                bible=self.bible,
                budget=self.budget,
                mock=mock,
                qa_feedback=qa_feedback,
            )
        if stage == "video_creator":
            return video_creator.run(
                run_id=state.run_id,
                script=context["script_writer"],
                config=self.config,
                bible=self.bible,
                run_dir=run_dir,
                budget=self.budget,
                mock=mock,
                qa_feedback=qa_feedback,
            )
        if stage == "video_editor":
            return video_editor.run(
                run_id=state.run_id,
                script=context["script_writer"],
                media_artifact=context["video_creator"],
                config=self.config,
                run_dir=run_dir,
                mock=mock,
            )
        if stage == "thumbnail_creator":
            return thumbnail_creator.run(
                run_id=state.run_id,
                script=context["script_writer"],
                edited_video=context["video_editor"],
                config=self.config,
                bible=self.bible,
                run_dir=run_dir,
                budget=self.budget,
                mock=mock,
                qa_feedback=qa_feedback,
            )
        if stage == "video_publisher":
            vc_art: VideoAndAudioArtifact | None = context.get("video_creator")
            return video_publisher.run(
                run_id=state.run_id,
                script=context["script_writer"],
                edited_video=context["video_editor"],
                thumbnail=context["thumbnail_creator"],
                config=self.config,
                run_dir=run_dir,
                publish_mode=state.publish_mode,
                quota=self.quota,
                uploads=self.uploads,
                scheduled_publish_at=state.scheduled_publish_at,
                attributions=vc_art.attributions if vc_art else [],
                mock=mock,
            )
        raise ValueError(f"Unsupported stage: {stage}")
