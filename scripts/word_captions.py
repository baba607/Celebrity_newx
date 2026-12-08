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


def whisper_word_timings(audio_path, script, model="tiny"):
    """Return [{'word':..., 'start':..., 'end':...}] via faster-whisper.

    Whisper's recognised words are discarded; its word timestamps are
    aligned onto the script's own words by order.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return []
    try:
        model_obj = WhisperModel(model, device="cpu", compute_type="int8")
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
