"""Telegram notifications (secret TELEGRAM_BOT_TOKEN; chat id in config). Never fails the run."""
from __future__ import annotations

import requests

from . import config, log

LOG = log.get("telegram")


def notify(text: str) -> None:
    token = config.env("TELEGRAM_BOT_TOKEN", required=False)
    if not token:
        LOG.info("Telegram not configured, skipping: %s", text[:80])
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": config.settings()["telegram"]["chat_id"], "text": text[:4000],
                  "disable_web_page_preview": True},
            timeout=20,
        ).raise_for_status()
    except Exception as e:  # noqa: BLE001
        LOG.warning("Telegram notify failed: %s", e)
