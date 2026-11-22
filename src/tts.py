"""Hindi voice with OmniVoice, one consistent channel voice for every video.

Voice priority:
  1. assets/voice/voice.pt           (saved clone prompt, reused every run)
  2. assets/voice/ref.wav + ref.txt  (your own 3-10 s Hindi clip -> cloned once)
  3. none: a voice is designed once from config (instruct + seed), saved as
     voice.pt and committed back, so all future videos keep the same voice.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
import torch

from . import config, log

LOG = log.get("tts")
SR = 24000
REF_LINE = "नमस्ते दोस्तों, आज हम एस एस सी परीक्षा के महत्वपूर्ण सवालों का अभ्यास करेंगे।"

_model = None
_prompt = None


def _load():
    global _model, _prompt
    if _model is not None:
        return
    from omnivoice import OmniVoice, VoiceClonePrompt

    cfg = config.settings()["tts"]
    torch.set_num_threads(max(1, torch.get_num_threads()))
    LOG.info("Loading %s on CPU ...", cfg["model"])
    _model = OmniVoice.from_pretrained(cfg["model"], device_map="cpu", dtype=torch.float32)

    voice_pt = config.VOICE_DIR / "voice.pt"
    ref_wav, ref_txt = config.VOICE_DIR / "ref.wav", config.VOICE_DIR / "ref.txt"
    config.VOICE_DIR.mkdir(parents=True, exist_ok=True)

    if voice_pt.exists():
        _prompt = VoiceClonePrompt.load(str(voice_pt))
        LOG.info("Using saved channel voice")
        return
    if not ref_wav.exists():
        LOG.info("No channel voice yet, designing one (seed %s)", cfg["design_seed"])
        torch.manual_seed(cfg["design_seed"])
        audio = _model.generate(text=REF_LINE, language="hi", instruct=cfg["design_instruct"])[0]
        sf.write(ref_wav, audio, SR)
        ref_txt.write_text(REF_LINE, encoding="utf-8")
    text = ref_txt.read_text(encoding="utf-8").strip() if ref_txt.exists() else None
    _prompt = _model.create_voice_clone_prompt(ref_audio=str(ref_wav), ref_text=text)
    _prompt.save(str(voice_pt))
    LOG.info("Channel voice saved to %s", voice_pt.relative_to(config.ROOT))


def speak(text: str, out: Path) -> float:
    """Write `text` as speech to `out` (wav). Returns duration in seconds."""
    _load()
    cfg = config.settings()["tts"]
    audio = _model.generate(
        text=text,
        language="hi",
        voice_clone_prompt=_prompt,
        speed=cfg.get("speed", 1.0),
        num_step=cfg.get("num_step", 16),
    )[0]
    audio = np.asarray(audio, dtype=np.float32)
    peak = float(np.abs(audio).max()) or 1.0
    audio = audio / peak * 0.9                       # even loudness
    sf.write(out, audio, SR)
    return len(audio) / SR
