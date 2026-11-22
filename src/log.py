"""Tiny logger so every step prints a clear, timestamped line in Actions logs."""
import logging
import sys

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)


def get(name: str) -> logging.Logger:
    return logging.getLogger(name)
