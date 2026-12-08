#!/usr/bin/env python3
"""Video builder — Rahasya §7-§8, adapted for Celebrity_newx Hindi news.

Canvas 1080x1920, 30fps, H.264 MP4, 60-90 seconds.
TTS chain (first success wins; video never stops for TTS):
  1. Google Cloud TTS, voice hi-IN-Neural2-B (GOOGLE_TTS_VOICE) — only
     when GOOGLE_TTS_API_KEY is set; it handles Devanagari natively.
  2. Kokoro-82M via kokoro-onnx, voice hm_omega (KOKORO_TTS_VOICE),
     fed ROMAN Hindi: Devanagari-direct Kokoro appends an "anus/enus"
     sound at the end of every utterance (verified by transcription).
  3. edge-tts, voice hi-IN-MadhurNeural, rate +1% (TTS_RATE), pitch -2Hz (TTS_PITCH)
Narration is sentence-by-sentence; digits are converted for TTS only
(see hindi_numbers.py) — captions always show the original digits.
Visuals: Wikimedia real photos -> Agnes AI -> Pollinations -> Pixabay/Pexels.
Ken Burns: zoompan z='min(zoom+0.0007,1.14)', s=1080x1920, fps=30.
Hook/title overlay: Noto Sans Devanagari Bold, hook white fontsize 84
black border 3, title gold 0xEEC45E fontsize 64.
Captions: word-timed via faster-whisper (words always the script's own),
fallback to sentence captions from TTS timings. Never block the build.
Music: assets/music.json, free CC tracks, volume 0.25 (MUSIC_VOLUME),
fade-in 2s, looped/trimmed to video length.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hindi_numbers import convert_for_tts  # noqa: E402
from stock_media import fetch_visuals  # noqa: E402
from word_captions import word_timings, to_srt  # noqa: E402

W, H = 1080, 1920
FPS = 30
TARGET_MIN, TARGET_MAX = 60, 90
KOKORO_VOICE = os.environ.get("KOKORO_TTS_VOICE", "hm_omega")
GOOGLE_TTS_VOICE = os.environ.get("GOOGLE_TTS_VOICE", "hi-IN-Neural2-B")
TTS_RATE = os.environ.get("TTS_RATE", "+1%")
TTS_PITCH = os.environ.get("TTS_PITCH", "-2Hz")
MUSIC_VOLUME = float(os.environ.get("MUSIC_VOLUME", "0.25"))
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
    return [s.strip() for s in re.split(r"(?<=[।.!?])\s+", script.strip()) if s.strip()]


# --- Devanagari -> Roman (Hinglish) transliteration -----------------------
# Kokoro's Devanagari handling appends an "anus/enus" sound at the end of
# EVERY Hindi utterance (verified by transcription), while the SAME
# sentence in Roman letters is clean. So Kokoro is always fed Roman
# Hindi; captions still show the original Devanagari. Google TTS and
# edge-tts handle Devanagari natively and are NOT romanized.
_DEV_RE = re.compile(r"[\u0900-\u097F]+")
_ROMAN_CONS = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n',
    'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'n',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n',
    'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm',
    'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 'sh', 'ष': 'sh',
    'स': 's', 'ह': 'h', 'क्ष': 'ksh', 'त्र': 'tr', 'ज्ञ': 'gy',
    'क़': 'q', 'ख़': 'kh', 'ग़': 'g', 'ज़': 'z', 'फ़': 'f',
    'ड़': 'r', 'ढ़': 'rh',
}
_ROMAN_VOWEL = {'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u',
                'ऊ': 'oo', 'ऋ': 'ri', 'ए': 'e', 'ऐ': 'ai', 'ओ': 'o',
                'औ': 'au', 'ऑ': 'o', 'ऍ': 'e'}
_ROMAN_SIGN = {'ा': 'aa', 'ि': 'i', 'ी': 'ee', 'ु': 'u', 'ू': 'oo',
               'ृ': 'ri', 'े': 'e', 'ै': 'ai', 'ो': 'o', 'ौ': 'au',
               'ॉ': 'o'}
# Acronyms spoken letter-by-letter (आईपीएल -> IPL, not "aaipeeel").
_ROMAN_ACRONYMS = {'आईपीएल': 'IPL', 'बीसीसीआई': 'BCCI', 'आरसीबी': 'RCB',
                    'सीएसके': 'CSK', 'एमआई': 'MI', 'केकेआर': 'KKR',
                    'आरआर': 'RR', 'एसआरएच': 'SRH', 'डीसी': 'DC',
                    'पीबीकेएस': 'PBKS', 'जीटी': 'GT', 'एलएसजी': 'LSG',
                    'पीएम': 'PM', 'सीएम': 'CM', 'बीजेपी': 'BJP',
                    'यूपी': 'UP', 'एमपी': 'MP', 'टी20': 'T20'}


def _roman_word(w):
    """Transliterate one Devanagari word to Roman Hindi."""
    if w in _ROMAN_ACRONYMS:
        return _ROMAN_ACRONYMS[w]
    out = []
    i, n = 0, len(w)
    pending_a = False  # previous consonant waiting for its inherent 'a'
    while i < n:
        ch = w[i]
        if i + 1 < n and w[i + 1] == '़' and ch + '़' in _ROMAN_CONS:
            if pending_a:
                out.append('a')
            out.append(_ROMAN_CONS[ch + '़'])
            pending_a = True
            i += 2
            continue
        if ch in _ROMAN_CONS:
            if pending_a:
                out.append('a')
            out.append(_ROMAN_CONS[ch])
            pending_a = True
        elif ch in _ROMAN_VOWEL:
            if pending_a:
                out.append('a')
                pending_a = False
            out.append(_ROMAN_VOWEL[ch])
            if i + 1 < n and w[i + 1] == '़':  # ऑ / ऍ decomposed form
                i += 1
        elif ch in _ROMAN_SIGN:  # vowel sign replaces the inherent 'a'
            pending_a = False
            out.append(_ROMAN_SIGN[ch])
        elif ch == '्':  # virama: suppress inherent 'a'
            pending_a = False
        elif ch in ('ं', 'ँ'):  # anusvara / chandrabindu
            pending_a = False
            out.append('n')
        elif ch == 'ः':
            pending_a = False
            out.append('h')
        else:
            if pending_a:
                out.append('a')
                pending_a = False
            out.append(ch)
        i += 1
    # Word-final inherent 'a' is silent in Hindi (खबर -> khabar).
    return ''.join(out)


def devanagari_to_roman(text):
    """Devanagari Hindi -> Roman (Hinglish) letters. Latin text, digits
    and punctuation pass through unchanged; the Devanagari danda is
    turned into a full stop so no Devanagari code point remains."""
    text = text.replace("।", ".").replace("॥", ".")
    return _DEV_RE.sub(lambda m: _roman_word(m.group(0)), text)


# --- TTS chain -------------------------------------------------------------
def _audio_duration(path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path], text=True).strip()
        return float(out)
    except Exception:  # noqa: BLE001
        return 0.0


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


def _tts_kokoro(text, out_path):
    """Kokoro-82M, voice hm_omega. Downloads model files when missing
    instead of silently skipping; only skips if the download genuinely
    fails. Text is romanized first: Devanagari fed straight to Kokoro
    appends an 'anus/enus' sound at the end of every utterance, while
    the same sentence in Roman letters is clean (verified by
    transcription)."""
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
        kokoro = Kokoro(model, voices)
        samples, sr = kokoro.create(devanagari_to_roman(text),
                                    voice=KOKORO_VOICE, speed=1.0)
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
                  "audioConfig": {"audioEncoding": "MP3"}},
            timeout=60)
        r.raise_for_status()
        import base64
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(r.json()["audioContent"]))
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[tts] Google TTS failed: {e}")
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

    Google TTS (hi-IN-Neural2-B) handles Devanagari natively and is
    PRIMARY whenever GOOGLE_TTS_API_KEY is set. Otherwise Kokoro
    (romanized Hindi — never Devanagari-direct, see _tts_kokoro), then
    edge-tts (Devanagari) as the last resort."""
    spoken = convert_for_tts(text)
    chain = []
    if os.environ.get("GOOGLE_TTS_API_KEY"):
        chain.append(("Google", _tts_google))
    chain += [("Kokoro", _tts_kokoro), ("edge-tts", _tts_edge)]
    for name, fn in chain:
        if fn(spoken, out_path):
            print(f"[tts] {name} OK for: {text[:40]}…")
            return True
    return False


def build_narration(script, workdir):
    """Sentence-by-sentence TTS. Returns (audio_path or '', durations)."""
    os.makedirs(workdir, exist_ok=True)
    parts, durations = [], []
    for i, sent in enumerate(sentences(script)):
        p = os.path.join(workdir, f"tts_{i:02d}.mp3")
        if tts_sentence(sent, p):
            parts.append(p)
            durations.append(_audio_duration(p))
        else:
            durations.append(0.0)
    if not parts:
        return "", durations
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
                    "format=yuv420p" % max(1, int(duration * FPS))),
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


def music_track(slot, assets_dir="assets"):
    """Pick a track from assets/music.json for the slot; download if needed."""
    path = os.path.join(assets_dir, "music.json")
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    tracks = data.get("slots", {}).get(slot) or data.get("tracks", [])
    if not tracks:
        return ""
    track = tracks[0]
    local = os.path.join(assets_dir, "music", os.path.basename(track.get("file", "track.mp3")))
    if os.path.exists(local):
        return local
    url = track.get("url", "")
    if not url:
        return ""
    # Try every track in the slot in order; Wikimedia Commons returns
    # HTTP 403 to urllib's default "Python-urllib/..." User-Agent, so
    # download with a browser-style UA. A failed track is skipped
    # quietly — music must never spam the log or block the build.
    for t in tracks:
        u = t.get("url", "")
        if not u:
            continue
        dest = os.path.join(assets_dir, "music",
                            os.path.basename(t.get("file", "track.mp3")))
        if os.path.exists(dest):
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


def make_video(script, hook, topic, slot, out_path, workdir="output/work"):
    os.makedirs(workdir, exist_ok=True)
    sents = sentences(script)
    narration, durations = build_narration(script, os.path.join(workdir, "tts"))
    total = sum(d for d in durations if d > 0)
    if total < TARGET_MIN:
        # Estimate from words when TTS is unavailable (~0.45s/word).
        total = max(total, len(script.split()) * 0.45)
    if total > TARGET_MAX:
        print(f"[video] narration {total:.0f}s exceeds {TARGET_MAX}s — trimming visuals to fit")
        total = TARGET_MAX
    print(f"[video] target duration {total:.1f}s, {len(sents)} sentences")

    # Visuals (Wikimedia -> Agnes -> Pollinations -> Pixabay/Pexels).
    topic_dict = {"title": hook or topic, "image_query": topic,
                  "stock_query": topic}
    photos, clips = fetch_visuals(topic_dict, os.path.join(workdir, "media"))
    print(f"[video] visuals: {len(photos)} photos, {len(clips)} clips")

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
    for i, (sent, dur) in enumerate(zip(sents, seg_durs)):
        dur = max(2.0, dur)
        seg = os.path.join(workdir, f"seg_{i:02d}.mp4")
        img_path = os.path.join(workdir, f"frame_{i:02d}.png")
        if photos:
            photo = photos[i % len(photos)]
            if i == 0:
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

    # Captions (word-timed; never block the build).
    timings = word_timings(script, narration or None, total, durations or None)
    srt_path = os.path.join(workdir, "captions.srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(to_srt(timings))
    with open(os.path.join(workdir, "captions.json"), "w", encoding="utf-8") as f:
        json.dump(timings, f, ensure_ascii=False, indent=2)

    # Final mux: video + narration + music (0.25, fade-in 2s) + captions.
    cmd = ["ffmpeg", "-y", "-i", silent]
    filters, maps = [], ["-map", "0:v"]
    if narration:
        cmd += ["-i", narration]
        maps += ["-map", "1:a"]
    music = music_track(slot)
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
        idx = 2 if narration else 1
        filters.append(f"[{idx}:a]volume={MUSIC_VOLUME},afade=t=in:st=0:d=2[a_music]")
        if narration:
            filters.append("[1:a][a_music]amix=inputs=2:duration=first:dropout_transition=0[aout]")
            maps += ["-map", "[aout]"]
        else:
            maps += ["-map", "[a_music]"]
    elif not narration:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        maps += ["-map", "1:a"]
    if filters:
        cmd += ["-filter_complex", ";".join(filters)]
    cmd += maps + ["-t", str(total), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                   "-r", "30", "-c:a", "aac", "-shortest", out_path]
    # Try with captions; if the subtitles filter fails, rebuild without it.
    captioned = out_path.replace(".mp4", "_cap.mp4")
    cap_cmd = ["ffmpeg", "-y", "-i", out_path, "-vf",
               f"subtitles={srt_path}:force_style='FontName=Noto Sans Devanagari,FontSize=28,PrimaryColour=&HFFFFFF&,OutlineColour=&H000000&,BorderStyle=1,Outline=2'",
               "-c:a", "copy", captioned]
    subprocess.run(cmd, check=True, capture_output=True)
    try:
        subprocess.run(cap_cmd, check=True, capture_output=True)
        os.replace(captioned, out_path)
        print("[video] captions burnt in")
    except subprocess.CalledProcessError:
        print("[video] captions filter failed — keeping video without burnt captions")
    print(f"Wrote {out_path} ({total:.0f}s, 1080x1920, 30fps)")
    return out_path


def main():
    ap = argparse.ArgumentParser(description="Build 1080x1920 Hindi news video.")
    ap.add_argument("--news", default="")
    ap.add_argument("--drafts", default="")
    ap.add_argument("--script", default="")
    ap.add_argument("--topic", default="")
    ap.add_argument("--slot", default="06:00")
    ap.add_argument("--out", default="output/video.mp4")
    ap.add_argument("--workdir", default="output/work")
    args = ap.parse_args()
    script, hook, topic = load_script(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    make_video(script, hook, topic, args.slot, args.out, args.workdir)


if __name__ == "__main__":
    main()
