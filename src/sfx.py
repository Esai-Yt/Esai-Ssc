"""Sound design, generated in code (no copyright issues, no downloads).

  tick    - countdown clock tick
  pop     - soft whoosh+pop when an option slides in
  correct - bright two-note chime on the answer reveal
  riser   - short intro swell for title cards
  music   - calm, loopable study pad played under the whole video (ducked under voice)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000
_rng = np.random.default_rng(42)


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def _save(x: np.ndarray, path: Path, gain: float) -> Path:
    x = x / (np.abs(x).max() or 1) * gain
    sf.write(path, np.stack([x, x], axis=1).astype(np.float32), SR)
    return path


def tick() -> np.ndarray:
    n = int(0.06 * SR)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * 2200 * t) + 0.5 * _rng.standard_normal(n)) * _env(n, 0.001, 0.012)


def pop() -> np.ndarray:
    n = int(0.35 * SR)
    noise = _rng.standard_normal(n)
    # band-limited whoosh: moving average smoothing with sweeping window
    whoosh = np.convolve(noise, np.ones(40) / 40, mode="same") * np.sin(np.linspace(0, np.pi, n)) ** 2
    t = np.arange(n) / SR
    blip = np.sin(2 * np.pi * (600 + 900 * t / t[-1]) * t) * _env(n, 0.005, 0.05)
    return 0.6 * whoosh + 0.4 * blip


def correct() -> np.ndarray:
    out = np.zeros(int(0.9 * SR))
    for start, freq in ((0.0, 880.0), (0.12, 1318.5)):          # A5 -> E6
        n = len(out) - int(start * SR)
        t = np.arange(n) / SR
        tone = (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * 2 * freq * t)) * _env(n, 0.004, 0.25)
        out[int(start * SR):] += tone
    return out


def riser() -> np.ndarray:
    n = int(1.2 * SR)
    t = np.arange(n) / SR
    sweep = np.sin(2 * np.pi * (200 * t + 400 * t ** 2))
    noise = np.convolve(_rng.standard_normal(n), np.ones(20) / 20, mode="same")
    shape = (t / t[-1]) ** 2 * np.exp(-(t - t[-1]) ** 2 / 0.02) + (t / t[-1]) ** 3
    return (0.5 * sweep + 0.5 * noise) * shape


def music(seconds: float = 32.0) -> np.ndarray:
    """Soft ambient chord pad (C - Am - F - G), 8 s per chord, seamless loop."""
    chords = [(261.6, 329.6, 392.0), (220.0, 261.6, 329.6), (174.6, 220.0, 261.6), (196.0, 246.9, 293.7)]
    per = int(seconds / len(chords) * SR)
    t = np.arange(per) / SR
    fade = np.minimum(1, np.minimum(t, t[::-1]) / 1.5)
    parts = []
    for chord in chords:
        x = sum(np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * f * 2 * t + 0.3) for f in chord)
        x += 0.4 * np.sin(2 * np.pi * chord[0] / 2 * t)             # warm bass
        parts.append(x * fade * (1 + 0.08 * np.sin(2 * np.pi * 0.25 * t)))
    return np.concatenate(parts)


GAINS = {"tick": 0.35, "pop": 0.45, "correct": 0.6, "riser": 0.45, "music": 0.5}


def ensure(workdir: Path) -> dict[str, Path]:
    """Write every effect once per run; returns name -> wav path."""
    folder = workdir / "sfx"
    folder.mkdir(parents=True, exist_ok=True)
    makers = {"tick": tick, "pop": pop, "correct": correct, "riser": riser, "music": music}
    return {name: _save(fn(), folder / f"{name}.wav", GAINS[name]) for name, fn in makers.items()}
