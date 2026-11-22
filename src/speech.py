"""Turn on-screen text into clean spoken Hindi for the TTS."""
from __future__ import annotations

import re

LETTERS_HI = ["ए", "बी", "सी", "डी"]

_REPLACE = [
    (r"\bSSC\b", "एस एस सी"), (r"\bCGL\b", "सी जी एल"), (r"\bCHSL\b", "सी एच एस एल"),
    (r"\bMTS\b", "एम टी एस"), (r"\bGD\b", "जी डी"), (r"\bGK\b", "जी के"),
    (r"%", " प्रतिशत"), (r"=", " बराबर "), (r"₹\s*", "रुपये "), (r"\+", " प्लस "),
    (r"(?<=\d)\s*[x×]\s*(?=\d)", " गुणा "), (r"÷", " भाग "), (r"√", "वर्गमूल "),
    (r"\?", "?"), (r"[_*#`|•]", " "),
]


def clean(text: str) -> str:
    text = str(text)
    for pattern, repl in _REPLACE:
        text = re.sub(pattern, repl, text)
    return re.sub(r"\s+", " ", text).strip()


def ask(q: dict, number: int | None = None) -> str:
    head = f"प्रश्न नंबर {number}. " if number else ""
    opts = " ".join(f"ऑप्शन {LETTERS_HI[i]}, {clean(o)}." for i, o in enumerate(q["options"]))
    return f"{head}{clean(q['question'])} {opts}"


def answer(q: dict, explanation: str, outro: str = "") -> str:
    i = q["answer"]
    text = f"सही उत्तर है ऑप्शन {LETTERS_HI[i]}, {clean(q['options'][i])}."
    if explanation:
        text += " " + clean(explanation)
    if outro:
        text += " " + outro
    return text
