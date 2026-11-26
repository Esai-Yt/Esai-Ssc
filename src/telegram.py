"""Telegram notifications (secret TELEGRAM_BOT_TOKEN; chat id in config). Never fails the run.

Messages are styled HTML cards:  card("✅", "Short uploaded", [("Title", t), ("Bank", "129 fresh")], link=url)
"""
from __future__ import annotations

from html import escape

import requests

from . import config, log

LOG = log.get("telegram")
BRAND = "⚡ <b>EXAME SHAKTI</b>"
LINE = "━━━━━━━━━━━━━━"


def card(icon: str, title: str, rows: list[tuple[str, object]] | None = None,
         link: str | None = None, note: str | None = None) -> str:
    """Build one styled message: brand header, bold title, labelled rows, optional link and footnote."""
    parts = [BRAND, LINE, f"{icon} <b>{escape(title)}</b>", ""]
    parts += [f"▫️ <b>{escape(k)}:</b> {escape(str(v))}" for k, v in rows or []]
    if link:
        parts += ["", f'▶️ <a href="{escape(link, quote=True)}">Video dekho</a>']
    if note:
        parts += ["", f"<i>{escape(note)}</i>"]
    return "\n".join(parts)


def notify(text: str) -> None:
    token = config.env("TELEGRAM_BOT_TOKEN", required=False)
    if not token:
        LOG.info("Telegram not configured, skipping: %s", text[:80])
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    body = {"chat_id": config.settings()["telegram"]["chat_id"], "text": text[:4000],
            "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
    try:
        r = requests.post(url, json=body, timeout=20)
        if r.status_code == 400:  # bad markup: never lose the report, resend as plain text
            body.pop("parse_mode")
            r = requests.post(url, json=body, timeout=20)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        LOG.warning("Telegram notify failed: %s", e)
