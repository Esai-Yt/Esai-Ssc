/**
 * Esai-Ssc Research Worker (Cloudflare Workers AI + D1)
 * -----------------------------------------------------
 *  Nightly cron  : (every 30 min, 1-4 AM IST) researches SSC syllabus topics, writes PYQ-style MCQs,
 *                  cross-checks every answer with two other AI models,
 *                  stores only verified, never-seen questions in D1.
 *  POST /next    : reserve N fresh verified questions, or an exact per-subject plan (mock tests).
 *  POST /used    : mark questions as published (never repeated).
 *  POST /release : give back reserved questions if a video failed.
 *  POST /ingest  : extract MCQs from book/PDF text the repo sends.
 *  POST /explain : short Hindi narration for a question's answer.
 *  POST /research: run research now (manual trigger).
 *  POST /weights : channel performance per subject (self-upgrade loop).
 *  POST /trends  : latest topics taught by famous SSC teachers (researched first).
 *  GET  /stats   : bank health.
 *  GET  /export  : full bank + settings (nightly backup into the repo).
 *  GET  /focus   : nearest upcoming SSC exam (research + titles focus on it).
 *  POST /calendar: update the exam calendar.
 *  All routes need header  x-key: <API_KEY secret>.
 */

const GEN_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast";
const CHECK_MODELS = ["@cf/openai/gpt-oss-120b", "@cf/qwen/qwen3.8-27b"];
const TOPICS_PER_RUN = 2;   // cron fires every 30 min, 1-4 AM IST -> ~16 topics a night
const QS_PER_TOPIC = 8;

// SSC CGL / CHSL / MTS / GD common syllabus, rotated night by night.
const SYLLABUS = {
  "GK": ["प्राचीन भारत", "मध्यकालीन भारत", "आधुनिक भारत और स्वतंत्रता संग्राम", "भारतीय संविधान", "संसद और राष्ट्रपति", "भारत का भूगोल - नदियाँ", "भारत का भूगोल - मिट्टी और जलवायु", "विश्व भूगोल", "भारतीय अर्थव्यवस्था", "बजट और बैंकिंग", "भौतिक विज्ञान", "रसायन विज्ञान", "जीव विज्ञान - मानव शरीर", "रोग और विटामिन", "कला, संस्कृति और नृत्य", "खेल और पुरस्कार", "महत्वपूर्ण पुस्तकें और लेखक", "कंप्यूटर ज्ञान", "स्टेटिक जीके - राष्ट्रीय उद्यान", "प्रथम व्यक्ति और महत्वपूर्ण दिवस"],
  "Maths": ["प्रतिशत", "लाभ और हानि", "साधारण और चक्रवृद्धि ब्याज", "अनुपात और समानुपात", "औसत", "समय और कार्य", "समय, चाल और दूरी", "संख्या पद्धति", "सरलीकरण", "बीजगणित", "ज्यामिति", "क्षेत्रमिति", "त्रिकोणमिति", "डेटा इंटरप्रिटेशन", "मिश्रण और पृथक्करण"],
  "Reasoning": ["सादृश्यता (Analogy)", "वर्गीकरण (Odd one out)", "श्रृंखला (Series)", "कोडिंग-डिकोडिंग", "रक्त संबंध", "दिशा और दूरी", "वेन आरेख", "न्याय निगमन (Syllogism)", "गणितीय संक्रियाएँ", "बैठक व्यवस्था", "आयु संबंधी प्रश्न", "कैलेंडर और घड़ी", "शब्दों का तार्किक क्रम"],
  "English": ["Synonyms", "Antonyms", "One word substitution", "Idioms and phrases", "Spelling correction", "Error spotting", "Fill in the blanks", "Active and passive voice", "Narration"],
};
const EXAMS = ["SSC CGL", "SSC CHSL", "SSC MTS", "SSC GD"];

// SSC exam calendar (official/tentative, ssc.gov.in). Update anytime via POST /calendar.
const DEFAULT_CALENDAR = [
  { exam: "SSC CHSL", label: "CHSL 2026", start: "2026-11-30", end: "2026-12-31" },
  { exam: "SSC GD", label: "GD 2027", start: "2027-01-15", end: "2027-03-31" },   // tentative: Jan-Mar 2027
  { exam: "SSC MTS", label: "MTS 2026", start: null, end: null },               // date not announced yet
  { exam: "SSC CGL", label: "CGL 2027", start: null, end: null },
];

async function calendar(env) {
  const saved = (await env.DB.prepare("SELECT v FROM meta WHERE k='calendar'").first())?.v;
  return saved ? JSON.parse(saved) : DEFAULT_CALENDAR;
}

// The exam a good teacher would focus on now: the next one that has not ended.
async function focus(env) {
  const today = new Date().toISOString().slice(0, 10);
  const cal = await calendar(env);
  const dated = cal.filter((e) => e.start && e.end >= today).sort((a, b) => a.start.localeCompare(b.start));
  const f = dated[0] || cal[0];
  const days = f.start ? Math.ceil((Date.parse(f.start) - Date.parse(today)) / 864e5) : null;
  return { ...f, daysLeft: days, upcoming: dated.slice(0, 3) };
}

// Famous SSC faculty and books whose teaching style / standard question sets we follow.
const FACULTY = {
  "GK": "Kiran SSC GK PYQ book, Lucent GK, Parmar sir, Aman Vashishth, Neetu Singh GS, Pinnacle GK",
  "Maths": "Rakesh Yadav (7300+ Maths), Abhinay Sharma, Gagan Pratap, Aditya Ranjan, Kiran SSC Maths PYQ, Pinnacle Maths",
  "Reasoning": "Vikramjeet sir, Piyush Varshney, Arun Sharma Reasoning, Kiran SSC Reasoning PYQ, Deepak sir",
  "English": "Neetu Singh (KD Campus), Rani ma'am (Pinnacle), SP Bakshi, Gopal Verma, Kiran SSC English PYQ",
};

// ---------------- helpers ----------------
const json = (d, s = 200) => Response.json(d, { status: s });

function aiText(r) {
  if (!r) return "";
  if (typeof r === "string") return r;
  if (r.response != null) return typeof r.response === "string" ? r.response : JSON.stringify(r.response);
  if (r.choices?.[0]?.message?.content) return r.choices[0].message.content;
  if (Array.isArray(r.output)) {
    for (const o of r.output) for (const c of o.content || []) if (c.text) return c.text;
  }
  return "";
}

function parseJSON(text) {
  const m = String(text).match(/\[[\s\S]*\]/);
  if (!m) return null;
  try { return JSON.parse(m[0]); } catch { return null; }
}

const norm = (s) => String(s).replace(/\s+/g, " ").trim().toLowerCase();

async function qid(q) {
  const key = norm(q.question) + "||" + q.options.map(norm).join("|");
  const buf = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(key));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
}

function valid(q) {
  return q && typeof q.question === "string" && q.question.trim().length > 5 &&
    Array.isArray(q.options) && q.options.length === 4 &&
    q.options.every((o) => String(o).trim()) &&
    new Set(q.options.map(norm)).size === 4 &&
    Number.isInteger(q.answer) && q.answer >= 0 && q.answer <= 3;
}

async function run(env, model, messages, max_tokens = 2500) {
  return aiText(await env.AI.run(model, { messages, max_tokens }));
}

// ---------------- research ----------------
async function generate(env, subject, topic, extraText = "", focusExam = "") {
  const lang = subject === "English" ? "English" : "Hindi (Devanagari)";
  const sys = "You are India's top SSC exam faculty (like the most famous SSC teachers). You write exam-accurate MCQs exactly in SSC CGL/CHSL/MTS/GD PYQ pattern. Facts must be 100% correct and undisputed. Output ONLY valid JSON.";
  const style = FACULTY[subject] || "";
  const src = extraText
    ? `Extract or create MCQs ONLY from facts in this study material:\n"""${extraText.slice(0, 6000)}"""\n`
    : `Topic: ${subject} - ${topic}. Use the most frequently asked facts/concepts from SSC previous year papers (PYQ) on this topic. Follow the question standard taught by: ${style}. Mix about half real-PYQ-pattern facts and half the best practice questions those teachers/books are known for. Mix easy, medium and tricky-but-fair levels.\n`;
  const fx = focusExam ? `Main focus exam right now: ${focusExam} - match its exact level and pattern, and set "exam" to "${focusExam}" for most questions.\n` : "";
  const prompt = `${src}${fx}Write ${QS_PER_TOPIC} MCQs in ${lang}. Maths/Reasoning must have a single exact numeric/logical answer.\nReturn a JSON array; each item: {"question": str, "options": [4 str], "answer": index 0-3, "explanation": "1-2 line reason in ${lang}", "exam": one of ${JSON.stringify(EXAMS)}}. No year claims, no "all of the above".`;
  const items = parseJSON(await run(env, GEN_MODEL, [{ role: "system", content: sys }, { role: "user", content: prompt }])) || [];
  return items.filter(valid);
}

async function crossCheck(env, qs) {
  if (!qs.length) return [];
  const list = qs.map((q, i) => `${i + 1}) ${q.question}\nA) ${q.options[0]} B) ${q.options[1]} C) ${q.options[2]} D) ${q.options[3]}`).join("\n\n");
  const ask = [{ role: "user", content: `Solve each MCQ carefully (SSC exam level). Reply ONLY a JSON array of ${qs.length} letters in order, e.g. ["A","C"]. Use "X" if a question is wrong/ambiguous.\n\n${list}` }];
  const results = await Promise.all(CHECK_MODELS.map(async (m) => {
    try { return parseJSON(await run(env, m, ask, 4000)) || []; } catch { return []; }
  }));
  return qs.filter((q, i) => results.every((r) => String(r[i] || "").trim().toUpperCase() === "ABCD"[q.answer]));
}

async function store(env, qs, subject, topic, source) {
  let added = 0;
  for (const q of qs) {
    const id = await qid(q);
    const r = await env.DB.prepare(
      "INSERT OR IGNORE INTO questions (id, exam, subject, topic, question, options, answer, explanation, source, verified) VALUES (?,?,?,?,?,?,?,?,?,1)"
    ).bind(id, q.exam || "SSC", subject, topic, q.question.trim(), JSON.stringify(q.options.map((o) => String(o).trim())), q.answer, q.explanation || "", source).run();
    added += r.meta.changes || 0;
  }
  return added;
}

async function research(env, topics = TOPICS_PER_RUN) {
  const flat = Object.entries(SYLLABUS).flatMap(([s, ts]) => ts.map((t) => [s, t]));
  // interleave subjects so each night covers GK, Maths, Reasoning, English
  const order = [];
  // self-upgrade: subjects that perform better on the channel get researched first
  const weights = JSON.parse((await env.DB.prepare("SELECT v FROM meta WHERE k='weights'").first())?.v || "{}");
  const pools = Object.keys(SYLLABUS)
    .sort((a, b) => (weights[b] || 1) - (weights[a] || 1))
    .map((s) => SYLLABUS[s].map((t) => [s, t]));
  for (let i = 0; order.length < flat.length; i++) for (const p of pools) if (p[i]) order.push(p[i]);
  const cur = Number((await env.DB.prepare("SELECT v FROM meta WHERE k='cursor'").first())?.v || 0);
  const report = [];
  const f = await focus(env);
  // first slot of each run follows what famous SSC teachers just taught (from nightly tracking)
  const trends = JSON.parse((await env.DB.prepare("SELECT v FROM meta WHERE k='trends'").first())?.v || "[]");
  const trend = trends.shift();
  if (trend) await env.DB.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('trends', ?)").bind(JSON.stringify(trends)).run();
  for (let i = 0; i < topics; i++) {
    let [subject, topic] = order[(cur + i) % order.length];
    if (i === 0 && trend) {
      topic = `${trend.title} (${trend.teacher} ne haal hi mein padhaya)`;
      subject = /math|गणित|percent|ratio|profit|algebra|geometry|trigo/i.test(trend.title + trend.teacher) ? "Maths"
        : /reason|रीज़निंग|रीजनिंग|coding|series|analogy/i.test(trend.title + trend.teacher) ? "Reasoning"
        : /english|vocab|grammar|idiom|synonym/i.test(trend.title + trend.teacher) ? "English" : "GK";
    }
    try {
      const drafted = await generate(env, subject, topic, "", f.exam);
      const ok = await crossCheck(env, drafted);
      const added = await store(env, ok, subject, topic, "ai-research");
      report.push({ subject, topic, drafted: drafted.length, verified: ok.length, added });
    } catch (e) {
      report.push({ subject, topic, error: String(e).slice(0, 200) });
    }
  }
  await env.DB.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('cursor', ?)").bind(String((cur + topics) % order.length)).run();
  await env.DB.prepare("INSERT INTO runs (kind, detail) VALUES ('research', ?)").bind(JSON.stringify(report)).run();
  return report;
}

// ---------------- question supply ----------------
async function next(env, n, plan = null) {
  const fx = (await focus(env)).exam;
  // release stale reservations (older than 6 h) from crashed runs
  await env.DB.prepare("UPDATE questions SET used_in=NULL, used_at=NULL WHERE used_in LIKE 'reserved:%' AND used_at < datetime('now','-6 hours')").run();
  const picked = [];
  const pick = async (subject, count) => {
    const rows = (await env.DB.prepare(
      "SELECT * FROM questions WHERE verified=1 AND used_in IS NULL AND subject=? ORDER BY (exam = ?) DESC, random() LIMIT ?"
    ).bind(subject, fx, count).all()).results;
    picked.push(...rows);
    return rows.length;
  };
  if (Array.isArray(plan) && plan.length) {
    // exam-pattern mock: exact count per section, all-or-nothing
    for (const sec of plan) {
      if ((await pick(String(sec.subject), Number(sec.count) || 0)) < Number(sec.count)) return [];
    }
  } else {
    // balanced pick: round-robin over subjects, random inside each
    const subjects = Object.keys(SYLLABUS);
    for (let round = 0; picked.length < n && round < n; round++) {
      for (const s of subjects) {
        if (picked.length >= n) break;
        const q = await env.DB.prepare(
          `SELECT * FROM questions WHERE verified=1 AND used_in IS NULL AND subject=? ${picked.length ? `AND id NOT IN (${picked.map(() => "?").join(",")})` : ""} ORDER BY (exam = ?) DESC, random() LIMIT 1`
        ).bind(s, ...picked.map((p) => p.id), fx).first();
        if (q) picked.push(q);
      }
    }
  }
  if (!picked.length) return [];
  const token = "reserved:" + crypto.randomUUID().slice(0, 8);
  await env.DB.batch(picked.map((q) => env.DB.prepare("UPDATE questions SET used_in=?, used_at=datetime('now') WHERE id=?").bind(token, q.id)));
  return picked.map((q) => ({ ...q, options: JSON.parse(q.options), reservation: token }));
}

async function stats(env) {
  const row = await env.DB.prepare(
    "SELECT COUNT(*) total, SUM(used_in IS NULL) fresh, SUM(used_in IS NOT NULL AND used_in NOT LIKE 'reserved:%') published FROM questions WHERE verified=1"
  ).first();
  const bySubject = (await env.DB.prepare("SELECT subject, COUNT(*) fresh FROM questions WHERE verified=1 AND used_in IS NULL GROUP BY subject").all()).results;
  const last = await env.DB.prepare("SELECT at, detail FROM runs ORDER BY id DESC LIMIT 1").first();
  return { ...row, bySubject, lastResearch: last };
}

// ---------------- explain ----------------
async function explain(env, q) {
  const sys = "Tum ek anubhavi SSC teacher ho. Saral bolchal ki Hindi (Devanagari) mein, bina markdown/emoji ke, jaise video mein bolte ho.";
  const p = `Sawal: ${q.question}\nSahi jawab: ${q.options[q.answer]}\nIs jawab ki ${q.short ? "1-2" : "2-3"} chhoti line ki vyakhya do. Seedha vyakhya se shuru karo.`;
  return (await run(env, GEN_MODEL, [{ role: "system", content: sys }, { role: "user", content: p }], 300)).trim();
}

// ---------------- entry points ----------------
export default {
  async fetch(req, env) {
    if (req.headers.get("x-key") !== env.API_KEY) return json({ error: "unauthorized" }, 401);
    const { pathname } = new URL(req.url);
    try {
      if (req.method === "GET" && pathname === "/stats") return json(await stats(env));
      if (req.method === "GET" && pathname === "/focus") return json(await focus(env));
      if (req.method === "GET" && pathname === "/export") {
        const rows = (await env.DB.prepare("SELECT * FROM questions ORDER BY created_at").all()).results;
        const meta = (await env.DB.prepare("SELECT * FROM meta").all()).results;
        return json({ exported_at: new Date().toISOString(), questions: rows, meta });
      }
      if (req.method !== "POST") return json({ error: "not found" }, 404);
      const body = await req.json().catch(() => ({}));
      switch (pathname) {
        case "/next": return json({ questions: await next(env, Math.min(Number(body.n) || 1, 120), body.plan) });
        case "/used":
          for (const id of body.ids || []) await env.DB.prepare("UPDATE questions SET used_in=?, used_at=datetime('now') WHERE id=?").bind(String(body.video || "published"), id).run();
          return json({ ok: true });
        case "/release":
          for (const id of body.ids || []) await env.DB.prepare("UPDATE questions SET used_in=NULL, used_at=NULL WHERE id=? AND used_in LIKE 'reserved:%'").bind(id).run();
          return json({ ok: true });
        case "/ingest": {
          const subject = body.subject || "GK";
          const drafted = await generate(env, subject, body.title || "book", String(body.text || ""));
          const ok = await crossCheck(env, drafted);
          return json({ drafted: drafted.length, verified: ok.length, added: await store(env, ok, subject, body.title || "book", "pdf:" + (body.title || "")) });
        }
        case "/calendar":
          await env.DB.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('calendar', ?)").bind(JSON.stringify(body.calendar || DEFAULT_CALENDAR)).run();
          return json(await focus(env));
        case "/trends": {
          const items = (body.items || []).filter((t) => t && t.title).slice(0, 40);
          await env.DB.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('trends', ?)").bind(JSON.stringify(items)).run();
          return json({ ok: true, queued: items.length });
        }
        case "/weights":
          await env.DB.prepare("INSERT OR REPLACE INTO meta (k, v) VALUES ('weights', ?)").bind(JSON.stringify(body.weights || {})).run();
          return json({ ok: true });
        case "/explain": return json({ text: await explain(env, body) });
        case "/research": return json({ report: await research(env, Math.min(Number(body.topics) || 2, 8)) });
        default: return json({ error: "not found" }, 404);
      }
    } catch (e) {
      return json({ error: String(e).slice(0, 500) }, 500);
    }
  },
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(research(env));
  },
};
