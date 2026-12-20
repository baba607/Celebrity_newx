#!/usr/bin/env python3
"""Word-level caption timing (Rahasya §8).

faster-whisper supplies ONLY the timing — the words shown on screen are
ALWAYS the script's own words. If whisper is unavailable / fails, fall
back to sentence captions from the TTS timings (or evenly-spaced words).
Captions must never block the build.

Caption safe area (Problem 1, 2026-12-08): the 0:37 frame of
output/shraddha_full2.mp4 showed a caption running off both edges.
Root cause: build_ass used PlayRes 384x288 with FontSize 28, so
libass scaled the font by 1920/288 = 6.67x (~187px on screen) with
~28px side margins, and a 5-word phrase never wrapped. The fix:
ASS PlayRes now equals the video (1080x1920, so sizes are real
pixels), every caption line is wrapped by fit_caption_lines() to fit
1080 - 2*60 = 960px measured with the real font, and the font
auto-shrinks when a line is still too long. The SRT fallback gets
the same treatment (its force_style numbers are playres units —
see SRT_* below). libass WrapStyle 2 + the 60px margins is the last
backstop, never the first.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from article_body import split_script_sentences
except ImportError:  # captions must never block the build
    split_script_sentences = None

try:
    from PIL import ImageFont
    _PIL_OK = True
except ImportError:  # captions must never block the build
    ImageFont = None
    _PIL_OK = False


# --- caption safe area ----------------------------------------------------
VIDEO_W = 1080
CAPTION_SAFE_MARGIN = 60  # px from each edge on the 1080-wide canvas
CAPTION_MAX_WIDTH = VIDEO_W - 2 * CAPTION_SAFE_MARGIN  # 960
CAPTION_FONT_SIZE = 52  # px on the 1080x1920 canvas (ASS PlayRes == video)
CAPTION_MIN_FONT_SIZE = 30

# SRT fallback: libass renders SRT at its default 384x288 playres, so
# force_style numbers are playres units, not video pixels. Fonts scale
# by 1920/288 = 6.67x and horizontal margins by 1080/384 = 2.81x:
# FontSize 8 -> ~53px, MarginL/R 21 -> ~59px, MarginV 22 -> ~147px —
# the same safe area as the ASS path.
SRT_FONT_SIZE = 8
SRT_MARGIN_LR = 21
SRT_MARGIN_V = 22

_DEV_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FF]+")
_DEV_BOLD = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"
_DEV_REG = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
_LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
_LATIN_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

_FONT_CACHE = {}


def _caption_font(run, size, bold=True):
    """Pillow font for one script run (Devanagari vs Latin); cached."""
    if not _PIL_OK:
        return None
    path = (_DEV_BOLD if bold else _DEV_REG) if _DEV_RE.search(run) \
        else (_LATIN_BOLD if bold else _LATIN_REG)
    key = (path, size)
    if key not in _FONT_CACHE:
        try:
            _FONT_CACHE[key] = (ImageFont.truetype(path, size)
                                if os.path.exists(path) else None)
        except Exception:  # noqa: BLE001
            _FONT_CACHE[key] = None
    font = _FONT_CACHE[key]
    if font is None and _FONT_CACHE.get((_LATIN_BOLD, size)) is None:
        try:
            _FONT_CACHE[(_LATIN_BOLD, size)] = ImageFont.truetype(
                _LATIN_BOLD, size) if os.path.exists(_LATIN_BOLD) else None
        except Exception:  # noqa: BLE001
            _FONT_CACHE[(_LATIN_BOLD, size)] = None
        font = _FONT_CACHE[(_LATIN_BOLD, size)]
    return font or _FONT_CACHE.get((_LATIN_BOLD, size))


def _caption_split_runs(text):
    runs, cur, cur_dev = [], "", None
    for ch in text:
        is_dev = bool(_DEV_RE.match(ch))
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


def caption_text_width(text, size, bold=True):
    """Rendered width (px) of `text` at `size` on the 1080-wide canvas,
    measured with the real fonts. Without Pillow, falls back to a
    conservative per-character estimate (never crashes captions)."""
    if not text:
        return 0.0
    if not _PIL_OK:
        return len(text) * size * 0.62
    total = 0.0
    for _, run in _caption_split_runs(text):
        font = _caption_font(run, size, bold)
        if font is None:
            total += len(run) * size * 0.62
        else:
            total += font.getlength(run)
    return total


def _longest_fitting_prefix(word, size, max_width):
    """Longest prefix of `word` that fits `max_width` px at `size`
    (binary search); at least 1 character, so a too-long word is
    hard-split instead of overflowing the frame."""
    lo, hi = 1, len(word)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if caption_text_width(word[:mid], size) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return max(1, lo)


def _fit_word_pieces(words, font_size, max_width, min_font_size):
    """Wrap `words` into lines of (word_index, piece) pairs, each line
    <= `max_width` px. The font shrinks (down to `min_font_size`)
    when a single word is too wide; a word that still does not fit is
    hard-split across lines. Returns (lines, size)."""
    size = font_size
    while size > min_font_size and any(
            caption_text_width(w, size) > max_width for w in words):
        size -= 2
    lines, cur, cur_w = [], [], 0.0
    for idx, word in enumerate(words):
        w = caption_text_width(word, size)
        space = caption_text_width(" ", size) if cur else 0.0
        if cur and cur_w + space + w <= max_width:
            cur.append((idx, word))
            cur_w += space + w
            continue
        if cur:
            lines.append(cur)
            cur, cur_w = [], 0.0
        rest = word
        while caption_text_width(rest, size) > max_width and len(rest) > 1:
            cut = _longest_fitting_prefix(rest, size, max_width)
            lines.append([(idx, rest[:cut])])
            rest = rest[cut:]
        cur = [(idx, rest)]
        cur_w = caption_text_width(rest, size)
    if cur:
        lines.append(cur)
    return lines, size


def fit_caption_lines(text, font_size=CAPTION_FONT_SIZE,
                      max_width=CAPTION_MAX_WIDTH,
                      min_font_size=CAPTION_MIN_FONT_SIZE):
    """Wrap `text` into lines that fit `max_width` px (default 960 =
    1080 - 2*60 safe margins), shrinking the font down to
    `min_font_size` when a line is too long. Returns (lines, size):
    every returned line measures <= `max_width` px at the returned
    size, so caption text can never run off the frame."""
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return [], font_size
    fitted, size = _fit_word_pieces(words, font_size, max_width,
                                    min_font_size)
    return [" ".join(piece for _, piece in line) for line in fitted], size



def _words(script):
    return [w for w in re.split(r"\s+", script.strip()) if w]


def _sentences(script):
    # Abbreviation-aware (Dec 14): never cut "पी. जयराज" at the initial.
    if split_script_sentences is not None:
        parts = split_script_sentences(script)
    else:
        parts = [s.strip() for s in re.split(r"(?<=[।.!?])\s+",
                                             script.strip()) if s.strip()]
    return parts or [script.strip()]


def _load_whisper_model(model, WhisperModel):
    """Load faster-whisper `model` (CPU, int8); if that model fails to
    load, fall back to 'tiny' once — captions must never block the
    build."""
    try:
        return WhisperModel(model, device="cpu", compute_type="int8")
    except Exception as e:  # noqa: BLE001
        if model == "tiny":
            raise
        print(f"[captions] whisper model '{model}' failed to load "
              f"({e}) — falling back to 'tiny'")
        return WhisperModel("tiny", device="cpu", compute_type="int8")


def whisper_word_timings(audio_path, script, model=None):
    """Return [{'word':..., 'start':..., 'end':...}] via faster-whisper.

    Whisper's recognised words are discarded; its word timestamps are
    aligned onto the script's own words by order. Model: WHISPER_MODEL
    env or "small" by default; "tiny" only if "small" fails to load.
    """
    model = model or os.environ.get("WHISPER_MODEL", "small")
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return []
    try:
        model_obj = _load_whisper_model(model, WhisperModel)
        try:
            segments, _ = model_obj.transcribe(audio_path, language="hi",
                                               word_timestamps=True)
        except TypeError as e:
            # faster-whisper 1.0.3 calls av.open(..., metadata_errors="ignore");
            # PyAV < 11 does not accept that kwarg, raising
            # "open() got an unexpected keyword argument 'metadata_errors'".
            # Requirements now pin av>=11, but if an old av is ever present,
            # strip the kwarg and retry once instead of losing captions.
            if "metadata_errors" not in str(e):
                raise
            print("[captions] old PyAV without metadata_errors — "
                  "retrying without that option")
            import av
            _orig_open = av.open

            def _open_no_meta(*args, **kwargs):
                kwargs.pop("metadata_errors", None)
                return _orig_open(*args, **kwargs)
            av.open = _open_no_meta
            try:
                segments, _ = model_obj.transcribe(
                    audio_path, language="hi", word_timestamps=True)
            finally:
                av.open = _orig_open
        stamps = []
        for seg in segments:
            for w in getattr(seg, "words", []) or []:
                stamps.append((w.start, w.end))
        if not stamps:
            return []
        words = _words(script)
        out, n = [], len(stamps)
        for i, word in enumerate(words):
            # Map script word i onto whisper timestamp i (clamped to last).
            j = min(i, n - 1)
            start, end = stamps[j]
            out.append({"word": word, "start": round(float(start), 3),
                        "end": round(float(end), 3)})
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[captions] faster-whisper failed: {e}")
        return []


def sentence_timings(script, audio_duration=None, sentence_durations=None):
    """Fallback: one caption per sentence, from TTS timings or evenly split."""
    sents = _sentences(script)
    if sentence_durations and len(sentence_durations) == len(sents):
        out, t = [], 0.0
        for sent, dur in zip(sents, sentence_durations):
            out.append({"text": sent, "start": round(t, 3),
                        "end": round(t + dur, 3)})
            t += dur
        return out
    total = audio_duration or max(10.0, len(_words(script)) * 0.45)
    per = total / max(1, len(sents))
    return [{"text": s, "start": round(i * per, 3),
             "end": round((i + 1) * per, 3)} for i, s in enumerate(sents)]


def word_timings(script, audio_path=None, audio_duration=None,
                 sentence_durations=None):
    """Best-effort word timings; always returns something usable."""
    if audio_path and os.path.exists(audio_path):
        timed = whisper_word_timings(audio_path, script)
        if timed:
            return timed
    # Fallback: spread the script's words evenly over the sentence timings.
    sents = sentence_timings(script, audio_duration, sentence_durations)
    out = []
    for sent in sents:
        words = _words(sent["text"])
        if not words:
            continue
        span = sent["end"] - sent["start"]
        per = span / len(words)
        for i, w in enumerate(words):
            out.append({"word": w,
                        "start": round(sent["start"] + i * per, 3),
                        "end": round(sent["start"] + (i + 1) * per, 3)})
    return out


def to_srt(timings):
    """Word/sentence timings -> SRT text.

    Each caption is wrapped with fit_caption_lines so no line exceeds
    the 960px safe width (1080 - 2*60); lines are joined with '\\n'
    (SRT multi-line entries). Word timings group 3 words per caption;
    sentence timings get one sentence per caption — three whole
    sentences in one caption would never fit the frame.
    """
    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms//3600000:02d}:{(ms//60000)%60:02d}:{(ms//1000)%60:02d},{ms%1000:03d}"

    lines, group = [], []

    def flush():
        nonlocal group
        if not group:
            return
        text = " ".join(g.get("word") or g.get("text", "") for g in group)
        fitted, _size = fit_caption_lines(text)
        lines.append(f"{len(lines)+1}\n{ts(group[0]['start'])} --> "
                     f"{ts(group[-1]['end'])}\n" + "\n".join(fitted) + "\n")
        group = []

    for i, item in enumerate(timings):
        group.append(item)
        is_last = i == len(timings) - 1
        if "text" in item or len(group) == 3 or is_last:
            flush()
    return "\n".join(lines)


# --- karaoke ASS captions (Rahasya style) ---------------------------------
GOLD_RGB = "EEC45E"   # channel gold 0xEEC45E; ASS uses BGR order -> 5EC4EE
WHITE_RGB = "FFFFFF"
PHRASE_MAX = 5        # words per karaoke phrase


def rgb_to_ass_bgr(rgb):
    """'EEC45E' (RGB hex) -> '5EC4EE' (ASS BGR order)."""
    rgb = rgb.strip().lstrip("#").upper()
    return f"{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}"


GOLD_ASS = rgb_to_ass_bgr(GOLD_RGB)
WHITE_ASS = rgb_to_ass_bgr(WHITE_RGB)


def ass_ts(sec):
    """ASS timestamp: H:MM:SS.cc (centiseconds)."""
    cs = int(round(max(0.0, sec) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean_ass(word):
    # ASS override braces/backslashes in the text would break the style.
    return word.replace("{", "").replace("}", "").replace("\\", "")


def _phrase_groups(timed_words, max_words=PHRASE_MAX):
    """Split timed words into balanced phrases of up to `max_words`."""
    n = len(timed_words)
    if n == 0:
        return []
    nphr = max(1, -(-n // max_words))
    base, rem = divmod(n, nphr)
    groups, i = [], 0
    for p in range(nphr):
        size = base + (1 if p < rem else 0)
        groups.append(list(timed_words[i:i + size]))
        i += size
    return groups


def build_ass(timings, out_path):
    """Word timings -> karaoke ASS file; the spoken word is gold.

    `timings` is the word_timings() list ({"word","start","end"} dicts;
    {"text",...} sentence dicts are accepted too). Each phrase shows
    whole, one cue per word-step, with the current word highlighted
    gold (0xEEC45E) and the rest white.

    Safe area: PlayResX/PlayResY equal the video (1080x1920), so the
    style's FontSize 52 and MarginL/R 60 are real screen pixels — the
    old 384x288 playres scaled FontSize 28 to ~187px and cut captions
    off both edges. Every phrase is wrapped by fit_caption_lines()
    (lines joined with \\N, font auto-shrunk per phrase via {\\fs})
    so no line exceeds the 960px safe width. Raises ValueError on
    empty timings; the caller falls back to SRT. Returns out_path.
    """
    words = []
    for item in timings or []:
        text = item.get("word") or item.get("text", "")
        if text:
            words.append((str(text), float(item["start"]),
                          float(item["end"])))
    if not words:
        raise ValueError("build_ass: no word timings")
    lines = [
        "[Script Info]",
        "Title: Celebrity_newx word captions",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, "
         "SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
         "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
         "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
         "MarginV, Encoding"),
        ("Style: CN,Noto Sans Devanagari,52,&H00FFFFFF,&H00FFFFFF,"
         "&H90000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,60,60,150,1"),
        "",
        "[Events]",
        ("Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
         "MarginV, Effect, Text"),
    ]
    for phrase in _phrase_groups(words):
        phrase_words = [w for w, _, _ in phrase]
        fitted, size = _fit_word_pieces(
            phrase_words, CAPTION_FONT_SIZE, CAPTION_MAX_WIDTH,
            CAPTION_MIN_FONT_SIZE)
        fs = f"{{\\fs{size}}}" if size != CAPTION_FONT_SIZE else ""
        for j, (word, s, e) in enumerate(phrase):
            end = phrase[j + 1][1] if j + 1 < len(phrase) else e
            end = max(end, s + 0.08)
            line_strs = []
            for line in fitted:
                parts = []
                for idx, piece in line:
                    piece = _clean_ass(piece)
                    if idx == j:
                        parts.append("{\\c&H" + GOLD_ASS + "&}" + piece +
                                     "{\\c&H" + WHITE_ASS + "&}")
                    else:
                        parts.append(piece)
                line_strs.append(" ".join(parts))
            lines.append(
                f"Dialogue: 0,{ass_ts(s)},{ass_ts(end)},CN,,0,0,0,,"
                + fs + "\\N".join(line_strs))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out_path


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--audio", default="")
    ap.add_argument("--duration", type=float, default=0)
    ap.add_argument("--out", default="output/captions.json")
    ap.add_argument("--srt", default="output/captions.srt")
    a = ap.parse_args()
    with open(a.script, encoding="utf-8") as f:
        script = f.read()
    timings = word_timings(script, a.audio or None,
                           a.duration or None)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(timings, f, ensure_ascii=False, indent=2)
    with open(a.srt, "w", encoding="utf-8") as f:
        f.write(to_srt(timings))
    print(f"Wrote {len(timings)} word timings to {a.out} and {a.srt}")


if __name__ == "__main__":
    main()
