"""Loads config.yaml and environment secrets in one place."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VOICE_DIR = ROOT / "assets" / "voice"
OUTPUT = ROOT / "output"


@lru_cache(maxsize=1)
def settings() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def env(name: str, required: bool = True) -> str | None:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise RuntimeError(f"Missing required secret/env: {name}")
    return value or None
