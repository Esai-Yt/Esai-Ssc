"""Hindi explanations from the Cloudflare Worker (Workers AI).

If the worker is unreachable or AI_WORKER_KEY is missing, we fall back to the
question's own `explanation` field (or a plain answer line), so a video is
never blocked by AI.
"""
from __future__ import annotations

import re

import requests

from . import config, log
from .utils import retry

LOG = log.get("ai")


def _clean(text: str) -> str:
    text = re.sub(r"[*#_`>]+", "", text)      # strip any markdown
    text = re.sub(r"\s+", " ", text).strip()
    return text


@retry(times=3, delay=4)
def _call(path: str, payload: dict) -> str:
    url = config.settings()["ai"]["worker_url"].rstrip("/") + path
    r = requests.post(url, json=payload, headers={"x-key": config.env("AI_WORKER_KEY")}, timeout=60)
    r.raise_for_status()
    return _clean(r.json().get("text", ""))


def explain(q: dict, short: bool) -> str:
    if q.get("explanation"):
        return _clean(q["explanation"])
    if not config.env("AI_WORKER_KEY", required=False):
        return ""
    try:
        payload = {"question": q["question"], "options": q["options"], "answer": q["answer"]}
        payload["short"] = short
        text = _call("/explain", payload)
        limit = 220 if short else 420                # keep narration tight
        if len(text) > limit:
            cut = max(text.rfind("।", 0, limit), text.rfind(".", 0, limit))
            text = text[: cut + 1] if cut > 40 else text[:limit]
        return text
    except Exception as e:  # noqa: BLE001
        LOG.warning("AI explanation failed, continuing without it: %s", e)
        return ""
