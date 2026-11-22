"""Shared helpers: retry for flaky network calls, shell runner."""
from __future__ import annotations

import subprocess
import time
from functools import wraps

from . import log

LOG = log.get("utils")


def retry(times: int = 3, delay: float = 5.0):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(1, times + 1):
                try:
                    return fn(*args, **kwargs)
                except Exception as e:  # noqa: BLE001
                    if attempt == times:
                        raise
                    LOG.warning("%s failed (%s), retry %d/%d in %.0fs", fn.__name__, e, attempt, times, delay)
                    time.sleep(delay * attempt)
        return wrapper
    return deco


def run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd[:4])}...\n{result.stderr[-1500:]}")
