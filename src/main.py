"""Autopilot entry point.

  python -m src.main short      # one-question Short (vertical)
  python -m src.main long       # real exam-pattern mock test (horizontal)
  python -m src.main insights   # self-upgrade: send channel performance to research worker
  python -m src.main weekly     # Monday report on Telegram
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


# Rotated per video so titles and endings never repeat word-for-word.
SHORT_TITLES = [
    "{s} का ज़रूरी सवाल #{n} 🎯 | {e} Special | SSC #shorts",
    "क्या आप 10 सेकंड में बता सकते हैं? {s} #{n} | {e} #shorts",
    "{e} में आ सकता है ये {s} प्रश्न! #{n} ⚡ #shorts",
    "{s} Quick Quiz #{n} 🧠 | {e} 2026-27 तैयारी #shorts",
    "90% छात्र यहाँ गलती करते हैं 😮 {s} #{n} | {e} #shorts",
    "रोज़ का एक सवाल #{n} | {s} | {e} Practice #shorts",
]
SHORT_OUTROS = [
    "ऐसे ही रोज़ के प्रश्नों के लिए चैनल को सब्सक्राइब करें।",
    "सही जवाब दिया? कमेंट में बताइए, और कल फिर मिलते हैं।",
    "अपने दोस्त को भेजिए जो SSC की तैयारी कर रहा है।",
    "रोज़ एक सवाल, और परीक्षा में पक्का फायदा। सब्सक्राइब करें।",
    "आपका जवाब क्या था? नीचे लिखिए, हम पढ़ते हैं।",
]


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
    render.set_theme(n)
    outro = SHORT_OUTROS[n % len(SHORT_OUTROS)]
    segs = _question_segments(q, "short", f"#{n}", None, cfg["think_seconds"], work, "s", fx, outro)
    out = video.build(segs, work / "short.mp4", work, render.SIZES["short"], fx["music"])
    subj = q.get("subject", "GK")
    meta = {
        "title": SHORT_TITLES[n % len(SHORT_TITLES)].format(s=SUBJECT_HI.get(subj, subj), n=n, e=f["label"]),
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


def _pick_mock(f: dict) -> tuple[str, dict, list[dict], list[tuple[str, int]], bool]:
    """Choose today's exam (nearest exam every other day, others in rotation) and reserve its questions.
    Full-length mock when the bank allows it; otherwise the same pattern at half / quarter length (mini mock)."""
    mocks = config.settings()["mocks"]
    day = _state().get("long", 0)
    others = [e for e in mocks if e != f.get("exam")]
    exam = f.get("exam") if f.get("exam") in mocks and day % 2 == 0 else others[(day // 2) % len(others)]
    for scale in (1, 0.5, 0.25):
        for name in [exam] + [e for e in mocks if e != exam]:
            pattern = mocks[name]
            plan = [(sub, max(1, round(int(n) * scale))) for sub, n in pattern["sections"]]
            qs = questions.reserve_plan(plan)
            if qs:
                return name, pattern, qs, plan, scale == 1
    raise RuntimeError("Bank too small even for a mini mock. Research will refill tonight.")


def _mock_question(q: dict, label: str, think: int, reveal: float, work: Path, tag: str, fx: dict) -> list[video.Segment]:
    """Exam-style: question + options on screen with a running timer, then answer + short explanation."""
    folder = work / f"{tag}_t"
    folder.mkdir(exist_ok=True)
    fps = 4
    for fr in range(think * fps):
        render.question_slide(q, "long", label, folder / f"{fr:04d}.jpg", remaining=think - fr / fps, total=think)
    exp = speech.clean(q.get("explanation") or "")[:260]
    ans = render.question_slide(q, "long", label, work / f"{tag}_a.jpg", reveal=True, explanation=exp)
    return [video.Segment(frames=folder, frames_fps=fps, seconds=float(think), sfx=fx["pop"], fade_in=0.25),
            video.Segment(image=ans, seconds=reveal, sfx=fx["correct"])]


def make_long(work: Path, fx: dict, f: dict) -> tuple[Path, dict, list[dict], Path]:
    cfg = config.settings()["long"]
    exam, pattern, qs, plan, full = _pick_mock(f)
    count = len(qs)
    n = _state()["long"] + 1
    render.set_theme(n + 3)
    label = pattern["label"]
    kind_hi = "फुल मॉक टेस्ट" if full else "मिनी मॉक टेस्ट"
    kind_en = "Full Mock Test" if full else "Mini Mock Test"
    real_total = sum(int(c) for _, c in pattern["sections"])
    minutes = round(pattern["minutes"] * count / real_total)
    days = f.get("daysLeft") if f.get("exam") == exam else None

    segs: list[video.Segment] = []
    near = f"परीक्षा में सिर्फ {days} दिन बचे हैं, " if days and days > 0 else ""
    sections_hi = ", ".join(f"{SUBJECT_HI.get(s, s)} के {c}" for s, c in plan)
    intro = (f"नमस्ते दोस्तों! एग्जाम शक्ति में आपका स्वागत है। आज है {label} {kind_hi} नंबर {n}। {near}"
             f"बिल्कुल असली परीक्षा के पैटर्न पर कुल {count} प्रश्न: {sections_hi}। "
             f"समय {minutes} मिनट, मार्किंग {pattern['marking'].replace('/', 'और')}। "
             "कॉपी पेन लेकर बैठिए, हर प्रश्न पर टाइमर चलेगा, ज़रूरत हो तो वीडियो रोककर हल करें। आपका टेस्ट शुरू होता है अब!")
    cover = render.title_slide("long", f"{label} {kind_en} #{n}", f"{count} प्रश्न • {minutes} मिनट • असली परीक्षा पैटर्न", work / "title.jpg")
    wav, secs = _voice(intro, work, "intro")
    segs.append(video.Segment(image=cover, audio=wav, seconds=secs, sfx=fx["riser"], fade_in=0.6, zoom=True))

    chapters, t, i = ["0:00 परिचय और पैटर्न"], sum(s.seconds for s in segs), 0
    for subject, c in plan:
        name = SUBJECT_HI.get(subject, subject)
        chapters.append(f"{_stamp(t)} {name} ({c} प्रश्न)")
        card = render.title_slide("long", f"सेक्शन: {name}", f"{c} प्रश्न • {label}", work / f"sec_{subject}.jpg")
        wav, secs = _voice(f"अब शुरू करते हैं {name} सेक्शन, {c} प्रश्न।", work, f"sec_{subject}")
        segs.append(video.Segment(image=card, audio=wav, seconds=secs, sfx=fx["riser"], fade_in=0.4, zoom=True))
        t += secs
        think = int(cfg["think_seconds"].get(subject, 10))
        for q in [q for q in qs if q["subject"] == subject]:
            i += 1
            qsegs = _mock_question(q, f"{label} • Q {i}/{count}", think, float(cfg["reveal_seconds"]), work, f"q{i:03d}", fx)
            segs += qsegs
            t += sum(s.seconds for s in qsegs)

    outro_text = (f"शाबाश, टेस्ट पूरा हुआ! {pattern['marking'].replace('/', 'और')} की मार्किंग से अपना स्कोर निकालिए "
                  "और कमेंट में ज़रूर लिखिए। पूरी आंसर की डिस्क्रिप्शन में है। रोज़ नए मॉक टेस्ट के लिए सब्सक्राइब करें।")
    end = render.title_slide("long", "आपका स्कोर कितना रहा?", f"मार्किंग {pattern['marking']} • कमेंट करें 🔔", work / "end.jpg")
    chapters.append(f"{_stamp(t)} स्कोर निकालें")
    wav, secs = _voice(outro_text, work, "outro")
    segs.append(video.Segment(image=end, audio=wav, seconds=secs + 1.5, sfx=fx["riser"], fade_in=0.4, zoom=True))

    out = video.build(segs, work / "long.mp4", work, render.SIZES["long"], fx["music"])
    subjects = [SUBJECT_HI.get(s, s) for s, _ in plan]
    hook = ("FULL MOCK", "{count} प्रश्न") if full else ("MINI MOCK", "{count} प्रश्न")
    thumb = render.thumbnail(label, n, count, days, subjects, work / "thumbnail.jpg", hook=hook, ribbon="असली परीक्षा पैटर्न")
    answers = "\n".join(f"Q{k}. ({'ABCD'[q['answer']]}) {q['options'][q['answer']]}" for k, q in enumerate(qs, 1))
    meta = {
        "title": f"{label} {kind_en} #{n} | {count} Questions | Real Exam Pattern | {exam} 2026",
        "description": (
            f"{label} {kind_hi} #{n}: असली परीक्षा पैटर्न पर {count} प्रश्न ({sections_hi}), "
            f"समय {minutes} मिनट, मार्किंग {pattern['marking']}। हर प्रश्न पर टाइमर, उत्तर और छोटी व्याख्या।\n\n"
            "⏱ Chapters\n" + "\n".join(chapters) +
            f"\n\n✅ Answer Key\n{answers}\n\nअपना स्कोर कमेंट करें! 🔔 रोज़ नया मॉक टेस्ट।" + _seo({"label": label})
        ),
        "tags": cfg["tags"] + [exam, f"{label} Mock Test"],
        "privacy": cfg["privacy"],
        "playlists": ["SSC Mock Tests | Real Exam Pattern", f"{label} Mock Tests"],
    }
    return out, meta, qs, thumb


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
        telegram.notify(telegram.card("✅", f"{kind.upper()} upload ho gaya",
                                      [("Title", meta["title"]), ("Bank", f"{left} fresh questions")],
                                      link=f"https://youtu.be/{vid}"))
    except Exception as e:
        questions.release(qs)
        LOG.error("Run failed: %s", traceback.format_exc())
        telegram.notify(telegram.card("❌", f"{kind.upper()} fail hua", [("Error", str(e)[:500])],
                                      note="Questions wapas bank me release kar diye gaye."))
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
        telegram.notify(telegram.card("📡", "Teacher tracking", [("Naye topics research ko", len(trends))]))
        return
    avg = {s: sum(v) / len(v) for s, v in totals.items()}
    overall = sum(avg.values()) / len(avg) or 1
    weights = {s: round(max(0.5, min(2.0, a / overall)), 2) for s, a in avg.items()}
    questions._post("/weights", {"weights": weights})
    bank = questions.stats()
    rows = [(s, f"avg {int(avg[s])} views → weight {w}") for s, w in weights.items()]
    rows += [("Teacher topics", len(trends)), ("Bank", f"{bank.get('fresh')} fresh / {bank.get('published')} published")]
    telegram.notify(telegram.card("📈", "Daily insights", rows))


def weekly() -> None:
    """Monday report on Telegram: last 7 days of uploads, views, best video, channel and bank totals."""
    from datetime import datetime, timedelta, timezone

    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")
    week = [v for v in youtube.recent_stats(50) if v["published"] >= since]
    ch = youtube.channel_stats()
    bank = questions.stats()
    subjects = ", ".join(f"{b['subject']} {b['fresh']}" for b in bank.get("bySubject", []))
    rows = [
        ("Account", config.settings()["telegram"].get("report_email", "")),
        ("Is hafte videos", len(week)),
        ("Is hafte views", sum(v["views"] for v in week)),
        ("Likes / comments", f"{sum(v['likes'] for v in week)} / {sum(v['comments'] for v in week)}"),
        ("Subscribers", ch["subscriberCount"]),
        ("Channel total views", ch["viewCount"]),
        ("Bank", f"{bank.get('fresh')} fresh / {bank.get('published')} published"),
        ("Fresh by subject", subjects),
    ]
    best = max(week, key=lambda v: v["views"], default=None)
    if best:
        rows.append(("Best video", f"{best['title']} ({best['views']} views)"))
    telegram.notify(telegram.card("🗓", "Weekly report", rows,
                                  link=f"https://youtu.be/{best['id']}" if best else None,
                                  note="Har Monday subah 9 baje automatic."))


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("short", "long"):
        produce(cmd)
    elif cmd == "insights":
        try:
            backup()
        except Exception as e:  # noqa: BLE001
            LOG.error("Backup failed: %s", e)
            telegram.notify(telegram.card("⚠️", "Backup fail hua", [("Error", str(e)[:500])]))
        insights()
    elif cmd == "weekly":
        weekly()
    elif cmd == "backup":
        backup()
    elif cmd == "stats":
        print(json.dumps(questions.stats(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
