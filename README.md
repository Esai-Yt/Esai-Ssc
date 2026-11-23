# Esai-Ssc · Exame Shakti Autopilot

Fully automatic SSC (CGL · CHSL · MTS · GD) practice-question channel.
Research, scripting, Hindi voice, motion graphics, upload, playlists and reports run on their own every day.

## Daily schedule (IST)

| Time | Job | What happens |
|---|---|---|
| 00:00 | Insights | Backup of the question bank, famous SSC teachers tracked, subject performance → research weights |
| 00:30 | Ingest | New PYQ papers / answer keys / books in `data/sources/` turned into questions |
| 05:30–09:00 | Research (Cloudflare + free OpenRouter models) | Every 30 min, right after the daily free-AI reset: PYQ-pattern MCQs written, answers cross-checked by 2 more AI models, only verified & new ones saved |
| 08:00 | Short | 1 question · options animate in · timer · answer + explanation |
| 13:00 | Short | 〃 |
| 17:00 | Mock Test | Real exam pattern (CHSL/CGL 100 Q, MTS 90, GD 80), section-wise with timer, answer + explanation, chapters, answer key. Nearest exam every other day; mini mock (½ or ¼ length) while the bank is small |
| 19:00 | Short | 〃 |

Every result (or error) is sent to Telegram.

## How it works

```
Cloudflare Worker (worker/index.js)          GitHub Actions (src/)
 ├─ research cron → Workers AI → D1 bank      ├─ questions.py  reserve / mark used (never repeats)
 ├─ cross-check with 2 other models           ├─ ai.py         Hindi explanation
 ├─ exam calendar → focus on nearest exam     ├─ tts.py        OmniVoice, one fixed channel voice
 ├─ teacher trends + view weights             ├─ render.py     slides + thumbnail (Hindi shaping)
 └─ /next /used /release /ingest /export      ├─ sfx.py        tick, pop, chime, riser, music
                                              ├─ video.py      ffmpeg: animation, VFX, ducking music
                                              ├─ youtube.py    upload, playlists, stats, teacher tracking
                                              ├─ ingest.py     PDFs / links → questions
                                              └─ main.py       short | long | insights | backup | stats
```

## Folder map

```
.github/workflows/   autopilot.yml (videos, insights) · ingest.yml · check.yml (code checks)
assets/fonts/        Poppins (Hindi + English, OFL licence)
assets/voice/        channel voice (auto-created once, then reused). Put your own ref.wav + ref.txt here to change it.
config.yaml          channel name, counts, timers, privacy, tags, teachers list
data/sources/        drop PYQ / answer key / book PDFs here, or links in urls.txt
data/state/          video counters, playlists, processed sources (auto-committed)
data/backup/         nightly full backup of the question bank
src/                 pipeline code
worker/              Cloudflare research worker
```

## GitHub secrets

`YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `AI_WORKER_KEY`, `TELEGRAM_BOT_TOKEN`

## Run by hand

Actions → Autopilot → Run workflow → choose `short`, `long`, `insights`, `backup` or `stats`.
