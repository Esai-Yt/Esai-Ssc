"""Premium slide renderer (Pillow + HarfBuzz/raqm for correct Hindi shaping).

Layouts: "short" 1080x1920 (vertical) and "long" 1920x1080 (horizontal).
Slides: title card, question (with countdown ring), answer reveal, outro.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

FONT_DIR = config.ROOT / "assets" / "fonts"

# Palette: deep navy + saffron/gold, emerald for correct answers
BG_TOP, BG_BOTTOM = (10, 16, 38), (24, 12, 48)
CARD = (255, 255, 255, 18)
CARD_LINE = (255, 255, 255, 40)
GOLD = (255, 186, 59)
WHITE = (245, 247, 255)
MUTED = (160, 168, 196)
GREEN = (34, 197, 94)
RED_DIM = (120, 125, 150)
LETTERS = "ABCD"

SIZES = {"short": (1080, 1920), "long": (1920, 1080)}

# Rotating looks so every video is visually distinct (top, bottom, glow A, glow B, accent).
THEMES = [
    ((10, 16, 38), (24, 12, 48), (255, 140, 0), (88, 80, 236), (255, 186, 59)),     # navy + saffron
    ((6, 28, 32), (8, 44, 40), (16, 185, 129), (14, 116, 144), (110, 231, 183)),    # teal + mint
    ((30, 8, 24), (52, 10, 30), (244, 63, 94), (168, 85, 247), (253, 164, 175)),    # wine + rose
    ((12, 12, 14), (28, 24, 18), (234, 179, 8), (120, 113, 108), (250, 204, 21)),   # charcoal + gold
    ((8, 20, 48), (10, 36, 72), (56, 189, 248), (99, 102, 241), (125, 211, 252)),   # ocean + sky
    ((22, 10, 44), (40, 12, 60), (217, 70, 239), (59, 130, 246), (240, 171, 252)),  # violet + neon
]
GLOW_A, GLOW_B = THEMES[0][2], THEMES[0][3]


def set_theme(seed: int) -> None:
    """Pick the look for this video (rotates with the video counter)."""
    global BG_TOP, BG_BOTTOM, GLOW_A, GLOW_B, GOLD
    BG_TOP, BG_BOTTOM, GLOW_A, GLOW_B, GOLD = THEMES[seed % len(THEMES)]
    _background.cache_clear()


@lru_cache(maxsize=64)
def font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"Poppins-{weight}.ttf"), size, layout_engine=ImageFont.Layout.RAQM)


@lru_cache(maxsize=2)
def _background(kind: str) -> Image.Image:
    w, h = SIZES[kind]
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / h
        row = tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        for x in range(w):
            px[x, y] = row
    # soft glow blobs for depth
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((-w * 0.3, -h * 0.15, w * 0.6, h * 0.35), fill=(*GLOW_A, 55))
    g.ellipse((w * 0.5, h * 0.65, w * 1.3, h * 1.2), fill=(*GLOW_B, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(min(w, h) // 6))
    return Image.alpha_composite(img.convert("RGBA"), glow)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines, line = [], ""
    for word in str(text).split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=f) <= max_w:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def fit(draw, text: str, max_w: int, max_h: int, start: int, minimum: int, weight="Bold"):
    """Largest font size where wrapped text fits the box."""
    size = start
    while size >= minimum:
        f = font(size, weight)
        lines = wrap(draw, text, f, max_w)
        if len(lines) * int(size * 1.45) <= max_h:
            return f, lines
        size -= 2
    f = font(minimum, weight)
    return f, wrap(draw, text, f, max_w)


def _card(layer: Image.Image, box, radius=28, fill=CARD, outline=CARD_LINE, width=2):
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _chip(d: ImageDraw.ImageDraw, xy, text: str, color, size: int) -> int:
    f = font(size, "SemiBold")
    x, y = xy
    tw = d.textlength(text, font=f)
    pad = size * 0.7
    d.rounded_rectangle((x, y, x + tw + pad * 2, y + size * 1.8), radius=size, fill=color)
    d.text((x + pad, y + size * 0.9), text, font=f, fill=(15, 15, 30), anchor="lm")
    return int(x + tw + pad * 2)


def _header(img: Image.Image, kind: str, q: dict | None, label: str) -> int:
    w, h = img.size
    d = ImageDraw.Draw(img)
    s = 1.0 if kind == "short" else 0.8
    m = int(60 * s)
    brand = config.settings()["channel"]["name"]
    d.text((m, m), brand.upper(), font=font(int(46 * s)), fill=GOLD, anchor="lt")
    d.text((w - m, m + int(6 * s)), label, font=font(int(34 * s), "SemiBold"), fill=MUTED, anchor="rt")
    y = m + int(90 * s)
    if q:
        x = _chip(d, (m, y), q.get("exam") or "SSC", GOLD, int(28 * s))
        _chip(d, (x + 16, y), q.get("subject") or "GK", (148, 163, 255), int(28 * s))
        y += int(80 * s)
    return y


def _timer(img: Image.Image, center, radius: int, remaining: float, total: float):
    d = ImageDraw.Draw(img)
    cx, cy = center
    box = (cx - radius, cy - radius, cx + radius, cy + radius)
    d.ellipse(box, outline=(255, 255, 255, 50), width=max(8, radius // 7))
    if total:
        end = -90 + 360 * remaining / total
        d.arc(box, start=-90, end=end, fill=GOLD, width=max(8, radius // 7))
    d.text((cx, cy), str(max(1, math.ceil(remaining - 1e-6))), font=font(int(radius * 0.9)), fill=WHITE, anchor="mm")


def question_slide(q: dict, kind: str, label: str, out: Path, *, remaining: float | None = None,
                   total: float = 0, reveal: bool = False, explanation: str = "", show_options: int = 4) -> Path:
    w, h = SIZES[kind]
    img = _background(kind).copy()
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    short = kind == "short"
    m = 60 if short else 70
    top = _header(img, kind, q, label)
    d = ImageDraw.Draw(layer)

    # --- layout boxes ---
    if short:
        q_box = (m, top, w - m, top + 520)
        opt_top, opt_h, gap = q_box[3] + 40, 150, 26
        opt_boxes = [(m, opt_top + i * (opt_h + gap), w - m, opt_top + i * (opt_h + gap) + opt_h) for i in range(4)]
        bottom = opt_boxes[-1][3] + 40
        timer_c, timer_r = (w // 2, bottom + 170), 120
        exp_box = (m, bottom, w - m, h - 120)
    else:
        q_box = (m, top, w - m, top + 250)
        col_w = (w - 2 * m - 30) // 2
        opt_h, gap = 130, 26
        oy = q_box[3] + 36
        opt_boxes = [(m + (i % 2) * (col_w + 30), oy + (i // 2) * (opt_h + gap),
                      m + (i % 2) * (col_w + 30) + col_w, oy + (i // 2) * (opt_h + gap) + opt_h) for i in range(4)]
        bottom = opt_boxes[-1][3] + 30
        timer_c, timer_r = (w - m - 80, top - 40), 0   # long: timer drawn small in header area
        exp_box = (m, bottom, w - m, h - 60)

    # --- question card ---
    _card(layer, q_box, fill=(255, 255, 255, 22))
    qf, qlines = fit(d, q["question"], q_box[2] - q_box[0] - 80, q_box[3] - q_box[1] - 60,
                     64 if short else 50, 34 if short else 30)
    lh = int(qf.size * 1.45)
    y = (q_box[1] + q_box[3]) // 2 - lh * len(qlines) // 2 + lh // 2
    for line in qlines:
        d.text((q_box[0] + 40, y), line, font=qf, fill=WHITE, anchor="lm")
        y += lh

    # --- options ---
    for i, box in enumerate(opt_boxes[:show_options]):
        correct = reveal and i == q["answer"]
        faded = reveal and not correct
        fill = (34, 197, 94, 70) if correct else (255, 255, 255, 14)
        line = GREEN if correct else CARD_LINE
        _card(layer, box, radius=24, fill=fill, outline=line, width=4 if correct else 2)
        cr = (box[3] - box[1]) // 2 - 22
        cx, cy = box[0] + 30 + cr, (box[1] + box[3]) // 2
        d.ellipse((cx - cr, cy - cr, cx + cr, cy + cr), fill=GREEN if correct else GOLD if not faded else RED_DIM)
        d.text((cx, cy), LETTERS[i], font=font(int(cr * 1.1)), fill=(15, 15, 30), anchor="mm")
        tx = cx + cr + 28
        of, olines = fit(d, q["options"][i], box[2] - tx - 30, box[3] - box[1] - 20,
                         46 if short else 38, 26, "SemiBold")
        olh = int(of.size * 1.35)
        oy = cy - olh * (len(olines) - 1) // 2
        for ol in olines[:3]:
            d.text((tx, oy), ol, font=of, fill=MUTED if faded else WHITE, anchor="lm")
            oy += olh

    img = Image.alpha_composite(img, layer)

    # --- timer / explanation ---
    if remaining is not None and not reveal:
        if short:
            _timer(img, timer_c, timer_r, remaining, total)
        else:
            _timer(img, (w // 2, (bottom + h) // 2), 90, remaining, total)
    if reveal:
        d2 = ImageDraw.Draw(img)
        ans = f"सही उत्तर: ({LETTERS[q['answer']]}) {q['options'][q['answer']]}"
        af, alines = fit(d2, ans, exp_box[2] - exp_box[0], 140, 50 if short else 40, 30)
        y = exp_box[1] + 10
        for al in alines[:2]:
            d2.text((exp_box[0], y), al, font=af, fill=GREEN, anchor="lt")
            y += int(af.size * 1.4)
        if explanation:
            ef, elines = fit(d2, explanation, exp_box[2] - exp_box[0], exp_box[3] - y - 10,
                             40 if short else 32, 24, "Regular")
            for el in elines:
                d2.text((exp_box[0], y + 10), el, font=ef, fill=WHITE, anchor="lt")
                y += int(ef.size * 1.45)

    img.convert("RGB").save(out, quality=95)
    return out


def title_slide(kind: str, title: str, subtitle: str, out: Path) -> Path:
    w, h = SIZES[kind]
    img = _background(kind).copy()
    d = ImageDraw.Draw(img)
    short = kind == "short"
    brand = config.settings()["channel"]["name"].upper()
    d.text((w // 2, h * 0.30), brand, font=font(70 if short else 64), fill=GOLD, anchor="mm")
    tf, tl = fit(d, title, int(w * 0.84), int(h * 0.28), 110 if short else 100, 50)
    y = h * 0.45 - (len(tl) - 1) * tf.size * 0.7
    for line in tl:
        d.text((w // 2, y), line, font=tf, fill=WHITE, anchor="mm")
        y += tf.size * 1.4
    sf_, sl = fit(d, subtitle, int(w * 0.84), int(h * 0.15), 48 if short else 44, 28, "SemiBold")
    y += 30
    for line in sl:
        d.text((w // 2, y), line, font=sf_, fill=MUTED, anchor="mm")
        y += sf_.size * 1.4
    d.rounded_rectangle((w * 0.35, h * 0.86, w * 0.65, h * 0.86 + 8), radius=4, fill=GOLD)
    img.convert("RGB").save(out, quality=95)
    return out


def _stroke_text(d: ImageDraw.ImageDraw, xy, text: str, f, fill, stroke=(0, 0, 0), sw: int = 6, anchor="lt"):
    d.text(xy, text, font=f, fill=fill, stroke_width=sw, stroke_fill=stroke, anchor=anchor)


def thumbnail(label: str, set_no: int, count: int, days_left: int | None, subjects: list[str], out: Path, *,
              hook: tuple[str, str] = ("{count} सबसे ज़रूरी", "प्रश्न"), ribbon: str = "PYQ पैटर्न + व्याख्या") -> Path:
    """Click-worthy 1280x720 YouTube thumbnail in the style SSC teachers use:
    huge high-contrast exam name, bold Hindi hook, urgency sticker, subject strip."""
    w, h = 1280, 720
    img = Image.new("RGB", (w, h), (12, 10, 30))
    # diagonal energy background
    bg = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    g = ImageDraw.Draw(bg)
    g.polygon([(0, 0), (w * 0.62, 0), (w * 0.45, h), (0, h)], fill=(25, 22, 70, 255))
    g.polygon([(w * 0.62, 0), (w, 0), (w, h), (w * 0.45, h)], fill=(200, 30, 45, 255))
    g.ellipse((w * 0.55, -h * 0.4, w * 1.3, h * 0.6), fill=(255, 120, 0, 120))
    bg = bg.filter(ImageFilter.GaussianBlur(6))
    img = Image.alpha_composite(img.convert("RGBA"), bg)
    d = ImageDraw.Draw(img)

    # brand bar
    d.rectangle((0, 0, w, 70), fill=(255, 186, 59))
    d.text((30, 35), config.settings()["channel"]["name"].upper(), font=font(40), fill=(15, 15, 30), anchor="lm")
    d.text((w - 30, 35), f"SET #{set_no}", font=font(40), fill=(200, 30, 45), anchor="rm")

    # exam name, huge
    _stroke_text(d, (40, 95), f"SSC {label}", font(118), (255, 214, 0), sw=8)
    _stroke_text(d, (44, 255), hook[0].format(count=count), font(84), WHITE, sw=7)
    _stroke_text(d, (44, 365), hook[1].format(count=count), font(84), WHITE, sw=7)

    # red ribbon: PYQ pattern
    d.rounded_rectangle((44, 485, 560, 565), radius=16, fill=(200, 30, 45))
    d.text((302, 525), ribbon, font=font(44), fill=WHITE, anchor="mm")

    # urgency sticker
    if days_left and days_left > 0:
        cx, cy, r = 1060, 300, 150
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 214, 0), outline=(15, 15, 30), width=8)
        d.text((cx, cy - 40), str(days_left), font=font(120), fill=(200, 30, 45), anchor="mm")
        d.text((cx, cy + 70), "दिन बाकी!", font=font(46), fill=(15, 15, 30), anchor="mm")
    else:
        cx, cy, r = 1060, 300, 150
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 214, 0), outline=(15, 15, 30), width=8)
        d.text((cx, cy - 20), "MUST", font=font(80), fill=(200, 30, 45), anchor="mm")
        d.text((cx, cy + 60), "WATCH", font=font(56), fill=(15, 15, 30), anchor="mm")

    # subject strip
    x = 44
    for sname in subjects[:4]:
        f = font(34, "SemiBold")
        tw = d.textlength(sname, font=f)
        d.rounded_rectangle((x, 610, x + tw + 40, 670), radius=30, fill=(255, 255, 255))
        d.text((x + 20 + tw / 2, 640), sname, font=f, fill=(25, 22, 70), anchor="mm")
        x += tw + 60
    img.convert("RGB").save(out, quality=92)
    return out
