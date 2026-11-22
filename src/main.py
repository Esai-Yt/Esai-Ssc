"""Autopilot entry point.

  python -m src.main short      # one-question Short (vertical)
  python -m src.main long       # full practice set (horizontal)
  python -m src.main insights   # self-upgrade: send channel performance to research worker
  python -m src.main backup     # save the question bank into data/backup/
  python -m src.main stats      # print question-bank health
"""
from __future__ import annotations

import json
import shutil
import sys
import traceback
from pathlib import Path

from . import ai, config, log, questions, render, sfx, speech, telegram, tts, video, youtube

LOG = log.get("main")
STATE = config.ROOT / "data" / "state" / "state.json"
PAD = 0.6  # breathing room after each spoken line (s)

SUBJECT_HI = {"GK": "सामान्य ज्ञान", "Maths": "गणित", "Reasoning": "रीजनिंग", "English": "इंग्लिश"}


# ---------------- state (video counters) ----------------
def _state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"short": 0, "long": 0}


def _save_state(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1), encoding="utf-8")


# ---------------- building blocks ----------------
def _voice(text: str, work: Path, name: str) -> tuple[Path, float]:
    wav = work / f"{name}.wav"
    secs = tts.speak(text, wav)
    return wav, secs + PAD


def _countdown(q: dict, kind: str, label: str, think: int, work: Path, tag: str, fx: dict) -> list[video.Segment]:
    """Smooth timer ring: 10 frames per second, one tick SFX each second."""
    segs = []
    for sec in range(think, 0, -1):
        folder = work / f"{tag}_cd{sec}"
        folder.mkdir(exist_ok=True)
        for f in range(10):
            render.question_slide(q, kind, label, folder / f"{f:04d}.jpg", remaining=sec - f / 10, total=think)
        segs.append(video.Segment(frames=folder, frames_fps=10, seconds=1.0, sfx=fx["tick"]))
    return segs


def _question_segments(q: dict, kind: str, label: str, number: int | None, think: int,
                       work: Path, tag: str, fx: dict, outro: str = "") -> list[video.Segment]:
    """Question appears -> options slide in one by one with the voice -> countdown -> answer reveal."""
    segs: list[video.Segment] = []
    head = f"प्रश्न नंबर {number}. " if number else ""
    wav, secs = _voice(head + speech.clean(q["question"]), work, f"{tag}_q")
    img = render.question_slide(q, kind, label, work / f"{tag}_o0.jpg", show_options=0)
    segs.append(video.Segment(image=img, audio=wav, seconds=secs, sfx=fx["pop"], fade_in=0.35))
    for i in range(4):
        line = f"ऑप्शन {speech.LETTERS_HI[i]}, {speech.clean(q['options'][i])}."
        wav, secs = _voice(line, work, f"{tag}_opt{i}")
        img = render.question_slide(q, kind, label, work / f"{tag}_o{i + 1}.jpg", show_options=i + 1)
        segs.append(video.Segment(image=img, audio=wav, seconds=max(secs - 0.25, 0.8), sfx=fx["pop"]))
    segs += _countdown(q, kind, label, think, work, tag, fx)
    exp = ai.explain(q, short=(kind == "short"))
    wav, secs = _voice(speech.answer(q, exp, outro), work, f"{tag}_ans")
    img = render.question_slide(q, kind, label, work / f"{tag}_a.jpg", reveal=True, explanation=exp)
    segs.append(video.Segment(image=img, audio=wav, seconds=secs + 0.8, sfx=fx["correct"]))
    return segs


SEO_KEYWORDS = ("ssc cgl, ssc chsl, ssc mts, ssc gd, ssc practice set, ssc mock test, ssc pyq, ssc gk, "
                "ssc maths, ssc reasoning, ssc english, ssc important questions, ssc 2026, ssc 2027, "
                "एसएससी, एसएससी प्रैक्टिस सेट, एसएससी जीके, एसएससी गणित, रीजनिंग")


def _seo(f: dict) -> str:
    tag = f["label"].replace(" ", "")
    return (f"\n\n🔎 Keywords: {SEO_KEYWORDS}, {f['label'].lower()} preparation\n\n"
            f"#{tag} #SSC #SSCCGL #SSCCHSL #SSCMTS #SSCGD #SSCGK #SSCMaths #SSCReasoning #PracticeSet")


def _stamp(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


# ---------------- video types ----------------
def make_short(work: Path, fx: dict, f: dict) -> tuple[Path, dict, list[dict], None]:
    cfg = config.settings()["short"]
    qs = questions.reserve(cfg["questions"])
    q = qs[0]
    n = _state()["short"] + 1
    outro = "ऐसे ही रोज़ के प्रश्नों के लिए चैनल को सब्सक्राइब करें।"
    segs = _question_segments(q, "short", f"#{n}", None, cfg["think_seconds"], work, "s", fx, outro)
    out = video.build(segs, work / "short.mp4", work, render.SIZES["short"], fx["music"])
    subj = q.get("subject", "GK")
    meta = {
        "title": f"{SUBJECT_HI.get(subj, subj)} का ज़रूरी सवाल #{n} 🎯 | {f['label']} Special | SSC #shorts",
        "description": (
            f"{q['question']}\n\nA) {q['options'][0]}\nB) {q['options'][1]}\nC) {q['options'][2]}\nD) {q['options'][3]}\n\n"
            f"✅ उत्तर: ({'ABCD'[q['answer']]}) {q['options'][q['answer']]}\n\n"
            "रोज़ नए SSC प्रैक्टिस प्रश्न: CGL, CHSL, MTS, GD 🔔" + _seo(f) + " #shorts"
        ),
        "tags": cfg["tags"] + [subj, f["label"]],
        "privacy": cfg["privacy"],
        "playlists": [f"SSC {subj} Shorts | रोज़ का एक सवाल"],
    }
    return out, meta, qs, None


def make_long(work: Path, fx: dict, f: dict) -> tuple[Path, dict, list[dict], Path]:
    cfg = config.settings()["long"]
    count = cfg["questions"]
    qs = questions.reserve(count)
    n = _state()["long"] + 1
    title = f"{f['label']} प्रैक्टिस सेट #{n}"
    sub = f"CGL • CHSL • MTS • GD | {count} महत्वपूर्ण प्रश्न"
    days = f.get("daysLeft")
    countdown_line = f"{f['label']} परीक्षा में अब सिर्फ {days} दिन बचे हैं, इसलिए आज का सेट उसी पैटर्न पर है। " if days and days > 0 else ""

    segs: list[video.Segment] = []
    intro = (f"नमस्ते दोस्तों! एग्जाम शक्ति के प्रैक्टिस सेट नंबर {n} में आपका स्वागत है। {countdown_line}"
             f"आज हम {count} महत्वपूर्ण प्रश्न हल करेंगे। कॉपी पेन तैयार रखिए और हर प्रश्न का उत्तर टाइमर खत्म होने से पहले सोचिए।")
    thumb = render.title_slide("long", title, sub, work / "title.jpg")
    wav, secs = _voice(intro, work, "intro")
    segs.append(video.Segment(image=thumb, audio=wav, seconds=secs, sfx=fx["riser"], fade_in=0.6, zoom=True))

    chapters, t = ["0:00 परिचय"], sum(s.seconds for s in segs)
    for i, q in enumerate(qs, 1):
        chapters.append(f"{_stamp(t)} प्रश्न {i} - {SUBJECT_HI.get(q.get('subject'), q.get('subject', ''))}")
        qsegs = _question_segments(q, "long", f"प्रश्न {i}/{count}", i, cfg["think_seconds"], work, f"q{i:02d}", fx)
        segs += qsegs
        t += sum(s.seconds for s in qsegs)

    outro_text = (f"शाबाश! आपने {count} में से कितने सही किए? अपना स्कोर कमेंट में ज़रूर लिखिए। "
                  "रोज़ नए प्रैक्टिस सेट के लिए चैनल को सब्सक्राइब करें और बेल आइकन दबाएँ।")
    end = render.title_slide("long", "आपका स्कोर कितना रहा?", "कमेंट में लिखें • सब्सक्राइब करें 🔔", work / "end.jpg")
    chapters.append(f"{_stamp(t)} स्कोर और अगला सेट")
    wav, secs = _voice(outro_text, work, "outro")
    segs.append(video.Segment(image=end, audio=wav, seconds=secs + 1.5, sfx=fx["riser"], fade_in=0.4, zoom=True))

    out = video.build(segs, work / "long.mp4", work, render.SIZES["long"], fx["music"])
    subjects = list(dict.fromkeys(SUBJECT_HI.get(q.get("subject"), q.get("subject", "")) for q in qs))
    cover = render.thumbnail(f["label"], n, count, days, subjects, work / "thumbnail.jpg")
    answers = "\n".join(f"Q{i}. ({'ABCD'[q['answer']]}) {q['options'][q['answer']]}" for i, q in enumerate(qs, 1))
    meta = {
        "title": f"{f['label']} Practice Set #{n} | {count} Most Important Questions | SSC CGL CHSL MTS GD",
        "description": (
            f"{title}: SSC CGL, CHSL, MTS और GD के लिए {count} चुनिंदा प्रश्न (PYQ पैटर्न), "
            "हर प्रश्न के साथ टाइमर और आसान व्याख्या।\n\n⏱ Chapters\n" + "\n".join(chapters) +
            f"\n\n✅ Answer Key\n{answers}\n\nअपना स्कोर कमेंट करें! 🔔 रोज़ नया प्रैक्टिस सेट।" + _seo(f)
        ),
        "tags": cfg["tags"] + [f["label"]],
        "privacy": cfg["privacy"],
        "playlists": ["SSC Practice Sets | CGL CHSL MTS GD", f"{f['label']} Special Practice Sets"],
    }
    return out, meta, qs, cover


# ---------------- commands ----------------
def produce(kind: str) -> None:
    work = config.OUTPUT / kind
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    qs: list[dict] = []
    try:
        fx = sfx.ensure(work)
        f = questions.focus()
        maker = make_short if kind == "short" else make_long
        out, meta, qs, thumb = maker(work, fx, f)
        vid = youtube.upload(out, meta["title"], meta["description"], meta["tags"], meta["privacy"], thumb)
        questions.mark_used(qs, vid)
        s = _state()
        s[kind] += 1
        playlists = s.setdefault("playlists", {})
        for name in meta["playlists"]:
            youtube.add_to_playlist(vid, name, "रोज़ नए SSC प्रैक्टिस प्रश्न - CGL, CHSL, MTS, GD", playlists)
        _save_state(s)
        left = questions.stats().get("fresh")
        telegram.notify(f"✅ {kind.upper()} uploaded\n{meta['title']}\nhttps://youtu.be/{vid}\n📚 Bank: {left} fresh questions")
    except Exception as e:
        questions.release(qs)
        LOG.error("Run failed: %s", traceback.format_exc())
        telegram.notify(f"❌ {kind.upper()} failed: {str(e)[:500]}")
        raise


def backup() -> None:
    """Nightly backup of the whole question bank + research settings into the repo."""
    import requests

    r = requests.get(config.settings()["ai"]["worker_url"].rstrip("/") + "/export",
                     headers={"x-key": config.env("AI_WORKER_KEY")}, timeout=120)
    r.raise_for_status()
    data = r.json()
    path = config.DATA / "backup" / "bank.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    LOG.info("Backup saved: %d questions", len(data.get("questions", [])))


def insights() -> None:
    """Nightly self-upgrade:
    1. Track famous SSC teachers' newest video topics -> tonight's research follows them.
    2. Weight subjects by our own average views -> research leans into what works."""
    s = _state()
    trends = youtube.teacher_trends(config.settings().get("teachers", []), s.setdefault("teacher_channels", {}))
    _save_state(s)
    if trends:
        questions._post("/trends", {"items": trends[:40]})
        LOG.info("Sent %d teacher topics to research", len(trends))
    stats = youtube.recent_stats(50)
    totals: dict[str, list[int]] = {}
    for v in stats:
        for subj in SUBJECT_HI:
            if subj in v["tags"] or SUBJECT_HI[subj] in v["title"]:
                totals.setdefault(subj, []).append(v["views"])
    if not totals:
        LOG.info("Not enough view data for weights yet")
        telegram.notify(f"📡 Teacher tracking: {len(trends)} new topics sent to research")
        return
    avg = {s: sum(v) / len(v) for s, v in totals.items()}
    overall = sum(avg.values()) / len(avg) or 1
    weights = {s: round(max(0.5, min(2.0, a / overall)), 2) for s, a in avg.items()}
    questions._post("/weights", {"weights": weights})
    bank = questions.stats()
    telegram.notify("📈 Daily insights\n" + "\n".join(f"{s}: avg {int(avg[s])} views → weight {w}" for s, w in weights.items())
                    + f"\n📡 Teacher topics tracked: {len(trends)}"
                    + f"\n📚 Bank: {bank.get('fresh')} fresh / {bank.get('published')} published")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("short", "long"):
        produce(cmd)
    elif cmd == "insights":
        try:
            backup()
        except Exception as e:  # noqa: BLE001
            LOG.error("Backup failed: %s", e)
            telegram.notify(f"⚠️ Backup failed: {e}")
        insights()
    elif cmd == "backup":
        backup()
    elif cmd == "stats":
        print(json.dumps(questions.stats(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
