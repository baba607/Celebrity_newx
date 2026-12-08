#!/usr/bin/env python3
"""Thumbnail/poster for every video — 1080x1920 vertical.

User feedback (2026-12-08, on quality_sample.mp4): every video needs
a thumbnail. The thumbnail is the video's cover: the best celebrity
photo full-bleed, a dark gradient at the bottom, the HOOK in big bold
Devanagari (white, with the key number/word in gold), and
"Celebrity_newx" small at the top. It is also used as the video's
first frame (make_video.py builds it before the segments and uses it
for segment 0), so the video opens on the thumbnail, not on a plain
slide.

Rules: text wrapped inside safe margins (60 px), auto-shrink so the
hook never exceeds 4 lines and never runs off the frame; the number
phrase ("350 फिल्में", "₹2,070 करोड़") is highlighted in gold, the
rest is white; no source/outlet name is ever drawn. Stdlib + PIL.
"""
import argparse
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1080, 1920
MARGIN = 60
MAX_TEXT_WIDTH = W - 2 * MARGIN  # 960 px — text never leaves this box
GOLD = (238, 196, 94)   # 0xEEC45E
WHITE = (255, 255, 255)
BRAND_GOLD = (255, 196, 0)
DEV_BOLD = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"
DEV_REG = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
LATIN_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DEV_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FF]+")
# The number phrase to highlight in gold: "350 फिल्में", "₹2,070 करोड़".
_NUM_PHRASE_RE = re.compile(
    r"₹\s*[0-9०-९][0-9०-९,]*\.?[0-9०-९]*"
    r"(?:\s*(?:करोड़|लाख|हज़ार|हजार|फिल्में|फिल्म|हिट|रन|विकेट|साल|"
    r"हफ्ते|हफ्ता|दिन|महीने|महीना|भाषाएं|भाषा|अवॉर्ड|अवार्ड|रिकॉर्ड|"
    r"मैच|सेकंड))?"
    r"|[0-9०-९][0-9०-९,]*\.?[0-9०-९]*"
    r"\s+(?:करोड़|लाख|हज़ार|हजार|फिल्में|फिल्म|हिट|रन|विकेट|साल|"
    r"हफ्ते|हफ्ता|दिन|महीने|महीना|भाषाएं|भाषा|अवॉर्ड|अवार्ड|रिकॉर्ड|"
    r"मैच|सेकंड)")


def _font_for(run, size, bold=True):
    path = (DEV_BOLD if bold else DEV_REG) if DEV_RE.search(run) \
        else (LATIN_BOLD if bold else LATIN_REG)
    if not os.path.exists(path):
        path = LATIN_BOLD
    return ImageFont.truetype(path, size)


def _split_runs(text):
    runs, cur, cur_dev = [], "", None
    for ch in text:
        is_dev = bool(DEV_RE.match(ch))
        if cur_dev is None:
            cur_dev, cur = is_dev, ch
        elif is_dev == cur_dev:
            cur += ch
        else:
            runs.append((cur_dev, cur))
            cur_dev, cur = is_dev, ch
    if cur:
        runs.append((cur_dev, cur))
    return runs


def _text_width(draw, text, size, bold=True):
    return sum(draw.textlength(r, font=_font_for(r, size, bold))
               for _, r in _split_runs(text))


def _wrap(draw, text, size, max_width, bold=True):
    """Word-wrap to lines that fit max_width. A single over-long word
    is kept whole on its own line (auto-shrink handles it)."""
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if _text_width(draw, trial, size, bold) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _highlight_segments(line):
    """Split a line into (text, is_gold) pieces: number phrases gold,
    everything else white. The gold number is what the eye catches
    first on the thumbnail."""
    out, pos = [], 0
    for m in _NUM_PHRASE_RE.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], False))
        out.append((m.group(0), True))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], False))
    return out or [(line, False)]


def _draw_line(draw, xy, line, size, stroke=3):
    """Draw one wrapped line, gold numbers + white text, with a black
    stroke for legibility over the photo."""
    x, y = xy
    for text, gold in _highlight_segments(line):
        fill = GOLD if gold else WHITE
        for _, run in _split_runs(text):
            f = _font_for(run, size, bold=True)
            draw.text((x, y), run, font=f, fill=fill,
                      stroke_width=stroke, stroke_fill=(0, 0, 0))
            x += draw.textlength(run, font=f)
    return x


def _cover_crop(img):
    """Centre-crop the photo to the 1080x1920 canvas (full-bleed)."""
    w, h = img.size
    target = W / H
    if w / h > target:  # too wide — crop sides
        nw = int(h * target)
        x0 = (w - nw) // 2
        img = img.crop((x0, 0, x0 + nw, h))
    else:  # too tall — crop top/bottom
        nh = int(w / target)
        y0 = (h - nh) // 2
        img = img.crop((0, y0, w, y0 + nh))
    return img.resize((W, H), Image.LANCZOS)


def _gradient_overlay():
    """Bottom-up dark gradient (transparent at 40% height, ~85%
    opaque black at the bottom) so white hook text stays readable
    over any photo, plus a lighter top gradient for the brand line."""
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad = Image.new("L", (1, H))
    px = grad.load()
    for y in range(H):
        if y < int(H * 0.40):
            a = 0
        elif y < int(H * 0.62):
            a = int(215 * (y - H * 0.40) / (H * 0.22))
        else:
            a = 215
        px[0, y] = a
    grad = grad.resize((W, H))
    overlay.putalpha(grad)
    # Top band: gentle darkening for the brand text.
    top = Image.new("RGBA", (W, 260), (0, 0, 0, 110))
    overlay.alpha_composite(top, (0, 0))
    return overlay


def fit_hook_lines(draw, hook, max_lines=4):
    """Wrap the hook, shrinking the font (88 -> 48) until it fits in
    max_lines inside the safe width. Returns (lines, size). The text
    NEVER overflows the frame — the font gives way, not the margin."""
    size = 88
    while size >= 48:
        lines = _wrap(draw, hook, size, MAX_TEXT_WIDTH, bold=True)
        if len(lines) <= max_lines and all(
                _text_width(draw, ln, size, bold=True) <= MAX_TEXT_WIDTH
                for ln in lines):
            return lines, size
        size -= 6
    return _wrap(draw, hook, 48, MAX_TEXT_WIDTH, bold=True), 48


def make_thumbnail(photo_path, hook, out_path, brand="Celebrity_newx"):
    """Build the 1080x1920 thumbnail. photo_path may be None (plain
    dark background). Returns out_path, or "" on failure (never
    raises — a missing thumbnail must not block the video)."""
    try:
        if photo_path and os.path.exists(photo_path):
            base = _cover_crop(Image.open(photo_path).convert("RGB"))
        else:
            base = Image.new("RGB", (W, H), (12, 12, 28))
        base = base.convert("RGBA")
        base.alpha_composite(_gradient_overlay())
        img = base.convert("RGB")
        draw = ImageDraw.Draw(img)
        # Brand, top-left inside the safe margin.
        brand_font = _font_for(brand, 44, bold=True)
        draw.text((MARGIN, MARGIN), brand, font=brand_font,
                  fill=BRAND_GOLD, stroke_width=2,
                  stroke_fill=(0, 0, 0))
        # Hook, bottom-anchored inside the safe margin.
        hook = (hook or "").strip()
        lines, size = fit_hook_lines(draw, hook) if hook else ([], 88)
        line_h = int(size * 1.25)
        total_h = line_h * len(lines)
        y = H - MARGIN - total_h
        for ln in lines:
            _draw_line(draw, (MARGIN, y), ln, size)
            y += line_h
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        img.save(out_path, quality=92)
        print(f"[thumbnail] wrote {out_path} "
              f"({len(lines)} hook lines at {size}px)")
        return out_path
    except Exception as e:  # noqa: BLE001 - thumbnail never blocks build
        print(f"[thumbnail] failed: {e}")
        return ""


def main():
    ap = argparse.ArgumentParser(description="Build a 1080x1920 thumbnail.")
    ap.add_argument("--photo", default="")
    ap.add_argument("--hook", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = make_thumbnail(a.photo or None, a.hook, a.out)
    if not out:
        raise SystemExit(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
