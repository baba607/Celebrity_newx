#!/usr/bin/env python3
"""Word-level caption timing (Rahasya §8).

faster-whisper supplies ONLY the timing — the words shown on screen are
ALWAYS the script's own words. If whisper is unavailable / fails, fall
back to sentence captions from the TTS timings (or evenly-spaced words).
Captions must never block the build.
"""
import json
import os
import re


def _words(script):
    return [w for w in re.split(r"\s+", script.strip()) if w]


def _sentences(script):
    parts = [s.strip() for s in re.split(r"(?<=[।.!?])\s+", script.strip()) if s.strip()]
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
    """Word/sentence timings -> SRT text (grouped 3 words per caption)."""
    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms//3600000:02d}:{(ms//60000)%60:02d}:{(ms//1000)%60:02d},{ms%1000:03d}"

    lines, group = [], []
    for i, item in enumerate(timings):
        group.append(item)
        is_last = i == len(timings) - 1
        if len(group) == 3 or is_last:
            text = " ".join(g.get("word") or g.get("text", "") for g in group)
            lines.append(f"{len(lines)+1}\n{ts(group[0]['start'])} --> "
                         f"{ts(group[-1]['end'])}\n{text}\n")
            group = []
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
    gold (0xEEC45E) and the rest white. FontSize 28 matches the SRT
    force_style in make_video, so on-screen size does not change when
    switching SRT -> ASS. Raises ValueError on empty timings; the
    caller falls back to SRT. Returns out_path.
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
        "PlayResX: 384",
        "PlayResY: 288",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, "
         "SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
         "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
         "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
         "MarginV, Encoding"),
        ("Style: CN,Noto Sans Devanagari,28,&H00FFFFFF,&H00FFFFFF,"
         "&H90000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,90,1"),
        "",
        "[Events]",
        ("Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
         "MarginV, Effect, Text"),
    ]
    for phrase in _phrase_groups(words):
        for j, (word, s, e) in enumerate(phrase):
            end = phrase[j + 1][1] if j + 1 < len(phrase) else e
            end = max(end, s + 0.08)
            parts = []
            for k, (w2, _, _) in enumerate(phrase):
                w2 = _clean_ass(w2)
                if k == j:
                    parts.append("{\\c&H" + GOLD_ASS + "&}" + w2 +
                                 "{\\c&H" + WHITE_ASS + "&}")
                else:
                    parts.append(w2)
            lines.append(
                f"Dialogue: 0,{ass_ts(s)},{ass_ts(end)},CN,,0,0,0,,"
                + " ".join(parts))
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
