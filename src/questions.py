"""Question supply from the Cloudflare research worker (D1 bank).

The worker only hands out *verified* questions that were never published.
Flow per video:  reserve()  ->  build & upload  ->  mark_used()  (or release() on failure)
Duplicates are impossible: every question has a unique hash id in D1 and a
published question is never handed out again.
"""
from __future__ import annotations

import requests

from . import config, log
from .utils import retry

LOG = log.get("questions")


def _url(path: str) -> str:
    return config.settings()["ai"]["worker_url"].rstrip("/") + path


def _headers() -> dict:
    return {"x-key": config.env("AI_WORKER_KEY")}


@retry(times=3, delay=5)
def _post(path: str, payload: dict, timeout: int = 60) -> dict:
    r = requests.post(_url(path), json=payload, headers=_headers(), timeout=timeout)
    r.raise_for_status()
    return r.json()


@retry(times=3, delay=5)
def stats() -> dict:
    r = requests.get(_url("/stats"), headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def _valid(q: dict) -> bool:
    opts = q.get("options") or []
    return (
        bool(str(q.get("question", "")).strip())
        and len(opts) == 4
        and all(str(o).strip() for o in opts)
        and isinstance(q.get("answer"), int)
        and 0 <= q["answer"] <= 3
    )


def reserve(count: int) -> list[dict]:
    qs = [q for q in _post("/next", {"n": count}).get("questions", []) if _valid(q)]
    if len(qs) < count:
        release(qs)
        raise RuntimeError(f"Bank has only {len(qs)} fresh questions, need {count}. Research will refill tonight.")
    LOG.info("Reserved %d questions: %s", len(qs), ", ".join(f"{q['subject']}" for q in qs))
    return qs


def reserve_plan(plan: list[tuple[str, int]]) -> list[dict]:
    """Exact questions per subject in the given order (exam-pattern mock). Empty list if the bank can't fill it."""
    payload = {"n": sum(c for _, c in plan), "plan": [{"subject": s, "count": c} for s, c in plan]}
    qs = _post("/next", payload, timeout=120).get("questions", [])
    good = [q for q in qs if _valid(q)]
    if len(good) < payload["n"]:
        release(qs)
        return []
    order = {s: i for i, (s, _) in enumerate(plan)}
    good.sort(key=lambda q: order.get(q["subject"], 99))  # keep exam section order
    LOG.info("Reserved mock: %s", ", ".join(f"{s} {c}" for s, c in plan))
    return good


def mark_used(questions: list[dict], video_id: str) -> None:
    _post("/used", {"ids": [q["id"] for q in questions], "video": video_id})


def release(questions: list[dict]) -> None:
    if not questions:
        return
    try:
        _post("/release", {"ids": [q["id"] for q in questions]})
    except Exception as e:  # noqa: BLE001  (stale reservations auto-release after 6 h anyway)
        LOG.warning("Could not release questions: %s", e)


def focus() -> dict:
    """Nearest upcoming SSC exam, e.g. {'exam': 'SSC CHSL', 'label': 'CHSL 2026', 'daysLeft': 8}."""
    try:
        r = requests.get(_url("/focus"), headers=_headers(), timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        LOG.warning("Focus lookup failed: %s", e)
        return {"exam": "SSC", "label": "SSC", "daysLeft": None}
