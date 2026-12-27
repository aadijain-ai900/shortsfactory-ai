"""Pluggable Boss notification interface (Webhook / Telegram / Discord)."""

from __future__ import annotations

import os
from typing import Any

import httpx

from src.utils.config import redact_secrets


class Notifier:
    """Sends pipeline alerts strictly using env-configured webhook/bot URLs."""

    def __init__(self) -> None:
        self.webhook_url = os.environ.get("NOTIFIER_WEBHOOK_URL", "").strip()
        self.telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.discord_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

    @property
    def enabled_channels(self) -> list[str]:
        channels: list[str] = []
        if self.webhook_url:
            channels.append("webhook")
        if self.telegram_token and self.telegram_chat_id:
            channels.append("telegram")
        if self.discord_url:
            channels.append("discord")
        return channels

    def send(
        self,
        event: str,
        title: str,
        body: str,
        run_id: str,
        metadata: dict[str, Any] | None = None,
        mock: bool = False,
    ) -> dict[str, Any]:
        safe_title = redact_secrets(title)
        safe_body = redact_secrets(body)
        if mock or not self.enabled_channels:
            return {
                "sent": False,
                "reason": "mock_mode" if mock else "no_channels_configured",
                "channels": self.enabled_channels,
                "event": event,
                "title": safe_title,
            }

        results: dict[str, str] = {}
        payload = {
            "event": event,
            "run_id": run_id,
            "title": safe_title,
            "body": safe_body,
            "metadata": metadata or {},
        }
        with httpx.Client(timeout=10.0) as client:
            if self.webhook_url:
                try:
                    r = client.post(self.webhook_url, json=payload)
                    results["webhook"] = f"http_{r.status_code}"
                except Exception as exc:
                    results["webhook"] = f"error:{type(exc).__name__}"

            if self.discord_url:
                try:
                    r = client.post(
                        self.discord_url,
                        json={"content": f"**[{event}] {safe_title}** (`{run_id}`)\n{safe_body}"},
                    )
                    results["discord"] = f"http_{r.status_code}"
                except Exception as exc:
                    results["discord"] = f"error:{type(exc).__name__}"

            if self.telegram_token and self.telegram_chat_id:
                try:
                    tg_url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
                    r = client.post(
                        tg_url,
                        json={
                            "chat_id": self.telegram_chat_id,
                            "text": f"[{event}] {safe_title} ({run_id})\n{safe_body}",
                        },
                    )
                    results["telegram"] = f"http_{r.status_code}"
                except Exception as exc:
                    results["telegram"] = f"error:{type(exc).__name__}"

        return {"sent": True, "channels": results, "event": event}
