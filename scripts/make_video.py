#!/usr/bin/env python3
"""Video builder — Rahasya §7-§8, adapted for Celebrity_newx Hindi news.

Canvas 1080x1920, 30fps, H.264 MP4, 60-90 seconds.
TTS chain (first success wins; video never stops for TTS):
  1. Kokoro-82M via kokoro-onnx, voice hm_omega (KOKORO_TTS_VOICE),
     lang="hi", Devanagari direct — A/B-tested clean, no "anus"
     artifact (the artifact only appeared WITHOUT lang="hi").
     KOKORO_TTS=off skips it. Model is a lazy singleton.
  2. Google Cloud TTS, voice hi-IN-Neural2-B (GOOGLE_TTS_VOICE) — only
     when GOOGLE_TTS_API_KEY is set; it handles Devanagari natively.
  3. Azure Speech (AZURE_SPEECH_KEY + AZURE_SPEECH_REGION, default
     centralindia), voice hi-IN-SwaraNeural with hi-IN-MadhurNeural
     fallback — same voice family as edge-tts but with full SSML
     control (Rahasya Bharat pattern). Skipped when no key is set.
  4. edge-tts, voice hi-IN-MadhurNeural, rate +1% (TTS_RATE), pitch -2Hz (TTS_PITCH)
Narration is sentence-by-sentence; _tts_normalize converts digits to
Hindi words and known Latin words to Devanagari for TTS only —
captions always show the original script.
Visuals: Wikimedia real photos -> Agnes AI -> Pollinations -> Pixabay/Pexels.
Ken Burns: zoompan z='min(zoom+0.0007,1.14)', s=1080x1920, fps=30.
Hook/title overlay: Noto Sans Devanagari Bold, hook white fontsize 84
black border 3, title gold 0xEEC45E fontsize 64.
Captions: word-timed via faster-whisper (words always the script's own),
fallback to sentence captions from TTS timings. Never block the build.
Music: assets/music.json, free CC tracks, volume 0.25 (MUSIC_VOLUME),
fade-in 2s, looped/trimmed to video length. Tracks are bundled in the
repo as base64 (assets/music/*.b64) and decoded first — no download,
no 429 risk; the URL download is fallback only.
Captions: karaoke ASS (gold spoken word) via word_captions.build_ass,
fallback to sentence SRT from TTS timings. Never block the build.
Sentence audio: auto-editor trims dead air (--margin 0.35s) when the
CLI is present, with a 0.08s gap between sentences; any trim failure
keeps the original audio.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_body import split_script_sentences  # noqa: E402
from hindi_numbers import convert_for_tts  # noqa: E402
from stock_media import fetch_visuals_with_credits  # noqa: E402
from thumbnail import make_thumbnail  # noqa: E402
from fetch_photos import related_queries_from_text  # noqa: E402
from word_captions import (  # noqa: E402
    SRT_FONT_SIZE, SRT_MARGIN_LR, SRT_MARGIN_V, build_ass, to_srt,
    word_timings)

W, H = 1080, 1920
FPS = 30
TARGET_MIN, TARGET_MAX = 60, 90
# NOTE (2026-12-08): env vars set to an EMPTY string must fall back to
# the default, not to "". GitHub Actions expands an unset repo
# variable/secret to "" (e.g. daily-video.yml sets
# KOKORO_TTS_VOICE: ${{ vars.KOKORO_TTS_VOICE }} and that variable
# does not exist), so os.environ.get(X, default) returned "" in the
# runner — voice "" broke the gate test AND would have broken real
# Kokoro calls. `or` treats absent and empty identically.
KOKORO_VOICE = os.environ.get("KOKORO_TTS_VOICE") or "hm_omega"
GOOGLE_TTS_VOICE = os.environ.get("GOOGLE_TTS_VOICE") or "hi-IN-Neural2-B"
AZURE_TTS_VOICE = os.environ.get("AZURE_TTS_VOICE") or "hi-IN-SwaraNeural"
AZURE_TTS_FALLBACK_VOICE = "hi-IN-MadhurNeural"
TTS_RATE = os.environ.get("TTS_RATE") or "+1%"
TTS_PITCH = os.environ.get("TTS_PITCH") or "-2Hz"
MUSIC_VOLUME = float(os.environ.get("MUSIC_VOLUME") or "0.25")
# Silence between sentences (seconds) — speech must not sound clipped.
SENTENCE_GAP = 0.08
HOOK_FONTSIZE, TITLE_FONTSIZE = 84, 64
TITLE_GOLD = (238, 196, 94)  # 0xEEC45E
WHITE = (255, 255, 255)
BG = (12, 12, 28)
ACCENT = (255, 196, 0)

DEV_BOLD = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"
DEV_REG = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"
LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
LATIN_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
DEV_RE = re.compile(r"[\u0900-\u097F\uA8E0-\uA8FF]+")

# --- text helpers (mixed Devanagari/Latin, Pillow has no font fallback) ---
from PIL import Image, ImageDraw, ImageFont  # noqa: E402


def font_for(run, size, bold=True):
    path = (DEV_BOLD if bold else DEV_REG) if DEV_RE.search(run) \
        else (LATIN_BOLD if bold else LATIN_REG)
    if not os.path.exists(path):
        path = LATIN_BOLD
    return ImageFont.truetype(path, size)


def split_runs(text):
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


def text_width(draw, text, size, bold=True):
    return sum(draw.textlength(r, font=font_for(r, size, bold))
               for _, r in split_runs(text))


def draw_mixed(draw, xy, text, size, fill, bold=True, stroke=0, stroke_fill=None):
    x, y = xy
    for _, run in split_runs(text):
        f = font_for(run, size, bold)
        kw = {"stroke_width": stroke} if stroke else {}
        if stroke_fill is not None:
            kw["stroke_fill"] = stroke_fill
        draw.text((x, y), run, font=f, fill=fill, **kw)
        x += draw.textlength(run, font=f)
    return x


def wrap(draw, text, size, max_width, bold=True):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if text_width(draw, trial, size, bold) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def sentences(script):
    # Abbreviation-aware (Dec 14): "पी. जयराज" must never split at the
    # initial's period — headline, detail lines and TTS all use this.
    return split_script_sentences(script)


# --- Devanagari -> Roman (Hinglish) transliteration -----------------------
# --- TTS normalization (Rahasya Bharat, copied pattern) -----------------
# Kokoro lang="hi" speaks Devanagari DIRECTLY and cleanly (A/B-tested:
# lang="hi" transcription has no "anus" artifact; without lang it
# appended one after every sentence). So Devanagari is NEVER romanized
# for TTS — the earlier devanagari_to_roman() workaround is deleted.
# Latin words in the script (Instagram, subscribe...) are mapped to
# Devanagari so the Hindi voice does not mangle them, and digits become
# Hindi words via hindi_numbers.convert_for_tts. Captions keep the
# original script; this is TTS-only.
_TTS_LATIN_MAP = {
    "instagram": "इंस्टाग्राम", "facebook": "फ़ेसबुक",
    "youtube": "यूट्यूब", "whatsapp": "व्हाट्सऐप",
    "telegram": "टेलीग्राम", "twitter": "ट्विटर",
    "subscribe": "सब्सक्राइब", "subscribed": "सब्सक्राइब किया",
    "subscriber": "सब्सक्राइबर", "subscribers": "सब्सक्राइबर्स",
    "follow": "फ़ॉलो", "followers": "फ़ॉलोवर्स",
    "comment": "कमेंट", "comments": "कमेंट्स",
    "channel": "चैनल", "like": "लाइक", "share": "शेयर",
    "shorts": "शॉर्ट्स", "video": "वीडियो", "videos": "वीडियो",
    "reels": "रील्स", "reel": "रील", "post": "पोस्ट",
    "online": "ऑनलाइन", "link": "लिंक", "page": "पेज",
    "unesco": "यूनेस्को", "dna": "डीएनए", "ai": "एआई",
}


def _tts_normalize(text):
    """Numbers -> Hindi words, then known Latin words -> Devanagari.
    Applied before EVERY TTS engine, not just Kokoro."""
    text = convert_for_tts(text)

    def repl(m):
        return _TTS_LATIN_MAP.get(m.group(0).lower(), m.group(0))
    return re.sub(r"[A-Za-z]+", repl, text)


def _rate_float():
    """TTS_RATE '+1%' -> 1.01 (Kokoro speed / Google speakingRate)."""
    try:
        return 1.0 + float(TTS_RATE.strip().rstrip("%")) / 100.0
    except Exception:  # noqa: BLE001
        return 1.0


def _audio_duration(path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path], text=True).strip()
        return float(out)
    except Exception:  # noqa: BLE001
        return 0.0


# --- video duration rule (Problem 3) --------------------------------------
# A build once shipped an 85.3s video for 86.4s of narration — the last
# sentence was cut. Root causes: the target length came from summed
# per-sentence ffprobe durations, which under-measure the concatenated
# MP3 by ~1s, and `-shortest` then truncated the output to the
# (shorter) video stream. The rule now: the video length comes from
# the ACTUAL narration file (ffprobe) plus a tail, and the built file
# is measured and verified before it may ship.
TAIL_SECONDS = 1.5  # tail after the last word: narration + 1.5s
MIN_TAIL_SECONDS = 1.0  # verification bar: video >= audio + 1.0s


def compute_video_duration(audio_duration, tail=TAIL_SECONDS):
    """Output duration for a narration of `audio_duration` seconds:
    the full narration plus a `tail` second tail. Pure function — the
    video length is decided by the real audio length, never by an
    estimate."""
    return max(0.0, float(audio_duration or 0.0)) + float(tail)


def check_durations(video_duration, audio_duration,
                    min_tail=MIN_TAIL_SECONDS):
    """True when the video fully contains the narration plus at least
    `min_tail` seconds — the last sentence's audio is inside the
    video. Pure function; verify_video_duration() is the ffprobe
    wrapper used after a build."""
    return float(video_duration) >= float(audio_duration) + float(min_tail)


def verify_video_duration(video_path, audio_path,
                          min_tail=MIN_TAIL_SECONDS):
    """Measure the built video and the narration with ffprobe and fail
    LOUDLY (RuntimeError -> non-zero exit) when the video is shorter
    than narration + `min_tail`. A cut video must never ship.
    Returns (video_duration, audio_duration) on success. When there
    is no narration audio there is nothing to verify."""
    if not audio_path or not os.path.exists(audio_path):
        return 0.0, 0.0
    video_dur = _audio_duration(video_path)
    audio_dur = _audio_duration(audio_path)
    if video_dur <= 0 or audio_dur <= 0:
        print(f"[video] WARNING: could not measure durations "
              f"(video {video_dur:.2f}s, audio {audio_dur:.2f}s) — "
              f"duration check skipped", file=sys.stderr)
        return video_dur, audio_dur
    if not check_durations(video_dur, audio_dur, min_tail):
        raise RuntimeError(
            f"VIDEO CUT: {video_path} is {video_dur:.2f}s but the "
            f"narration is {audio_dur:.2f}s — the last sentence would "
            f"be cut off (need >= {audio_dur + min_tail:.2f}s). "
            f"Refusing to ship.")
    print(f"[video] duration check OK: video {video_dur:.2f}s >= "
          f"narration {audio_dur:.2f}s + {min_tail:.1f}s tail")
    return video_dur, audio_dur


KOKORO_MODEL_URL = ("https://github.com/thewh1teagle/kokoro-onnx/releases/"
                      "download/model-files-v1.0/kokoro-v1.0.onnx")
KOKORO_VOICES_URL = ("https://github.com/thewh1teagle/kokoro-onnx/releases/"
                      "download/model-files-v1.0/voices-v1.0.bin")


def _download_file(url, dest, timeout=300):
    """Download url -> dest (urllib, with a browser UA). True on success.

    Verifies the file exists afterwards and is >1 MB; retries once.
    """
    import urllib.request
    for attempt in (1, 2):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "CelebrityNewx/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp, \
                    open(dest, "wb") as f:
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
            size = os.path.getsize(dest)
            if size > 1024 * 1024:
                print(f"[tts] downloaded {os.path.basename(dest)} "
                      f"({size / 1024 / 1024:.1f} MB)")
                return True
            print(f"[tts] download too small ({size} bytes): {url}")
        except Exception as e:  # noqa: BLE001
            print(f"[tts] download attempt {attempt} failed for {url}: {e}")
        if os.path.exists(dest):
            os.remove(dest)
    return False


def _ensure_kokoro_files(cache):
    """Download Kokoro model files when missing. Returns (model, voices)
    paths, or (None, None) if the download genuinely failed."""
    model = os.path.join(cache, "kokoro-v1.0.onnx")
    voices = os.path.join(cache, "voices-v1.0.bin")
    os.makedirs(cache, exist_ok=True)
    ok = True
    if not (os.path.exists(model) and os.path.getsize(model) > 1024 * 1024):
        print("[tts] Kokoro model missing — downloading kokoro-v1.0.onnx …")
        ok = _download_file(KOKORO_MODEL_URL, model) and ok
    if not (os.path.exists(voices) and os.path.getsize(voices) > 1024 * 1024):
        print("[tts] Kokoro voices missing — downloading voices-v1.0.bin …")
        ok = _download_file(KOKORO_VOICES_URL, voices) and ok
    if not ok:
        print("[tts] Kokoro model download FAILED — Kokoro will be skipped")
        return None, None
    return model, voices


_KOKORO_MODEL = None  # lazy singleton — the ~350 MB model is loaded
# once per run, not once per sentence (Rahasya Bharat pattern).


def _tts_kokoro(text, out_path):
    """Kokoro-82M, voice hm_omega, lang="hi". Downloads model files when
    missing instead of silently skipping; only skips if the download
    genuinely fails. Devanagari text is fed DIRECTLY with lang="hi" —
    A/B-tested clean (no "anus" artifact); the old romanization
    workaround is gone. Speed comes from TTS_RATE (+1% -> 1.01)."""
    global _KOKORO_MODEL
    try:
        from kokoro_onnx import Kokoro
    except ImportError:
        print("[tts] kokoro_onnx not installed — skipping Kokoro")
        return False
    cache = os.path.expanduser("~/.cache/kokoro")
    model, voices = _ensure_kokoro_files(cache)
    if not model or not voices:
        return False
    try:
        if _KOKORO_MODEL is None:
            _KOKORO_MODEL = Kokoro(model, voices)
        samples, sr = _KOKORO_MODEL.create(
            text, voice=KOKORO_VOICE, speed=_rate_float(), lang="hi")
        if samples is None or len(samples) == 0:
            raise RuntimeError("kokoro produced no audio")
        import soundfile as sf
        sf.write(out_path, samples, sr)
        return os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception as e:  # noqa: BLE001
        print(f"[tts] Kokoro failed: {e}")
        return False


def _tts_google(text, out_path):
    key = os.environ.get("GOOGLE_TTS_API_KEY")
    if not key:
        return False
    try:
        import requests
        r = requests.post(
            "https://texttospeech.googleapis.com/v1/text:synthesize?key=" + key,
            json={"input": {"text": text},
                  "voice": {"languageCode": "hi-IN", "name": GOOGLE_TTS_VOICE},
                  "audioConfig": {"audioEncoding": "MP3",
                                  "speakingRate": _rate_float()}},
            timeout=60)
        r.raise_for_status()
        import base64
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(r.json()["audioContent"]))
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[tts] Google TTS failed: {e}")
        return False


def _tts_azure(text, out_path):
    """Azure Speech REST (free tier) — SSML, hi-IN-SwaraNeural first,
    hi-IN-MadhurNeural if Swara fails (Rahasya Bharat pattern).
    Returns False (skip gracefully) when AZURE_SPEECH_KEY is unset or
    the call fails; never raises, so the chain falls through to
    edge-tts. Region defaults to centralindia."""
    key = os.environ.get("AZURE_SPEECH_KEY")
    if not key:
        return False
    region = os.environ.get("AZURE_SPEECH_REGION") or "centralindia"
    try:
        import requests
        from xml.sax.saxutils import escape as xml_escape
        for voice in (AZURE_TTS_VOICE, AZURE_TTS_FALLBACK_VOICE):
            ssml = ("<speak version='1.0' xml:lang='hi-IN'>"
                    f"<voice name='{voice}'>"
                    f"<prosody rate='{TTS_RATE}' pitch='{TTS_PITCH}'>"
                    f"{xml_escape(text)}</prosody></voice></speak>")
            r = requests.post(
                f"https://{region}.tts.speech.microsoft.com/"
                "cognitiveservices/v1",
                headers={"Ocp-Apim-Subscription-Key": key,
                         "Content-Type": "application/ssml+xml",
                         "X-Microsoft-OutputFormat":
                             "audio-24khz-96kbitrate-mono-mp3"},
                data=ssml.encode("utf-8"), timeout=120)
            if r.status_code == 200 and r.content:
                with open(out_path, "wb") as f:
                    f.write(r.content)
                return True
            print(f"[tts] Azure {voice} failed: HTTP {r.status_code}")
            if r.status_code in (401, 403):
                # Bad key/region — the fallback voice will fail the
                # same way; stop instead of burning a second call.
                return False
        return False
    except Exception as e:  # noqa: BLE001
        print(f"[tts] Azure TTS failed: {e}")
        return False


def _tts_edge(text, out_path):
    try:
        import edge_tts
        import asyncio

        async def _run():
            comm = edge_tts.Communicate(text, "hi-IN-MadhurNeural",
                                        rate=TTS_RATE, pitch=TTS_PITCH)
            await comm.save(out_path)
        asyncio.run(_run())
        return os.path.exists(out_path)
    except ImportError:
        # CLI fallback
        try:
            subprocess.run(["edge-tts", "--voice", "hi-IN-MadhurNeural",
                            "--rate", TTS_RATE, "--pitch", TTS_PITCH,
                            "--text", text, "--write-media", out_path],
                           check=True, capture_output=True)
            return os.path.exists(out_path)
        except Exception as e:  # noqa: BLE001
            print(f"[tts] edge-tts failed: {e}")
            return False
    except Exception as e:  # noqa: BLE001
        print(f"[tts] edge-tts failed: {e}")
        return False


def tts_sentence(text, out_path):
    """One sentence, first-success chain. Returns True if audio was made.

    Chain (Rahasya Bharat order): Kokoro FIRST — lang="hi", Devanagari
    direct, offline, no key — unless KOKORO_TTS=off. Then Google TTS
    (hi-IN-Neural2-B) when GOOGLE_TTS_API_KEY is set, then Azure Speech
    (hi-IN-SwaraNeural, MadhurNeural fallback) when AZURE_SPEECH_KEY is
    set, then edge-tts.
    _tts_normalize (Latin words -> Devanagari, digits -> Hindi words)
    is applied before EVERY engine; captions keep the original text."""
    spoken = _tts_normalize(text)
    chain = []
    if os.environ.get("KOKORO_TTS", "on").lower() != "off":
        chain.append(("Kokoro", _tts_kokoro))
    if os.environ.get("GOOGLE_TTS_API_KEY"):
        chain.append(("Google", _tts_google))
    if os.environ.get("AZURE_SPEECH_KEY"):
        chain.append(("Azure", _tts_azure))
    chain.append(("edge-tts", _tts_edge))
    for name, fn in chain:
        if fn(spoken, out_path):
            print(f"[tts] {name} OK for: {text[:40]}…")
            return True
    return False


def _silence_mp3(path, dur):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "anullsrc=r=44100:cl=mono", "-t", f"{dur:.3f}",
                    "-c:a", "libmp3lame", "-q:a", "4", path],
                   check=True, capture_output=True)


def _mean_volume_db(path):
    """ffmpeg volumedetect mean volume (dB); None if it cannot be read."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-v", "info", "-i", path, "-af", "volumedetect",
             "-f", "null", "-"],
            capture_output=True, text=True, timeout=30)
        m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr or "")
        return float(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        return None


def _trim_sentence_audio(path):
    """Auto-editor trim (Rahasya pattern): cut dead air at the edges of
    a sentence clip and shrink long internal pauses (--margin 0.35s).
    FAIL-SAFE: AUTOEDITOR_TRIM=off, tool missing, near-silent file,
    trim shrinking the clip by >30%, or any error — the ORIGINAL file
    is always used. Trimming happens before durations are probed, so
    sentence timings and captions never drift."""
    if os.environ.get("AUTOEDITOR_TRIM", "on").strip().lower() == "off":
        return path
    exe = shutil.which("auto-editor")
    if not exe:
        return path
    vol = _mean_volume_db(path)
    if vol is not None and vol < -45:
        return path  # near-silent file — do not touch it
    out = path.replace(".mp3", "_trim.mp3")
    try:
        r = subprocess.run([exe, path, "--margin", "0.35s", "--output", out],
                           capture_output=True, timeout=180)
        if r.returncode != 0 or not os.path.exists(out) \
                or os.path.getsize(out) < 1000:
            return path
        d0, d1 = _audio_duration(path), _audio_duration(out)
        if d0 <= 0 or d1 < 0.7 * d0 or d1 > d0 + 0.05:
            try:
                os.remove(out)
            except OSError:
                pass
            return path
        print(f"[trim] {os.path.basename(path)} {d0:.2f}s -> {d1:.2f}s")
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[trim] auto-editor failed, keeping original audio: {e}")
        return path


def build_narration(script, workdir):
    """Sentence-by-sentence TTS. Returns (audio_path or '', durations).

    Each sentence clip is auto-editor-trimmed when the CLI is present
    (fail-safe: original kept), and a SENTENCE_GAP silence is inserted
    between sentences. The gap is folded into the preceding sentence's
    duration so caption timings (built from durations) stay aligned
    with the concatenated audio."""
    os.makedirs(workdir, exist_ok=True)
    sents = sentences(script)
    parts, durations = [], []
    for i, sent in enumerate(sents):
        p = os.path.join(workdir, f"tts_{i:02d}.mp3")
        if tts_sentence(sent, p):
            p = _trim_sentence_audio(p)
            parts.append(p)
            durations.append(_audio_duration(p))
        else:
            durations.append(0.0)
    if not parts:
        return "", durations
    # 0.08s silence between sentence clips (skip if ffmpeg fails).
    try:
        gap_path = os.path.join(workdir, "gap.mp3")
        _silence_mp3(gap_path, SENTENCE_GAP)
        mixed = []
        for j, p in enumerate(parts):
            if j:
                mixed.append(gap_path)
            mixed.append(p)
        ok_idx = [i for i, d in enumerate(durations) if d > 0]
        for i in ok_idx[:-1]:
            durations[i] += SENTENCE_GAP
        parts = mixed
    except Exception as e:  # noqa: BLE001
        print(f"[video] sentence gap skipped ({e})")
    concat = os.path.join(workdir, "narration.mp3")
    with open(os.path.join(workdir, "tts_list.txt"), "w") as f:
        for p in parts:
            f.write(f"file '{os.path.abspath(p)}'\n")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", os.path.join(workdir, "tts_list.txt"),
                    "-c", "copy", concat], check=True, capture_output=True)
    return concat, durations


# --- visuals ---------------------------------------------------------------
def overlay_hook_title(img_path, hook, title, out_path):
    """Burn hook (white 84, border 3) + title (gold 64) onto an image."""
    img = Image.open(img_path).convert("RGB").resize((W, H))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 10], fill=ACCENT)
    y = 140
    if hook:
        for line in wrap(draw, hook, HOOK_FONTSIZE, W - 120)[:3]:
            draw_mixed(draw, (60, y), line, HOOK_FONTSIZE, WHITE,
                       stroke=3, stroke_fill=(0, 0, 0))
            y += 110
    if title:
        y += 40
        for line in wrap(draw, title, TITLE_FONTSIZE, W - 120)[:2]:
            draw_mixed(draw, (60, y), line, TITLE_FONTSIZE, TITLE_GOLD,
                       stroke=2, stroke_fill=(0, 0, 0))
            y += 84
    img.save(out_path)
    return out_path


def slide_image(text, label, out_path, hook=False):
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, W, 14], fill=ACCENT)
    draw_mixed(draw, (70, 90), label, 44, ACCENT)
    y = 320
    size = HOOK_FONTSIZE if hook else 64
    for line in wrap(draw, text, size, W - 140)[:5]:
        draw_mixed(draw, (70, y), line, size, WHITE,
                   stroke=3 if hook else 0,
                   stroke_fill=(0, 0, 0) if hook else None)
        y += 108 if hook else 92
    draw_mixed(draw, (70, H - 110), "Celebrity_newx", 40, ACCENT)
    img.save(out_path)
    return out_path


def ken_burns_segment(photo, duration, out_path):
    """Zoompan Ken Burns: z='min(zoom+0.0007,1.14)', s=1080x1920, fps=30."""
    cmd = ["ffmpeg", "-y", "-loop", "1", "-i", photo,
           "-vf", ("zoompan=z='min(zoom+0.0007,1.14)':d=%d:s=1080x1920:fps=30,"
                    "format=yuv420p" % max(1, int(round(duration * FPS)))),
           "-t", str(duration), "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-r", "30", out_path]
    subprocess.run(cmd, check=True, capture_output=True)
    return out_path


def still_segment(image, duration, out_path):
    cmd = ["ffmpeg", "-y", "-loop", "1", "-i", image, "-t", str(duration),
           "-vf", "scale=1080:1920,format=yuv420p",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", out_path]
    subprocess.run(cmd, check=True, capture_output=True)
    return out_path


def _decode_bundle(b64_path, dest):
    """Repo-bundled base64 track -> real audio file (no download).
    (Binary audio cannot be pushed through the GitHub API, so tracks
    live in the repo as .b64; checkout brings them along.)"""
    import base64
    with open(b64_path, encoding="utf-8") as f:
        raw = base64.b64decode(f.read())
    with open(dest, "wb") as f:
        f.write(raw)
    return dest


def music_track(slot, assets_dir="assets"):
    """Pick a track from assets/music.json for the slot.

    Per track, in order: (1) repo-BUNDLED base64 (.b64 next to the
    track name — decoded, no download, no 429 risk), (2) a local audio
    file already in assets/music/, (3) download from the track URL
    with a browser-style UA. Music never blocks the build: "" when
    nothing works."""
    path = os.path.join(assets_dir, "music.json")
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    tracks = data.get("slots", {}).get(slot) or data.get("tracks", [])
    if not tracks:
        return ""
    music_dir = os.path.join(assets_dir, "music")
    for t in tracks:
        fname = os.path.basename(t.get("file", "") or "track.mp3")
        dest = os.path.join(music_dir, fname)
        bundle = dest + ".b64"
        if os.path.exists(bundle):
            try:
                if not os.path.exists(dest):
                    _decode_bundle(bundle, dest)
                if os.path.getsize(dest) > 1024:
                    print(f"[music] bundled: {t.get('title', fname)}")
                    return dest
                print(f"[music] bundled track too small: {fname}")
            except Exception as e:  # noqa: BLE001
                print(f"[music] bundle decode failed for {fname}: {e}")
        if os.path.exists(dest) and os.path.getsize(dest) > 1024:
            return dest
    # Fallback only: download from the track URL. Wikimedia Commons
    # returns HTTP 403 to urllib's default "Python-urllib/..."
    # User-Agent, so download with a browser-style UA. A failed track
    # is skipped quietly — music must never block the build.
    for t in tracks:
        u = t.get("url", "")
        if not u:
            continue
        dest = os.path.join(music_dir,
                            os.path.basename(t.get("file", "track.mp3")))
        if os.path.exists(dest) and os.path.getsize(dest) > 1024:
            return dest
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            import urllib.request
            req = urllib.request.Request(
                u, headers={"User-Agent": "CelebrityNewx/1.0 (contact: celebrity_newx)"})
            with urllib.request.urlopen(req, timeout=60) as resp, \
                    open(dest, "wb") as f:
                f.write(resp.read())
            if os.path.getsize(dest) > 1024:
                return dest
            os.remove(dest)
        except Exception:  # noqa: BLE001
            if os.path.exists(dest):
                os.remove(dest)
            continue
    return ""


def _mix_filters(music_idx, has_narration, total):
    """Voice + music filter chain, Rahasya style. amix normalize=0 is
    REQUIRED — the default normalize=1 halves every input (the old
    'music inaudible' bug). alimiter stops the summed mix clipping;
    2s fade-in, 4s fade-out. Returns filter strings; the narration
    branch ends in [aout], the music-only branch in [a_music]."""
    fade_out = max(0.0, total - 4)
    filt = [f"[{music_idx}:a]volume={MUSIC_VOLUME},"
            f"afade=t=in:st=0:d=2,"
            f"afade=t=out:st={fade_out:.1f}:d=4[a_music]"]
    if has_narration:
        filt.append("[1:a][a_music]amix=inputs=2:duration=first:"
                    "dropout_transition=0:normalize=0[mixed]")
        filt.append("[mixed]alimiter=limit=0.95[aout]")
    return filt


def _query_matches_sentence(query, sentence):
    """Does this narration sentence mention the related entity the
    photo was fetched for? Full-query substring first (Hindi queries
    from the script match verbatim, e.g. 'डिस्को डांसर'), else any
    distinctive word of the query (length >= 3)."""
    if not query or not sentence:
        return False
    if query.strip() in sentence:
        return True
    words = re.split(r"\s+", query.strip())
    return any(len(w) >= 3 and w in sentence for w in words)


def assign_photos(photos, n_segments, sents=None, photo_queries=None):
    """Which photo each narration segment shows.

    Round-robin over ALL fetched photos, so a video with 4 photos
    and 7 segments shows photos 0,1,2,3,0,1,2 — never one photo for
    the whole video when more exist. Adjacent segments never repeat
    the same photo (with >= 2 photos). Returns a list of photo paths
    (or [] when there are no photos — the caller falls back to
    generated slides).

    When sents + photo_queries are given, a photo fetched for a
    related entity (film / award / co-star) is shown ONLY on a
    segment whose sentence mentions that entity; every other segment
    rotates the person's own photos. A related photo no sentence
    mentions is never shown. This matters because a related query's
    Commons results need not depict the person at all — 2026-12-08:
    'Disco Dancer' returned generic disco-dancer images that blind
    round-robin put on the Dadasaheb Phalke award sentence. When
    there are no person photos at all, fall back to plain round-robin
    over everything (a thin-query video still needs visuals)."""
    if not photos or n_segments <= 0:
        return []
    if len(photos) == 1:
        return [photos[0]] * n_segments
    if not sents or not photo_queries:
        return [photos[i % len(photos)] for i in range(n_segments)]
    queries = list(photo_queries) + [None] * max(
        0, len(photos) - len(photo_queries))
    person = [p for p, q in zip(photos, queries) if not q]
    scene = [(p, q) for p, q in zip(photos, queries) if q]
    if not person:
        return [photos[i % len(photos)] for i in range(n_segments)]
    assigned = []
    person_idx = 0
    scene_idx = {}
    for i in range(n_segments):
        sent = sents[i] if i < len(sents) else ""
        matched = [p for p, q in scene
                   if _query_matches_sentence(q, sent)]
        pick = None
        if matched:
            k = scene_idx.get(matched[0], 0)
            cand = matched[k % len(matched)]
            scene_idx[matched[0]] = k + 1
            if not assigned or cand != assigned[-1]:
                pick = cand
        if pick is None:
            # Next person photo, skipping one that would repeat the
            # previous segment.
            for _ in range(len(person)):
                cand = person[person_idx % len(person)]
                person_idx += 1
                if not assigned or cand != assigned[-1]:
                    pick = cand
                    break
            if pick is None:
                pick = person[person_idx % len(person)]
                person_idx += 1
        assigned.append(pick)
    return assigned


def resolve_image_query(script, hook, topic, image_query=None):
    """What to search Commons for: the explicit --image-query first,
    else the story's ENTITY (person/film name from the script — never
    the bucket/category name: --topic "bollywood" used to fetch
    generic Bollywood photos instead of the person). Falls back to
    the topic string when no entity can be found."""
    if image_query and image_query.strip():
        return image_query.strip()
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "agents"))
        from script_agent import extract_entity_for_hook  # noqa: E402
        entity = extract_entity_for_hook(hook or topic, script)
        if entity:
            return entity
    except Exception:  # noqa: BLE001 - topic fallback below
        pass
    return (topic or "").strip()


# --- main build ------------------------------------------------------------
def load_script(args):
    """Script text + hook + topic, from drafts/news/script file."""
    if args.script:
        with open(args.script, encoding="utf-8") as f:
            return f.read(), "", args.topic or "celebrity"
    if args.drafts:
        with open(args.drafts, encoding="utf-8") as f:
            drafts = json.load(f).get("drafts", [])
        if drafts:
            d = drafts[0]
            return d["script"], d.get("hook", ""), args.topic or "celebrity"
    if args.news:
        with open(args.news, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
        if items:
            script = "\n".join(i["title"] for i in items)
            return script, items[0]["title"], items[0].get("topic", "celebrity")
    raise SystemExit("No script/news provided — pass --script, --drafts or --news")


def make_video(script, hook, topic, slot, out_path, workdir="output/work",
               image_query=None, related_queries=None):
    os.makedirs(workdir, exist_ok=True)
    sents = sentences(script)
    # The hook is the script's first line when the caller did not pass
    # one separately (--script mode): without this, the thumbnail was
    # built with an empty hook and showed no text at all.
    if not (hook or "").strip() and sents:
        hook = sents[0]
    narration, durations = build_narration(script, os.path.join(workdir, "tts"))
    narration_dur = _audio_duration(narration) if narration else 0.0
    if narration_dur > 0:
        # Duration from the ACTUAL narration file (ffprobe), never from
        # summed per-sentence estimates: the old sum under-measured the
        # concatenated MP3 by ~1s (86.4s audio, 85.3s video) and the
        # last sentence was cut. No cap: trimming to fit a target
        # would cut the narration.
        total = compute_video_duration(narration_dur)
        if total > TARGET_MAX:
            print(f"[video] WARNING: narration {narration_dur:.1f}s + "
                  f"{TAIL_SECONDS:.1f}s tail = {total:.1f}s exceeds the "
                  f"{TARGET_MAX}s target — keeping the full narration, "
                  f"never cutting it")
    else:
        total = sum(d for d in durations if d > 0)
        if total < TARGET_MIN:
            # Estimate from words when TTS is unavailable (~0.45s/word).
            total = max(total, len(script.split()) * 0.45)
        if total > TARGET_MAX:
            print(f"[video] narration estimate {total:.0f}s exceeds "
                  f"{TARGET_MAX}s — trimming visuals to fit")
            total = TARGET_MAX
    print(f"[video] target duration {total:.1f}s, {len(sents)} sentences")

    # Visuals: Wikimedia real photos of the PERSON (never the bucket
    # name — --topic "bollywood" used to fetch generic photos) ->
    # related entities (film / co-star / director / award) -> Commons
    # category -> AI scene. Target: >= 4 distinct photos per video.
    query = resolve_image_query(script, hook, topic, image_query)
    extra = list(related_queries or [])
    for q in related_queries_from_text(script):
        if q not in extra:
            extra.append(q)
    topic_dict = {"title": hook or topic, "image_query": query,
                  "stock_query": topic}
    photos, clips, photo_credits, photo_queries = \
        fetch_visuals_with_credits(
            topic_dict, os.path.join(workdir, "media"), limit=6,
            extra_queries=extra)
    # Photo credits go in the video DESCRIPTION only — never on screen.
    # Persisted as a sidecar so gen_meta / run.py can append them to
    # the description when it is assembled.
    if photo_credits:
        with open(os.path.join(workdir, "photo_credits.txt"), "w",
                  encoding="utf-8") as f:
            f.write(photo_credits)
        print(f"[video] photo credits: {photo_credits}")
    print(f"[video] visuals: {len(photos)} photos, {len(clips)} clips")

    # Thumbnail for EVERY video (1080x1920, hook + brand on the best
    # photo) — also the video's FIRST FRAME, so the video opens on
    # the thumbnail, not on a plain slide. Built before the segments.
    thumb_path = out_path.replace(".mp4", "_thumbnail.jpg")
    thumb = ""
    if photos:
        thumb = make_thumbnail(photos[0], hook or "", thumb_path)
    if not thumb:
        # No photo: thumbnail from a title slide, so every video
        # still gets a cover — never a missing thumbnail.
        slide_path = os.path.join(workdir, "thumb_slide.png")
        slide_image(hook or topic, f"{topic} • Celebrity_newx",
                    slide_path, hook=True)
        thumb = make_thumbnail(slide_path, hook or "", thumb_path)
    print(f"[video] thumbnail: {thumb or 'FAILED — no thumbnail'}")

    # One segment per sentence; durations from TTS or evenly split.
    seg_durs = []
    if durations and any(durations):
        seg_durs = [d if d > 0 else total / max(1, len(sents)) for d in durations]
    else:
        seg_durs = [total / max(1, len(sents))] * len(sents)
    # Normalise to total.
    scale = total / sum(seg_durs) if sum(seg_durs) else 1
    seg_durs = [d * scale for d in seg_durs]

    segments = []
    probe = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(probe)
    # Round-robin over ALL fetched photos — never one photo for the
    # whole video when more exist. Related-entity photos only on
    # sentences that mention them (see assign_photos).
    seg_photos = assign_photos(photos, len(sents), sents, photo_queries)
    distinct_used = len(set(seg_photos))
    print(f"[video] photos used: {distinct_used} distinct in "
          f"{len(sents)} segments (query={query!r})")
    for i, (sent, dur) in enumerate(zip(sents, seg_durs)):
        dur = max(2.0, dur)
        seg = os.path.join(workdir, f"seg_{i:02d}.mp4")
        img_path = os.path.join(workdir, f"frame_{i:02d}.png")
        if photos:
            photo = seg_photos[i]
            if i == 0 and thumb:
                # First frame IS the thumbnail (hook + brand on the
                # best photo) — the video opens on its cover.
                still_segment(thumb, dur, seg)
            elif i == 0:
                overlay_hook_title(photo, hook or sent, topic, img_path)
                still_segment(img_path, dur, seg)
            else:
                ken_burns_segment(photo, dur, seg)
        else:
            slide_image(sent, f"{topic} • Celebrity_newx", img_path, hook=(i == 0))
            still_segment(img_path, dur, seg)
        segments.append(seg)

    # Concat segments.
    list_path = os.path.join(workdir, "segments.txt")
    with open(list_path, "w") as f:
        for s in segments:
            f.write(f"file '{os.path.abspath(s)}'\n")
    silent = os.path.join(workdir, "silent.mp4")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
                    "-c", "copy", silent], check=True, capture_output=True)

    # Captions (word-timed karaoke ASS; SRT fallback; never block).
    timings = word_timings(script, narration or None, total, durations or None)
    srt_path = os.path.join(workdir, "captions.srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(to_srt(timings))
    with open(os.path.join(workdir, "captions.json"), "w", encoding="utf-8") as f:
        json.dump(timings, f, ensure_ascii=False, indent=2)
    ass_path = os.path.join(workdir, "captions.ass")
    use_ass = False
    try:
        build_ass(timings, ass_path)
        use_ass = os.path.getsize(ass_path) > 0
        if use_ass:
            print("[video] karaoke ASS captions ready")
    except Exception as e:  # noqa: BLE001
        print(f"[video] ASS captions failed ({e}) — SRT fallback")

    # Final mux: video + narration + music (0.25, fade-in 2s) + captions.
    # NO `-shortest`: it truncated the output to the (slightly shorter)
    # video stream and cut the last sentence. `-t total` caps the
    # length, and tpad clones the last frame so the video track itself
    # reaches `total` even when the concatenated segments fall a few
    # frames short.
    cmd = ["ffmpeg", "-y", "-i", silent]
    filters, maps = [], ["-map", "0:v"]
    if narration:
        cmd += ["-i", narration]
        maps += ["-map", "1:a"]
    music = music_track(slot)
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        idx = 2 if narration else 1
        filters.extend(_mix_filters(idx, bool(narration), total))
        if narration:
            maps += ["-map", "[aout]"]
        else:
            maps += ["-map", "[a_music]"]
    elif not narration:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        maps += ["-map", "1:a"]
    if filters:
        cmd += ["-filter_complex", ";".join(filters)]
    cmd += maps + ["-vf", f"tpad=stop_mode=clone:stop_duration={total:.3f}",
                   "-t", str(total), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                   "-r", "30", "-c:a", "aac", out_path]
    # Try with captions; if the subtitles filter fails, rebuild without it.
    captioned = out_path.replace(".mp4", "_cap.mp4")
    if use_ass:
        # ASS carries its own karaoke style — force_style would break it.
        cap_cmd = ["ffmpeg", "-y", "-i", out_path, "-vf",
                   f"subtitles={ass_path}",
                   "-c:a", "copy", captioned]
    else:
        # SRT is rendered by libass at its default 384x288 playres, so
        # the force_style numbers are playres units (see SRT_* in
        # word_captions.py): FontSize 8 -> ~53px, margins 21 -> ~59px
        # on the 1080x1920 canvas — the same safe area as the ASS path.
        cap_cmd = ["ffmpeg", "-y", "-i", out_path, "-vf",
                   f"subtitles={srt_path}:force_style='FontName=Noto Sans Devanagari,FontSize={SRT_FONT_SIZE},PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,BorderStyle=1,Outline=2,MarginL={SRT_MARGIN_LR},MarginR={SRT_MARGIN_LR},MarginV={SRT_MARGIN_V}'",
                   "-c:a", "copy", captioned]
    subprocess.run(cmd, check=True, capture_output=True)
    try:
        subprocess.run(cap_cmd, check=True, capture_output=True)
        os.replace(captioned, out_path)
        print("[video] captions burnt in")
    except subprocess.CalledProcessError:
        print("[video] captions filter failed — keeping video without burnt captions")
    # Duration verification (Problem 3): the built video must contain
    # the whole narration + tail. Fails loudly (non-zero exit) instead
    # of shipping a cut video.
    if narration:
        verify_video_duration(out_path, narration)
    print(f"Wrote {out_path} ({total:.0f}s, 1080x1920, 30fps)")
    return out_path


def main():
    ap = argparse.ArgumentParser(description="Build 1080x1920 Hindi news video.")
    ap.add_argument("--news", default="")
    ap.add_argument("--drafts", default="")
    ap.add_argument("--script", default="")
    ap.add_argument("--topic", default="")
    ap.add_argument("--image-query", default="",
                    help="Person/film name to search Commons for "
                         "(default: entity extracted from the script; "
                         "never the bucket/category name)")
    ap.add_argument("--related-query", default=[], action="append",
                    help="Related entity (film/co-star/director/award) "
                         "to top up photos with; repeatable")
    ap.add_argument("--slot", default="06:00")
    ap.add_argument("--out", default="output/video.mp4")
    ap.add_argument("--workdir", default="output/work")
    args = ap.parse_args()
    script, hook, topic = load_script(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    make_video(script, hook, topic, args.slot, args.out, args.workdir,
               image_query=args.image_query or None,
               related_queries=args.related_query or None)


if __name__ == "__main__":
    main()
