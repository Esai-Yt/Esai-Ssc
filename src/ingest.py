"""Turn PYQ papers, answer keys, books or notes into verified bank questions.

Drop files into data/sources/ (PDF, TXT, MD) or add links (one per line) to
data/sources/urls.txt (PDF or web page). Every file/link is processed once:
its text is split into chunks, the research worker extracts MCQs from each
chunk, two other AI models cross-check every answer, and only verified,
never-seen questions enter the bank.

  python -m src.ingest
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

import requests

from . import config, log, questions, telegram

LOG = log.get("ingest")
SOURCES = config.DATA / "sources"
DONE = config.DATA / "state" / "ingested.json"
CHUNK = 5000

SUBJECT_HINTS = [
    ("Maths", r"math|गणित|quant|arithmetic"),
    ("Reasoning", r"reason|रीजनिंग|तर्क|intelligence"),
    ("English", r"english|अंग्रेज़ी|grammar|vocab"),
]


def _subject(name: str) -> str:
    for subj, pattern in SUBJECT_HINTS:
        if re.search(pattern, name, re.I):
            return subj
    return "GK"


def _pdf_text(path: Path) -> str:
    out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True)
    return out.stdout


def _fetch(url: str) -> tuple[str, str]:
    r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    if "pdf" in r.headers.get("content-type", "") or url.lower().endswith(".pdf"):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(r.content)
            f.flush()
            return _pdf_text(Path(f.name)), url
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", r.text)
    return re.sub(r"<[^>]+>", " ", html), url


def _chunks(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    paras, out, cur = text.split("\n"), [], ""
    for p in paras:
        if len(cur) + len(p) > CHUNK:
            out.append(cur)
            cur = ""
        cur += p + "\n"
    if cur.strip():
        out.append(cur)
    return [c for c in out if len(c.strip()) > 200]


def _process(title: str, text: str) -> int:
    added = 0
    for i, chunk in enumerate(_chunks(text), 1):
        try:
            res = questions._post("/ingest", {"title": title, "subject": _subject(title), "text": chunk}, timeout=300)
            added += res.get("added", 0)
            LOG.info("%s part %d: %s", title, i, res)
        except Exception as e:  # noqa: BLE001
            LOG.warning("%s part %d failed: %s", title, i, e)
    return added


def main() -> None:
    done = json.loads(DONE.read_text(encoding="utf-8")) if DONE.exists() else {}
    jobs: list[tuple[str, str, callable]] = []
    for path in sorted(SOURCES.glob("*")):
        if path.suffix.lower() in (".pdf", ".txt", ".md"):
            key = hashlib.sha1(path.read_bytes()).hexdigest()
            reader = (lambda p=path: _pdf_text(p)) if path.suffix.lower() == ".pdf" else (lambda p=path: p.read_text("utf-8", "ignore"))
            jobs.append((key, path.stem, reader))
    urls = SOURCES / "urls.txt"
    if urls.exists():
        for url in urls.read_text(encoding="utf-8").split():
            if url.startswith("http"):
                jobs.append((hashlib.sha1(url.encode()).hexdigest(), url, lambda u=url: _fetch(u)[0]))

    total = 0
    for key, title, reader in jobs:
        if key in done:
            continue
        try:
            added = _process(title[:80], reader())
            done[key] = {"title": title, "added": added}
            total += added
        except Exception as e:  # noqa: BLE001
            LOG.error("Source %s failed: %s", title, e)
    DONE.parent.mkdir(parents=True, exist_ok=True)
    DONE.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    if total:
        telegram.notify(telegram.card("📥", "Sources ingest ho gaye", [("Naye verified questions", total)]))
    LOG.info("Ingest finished: %d new questions", total)


if __name__ == "__main__":
    main()
