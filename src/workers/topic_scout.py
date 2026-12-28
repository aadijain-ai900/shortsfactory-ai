"""Stage 0: Topic & Trend Scout worker."""

from __future__ import annotations

import json
from typing import Any

from src.schemas.artifacts import ChannelConfig, CharacterBible, SeriesInfo, TopicProposal
from src.utils.cost_estimator import BudgetGuard, estimate_text_cost
from src.workers.gemini_client import GeminiClientWrapper


def _next_series_part(bible: CharacterBible, topic_history: list[dict[str, Any]]) -> SeriesInfo:
    active = bible.active_series
    past_parts = [
        int(item.get("part", 0))
        for item in topic_history
        if item.get("series_name") == active.series_name
    ]
    highest_done = max([active.completed_parts] + past_parts)
    if highest_done < active.total_parts:
        return SeriesInfo(
            series_name=active.series_name,
            part=highest_done + 1,
            total_parts=active.total_parts,
        )
    return SeriesInfo(
        series_name=f"{active.series_name} — Anthology",
        part=len(topic_history) + 1,
        total_parts=len(topic_history) + 1,
    )


def _build_mock_topic(
    run_id: str,
    config: ChannelConfig,
    bible: CharacterBible,
    topic_history: list[dict[str, Any]],
) -> TopicProposal:
    series = _next_series_part(bible, topic_history)
    if config.channel.language == "en":
        title_idea = f"Who Was Inside Empty Coach S-7? (Part {series.part})"
        hook_angle = "At 1:15 AM, Aarav realizes his window reflection moved a full second late."
    else:
        title_idea = "ट्रेन के खाली डिब्बे में कौन था?" if series.part == 1 else f"कोच S-7 का आख़िरी स्टेशन — भाग {series.part}"
        hook_angle = "रात 1:15 बजे S-7 डिब्बे में कोई नहीं था... सिवाय शीशे के।"

    slug = f"{series.series_name.lower().replace(' ', '-')}-pt{series.part}"
    return TopicProposal(
        run_id=run_id,
        topic_id=slug,
        title_idea=title_idea,
        hook_angle=hook_angle,
        series_info=series,
        language=config.channel.language,
        niche=config.channel.niche,
        keywords=["shorts", "hindi horror", "3d animation", "mystery", "train story"],
        rationale="Immediate 0-3s visual curiosity gap with recurring series cliffhanger.",
        estimated_cost_usd=0.0,
    )


def run(
    *,
    run_id: str,
    config: ChannelConfig,
    bible: CharacterBible,
    topic_history: list[dict[str, Any]],
    budget: BudgetGuard,
    mock: bool = True,
    qa_feedback: str | None = None,
) -> dict[str, Any]:
    series = _next_series_part(bible, topic_history)
    excluded = [item.get("title", "") for item in topic_history[-25:] if item.get("title")]

    prompt = (
        f"You are Topic & Trend Scout for ShortsFactory AI.\n"
        f"Niche: {config.channel.niche}\n"
        f"Language: {config.channel.language}\n"
        f"Active Series: {series.series_name} (Part {series.part} of {series.total_parts})\n"
        f"Series Logline: {bible.active_series.logline}\n"
        f"Do NOT repeat any past titles: {json.dumps(excluded, ensure_ascii=False)}\n"
        f"Return STRICT JSON matching TopicProposal with run_id='{run_id}', stage='topic_scout', "
        f"status='passed', topic_id, title_idea, hook_angle, series_info, language, niche, keywords, rationale."
    )
    if qa_feedback:
        prompt += f"\n\nREPAIR THESE QA ISSUES: {qa_feedback}"

    if mock:
        proposal = _build_mock_topic(run_id, config, bible, topic_history)
        return {
            "artifact": proposal,
            "prompt": prompt,
            "files": [],
            "cost_usd": 0.0,
        }

    if not config.is_free_mode:
        est_cost = estimate_text_cost(len(prompt), 1200, config.pricing, mock=False)
        budget.assert_can_afford(est_cost, reason="topic_scout Gemini call", mock=False)

    client = GeminiClientWrapper(config)
    raw_json, cost_usd = client.generate_json(prompt)
    if config.is_free_mode:
        cost_usd = 0.0
    raw_json["run_id"] = run_id
    raw_json["stage"] = "topic_scout"
    raw_json["estimated_cost_usd"] = cost_usd
    proposal = TopicProposal.model_validate(raw_json)
    return {
        "artifact": proposal,
        "prompt": prompt,
        "files": [],
        "cost_usd": cost_usd,
    }
