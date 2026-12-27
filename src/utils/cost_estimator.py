"""API cost estimation and daily spend budget guard."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.schemas.artifacts import ChannelConfig, PricingSettings


class BudgetExceededError(RuntimeError):
    """Raised when an estimated or accumulated API call exceeds daily_budget_usd."""


def estimate_text_cost(
    input_chars: int,
    output_chars: int,
    pricing: PricingSettings,
    mock: bool = False,
) -> float:
    if mock:
        return 0.0
    in_tokens = max(input_chars, 0) / 4.0
    out_tokens = max(output_chars, 0) / 4.0
    cost = (in_tokens / 1_000_000.0) * pricing.text_input_per_1m_usd + (
        out_tokens / 1_000_000.0
    ) * pricing.text_output_per_1m_usd
    return round(cost, 6)


def estimate_video_cost(duration_sec: float, pricing: PricingSettings, mock: bool = False) -> float:
    if mock:
        return 0.0
    return round(max(duration_sec, 0.0) * pricing.video_per_second_usd, 6)


def estimate_tts_cost(char_count: int, pricing: PricingSettings, mock: bool = False) -> float:
    if mock:
        return 0.0
    return round((max(char_count, 0) / 1000.0) * pricing.tts_per_1k_chars_usd, 6)


def estimate_image_cost(num_images: int, pricing: PricingSettings, mock: bool = False) -> float:
    if mock:
        return 0.0
    return round(max(num_images, 0) * pricing.image_per_call_usd, 6)


class BudgetGuard:
    """Tracks daily spend in runs/daily_budget.json scoped to channel timezone."""

    def __init__(self, runs_dir: Path, config: ChannelConfig) -> None:
        self.runs_dir = runs_dir
        self.config = config
        self.path = runs_dir / "daily_budget.json"
        self.tz = ZoneInfo(config.channel.timezone)

    def _today(self) -> str:
        return datetime.now(self.tz).strftime("%Y-%m-%d")

    def _load(self) -> dict:
        today = self._today()
        if not self.path.exists():
            return {"date": today, "spent_usd": 0.0, "entries": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"date": today, "spent_usd": 0.0, "entries": []}
        if data.get("date") != today:
            return {"date": today, "spent_usd": 0.0, "entries": []}
        return data

    def _save(self, data: dict) -> None:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def get_daily_spend(self) -> float:
        return round(float(self._load().get("spent_usd", 0.0)), 6)

    def get_status(self) -> dict:
        data = self._load()
        spent = round(float(data.get("spent_usd", 0.0)), 4)
        cap = float(self.config.channel.daily_budget_usd)
        return {
            "date": data["date"],
            "timezone": self.config.channel.timezone,
            "spent_usd": spent,
            "daily_budget_usd": cap,
            "remaining_usd": round(max(cap - spent, 0.0), 4),
            "utilization_pct": round((spent / cap * 100.0) if cap > 0 else 100.0, 2),
        }

    def can_afford(self, estimated_cost_usd: float, mock: bool = False) -> bool:
        if mock or estimated_cost_usd <= 0:
            return True
        spent = self.get_daily_spend()
        return (spent + estimated_cost_usd) <= self.config.channel.daily_budget_usd + 1e-9

    def assert_can_afford(self, estimated_cost_usd: float, reason: str, mock: bool = False) -> None:
        if not self.can_afford(estimated_cost_usd, mock=mock):
            spent = self.get_daily_spend()
            cap = self.config.channel.daily_budget_usd
            raise BudgetExceededError(
                f"Daily budget cap reached before '{reason}': "
                f"spent=${spent:.4f} + next=${estimated_cost_usd:.4f} > cap=${cap:.2f}"
            )

    def record_spend(
        self,
        amount_usd: float,
        run_id: str,
        stage: str,
        detail: str = "",
        mock: bool = False,
    ) -> float:
        if mock or amount_usd <= 0:
            return self.get_daily_spend()
        data = self._load()
        data["spent_usd"] = round(float(data.get("spent_usd", 0.0)) + amount_usd, 6)
        data.setdefault("entries", []).append(
            {
                "run_id": run_id,
                "stage": stage,
                "amount_usd": round(amount_usd, 6),
                "detail": detail,
                "ts": datetime.now(self.tz).isoformat(),
            }
        )
        self._save(data)
        return data["spent_usd"]
