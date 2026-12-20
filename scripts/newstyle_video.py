#!/usr/bin/env python3
"""New-style daily video builder (Anil, 2026-12-10/11) — the approved
one-photo style, generalised from scripts/newstyle_sample.py into the
builder run.py uses for every slot.

Style (replaces the old multi-photo rotation in make_video.py):
  ONE photo only, full-bleed, slow Ken Burns zoom/pan; dark gradient
  so text is always readable; big bold gold Devanagari headline on
  top, 6-8 detail lines per page below it, page fades; Kokoro hm_omega
  narration (lang="hi"); bundled music low; full narration + tail,
  never cut at the end; no source/credit on screen.

Photo rule (Dec 10 box-office lesson): search ONLY by person/film/
entity name — never a generic word ("box office", "cricket",
"bollywood"...). Exactly one photo is used; when no RELEVANT photo
is found, an AI cartoon character image from assets/characters/ is
used instead (Dec 11: a character every time beats a blank dark
background — the dark background is only the last resort when no
character image exists). A wrong photo is worse than no photo.

Encoding (Dec 10 run #11 lesson): the output MUST be yuv420p
TV-range + stereo — a yuvj420p/mono file is rejected by Facebook and
Instagram with a bare 400. The build FAILS loudly unless ffprobe
confirms yuv420p (not yuvj420p) + 2 audio channels + duration >=
narration + 1.0s.

CLI is compatible with make_video.py's flags (--news/--drafts/
--script/--topic/--image-query/--related-query/--slot/--out/
--workdir) so run.py switches builders by changing the script name
only. Does NOT push, does NOT post.
Usage: .venv/bin/python scripts/newstyle_video.py --drafts
       output/drafts.json --slot 06:00 --out output/video_0600.mp4
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image, ImageDraw  # noqa: E402

from fetch_photos import get_photos  # noqa: E402
from make_video import (  # noqa: E402
    DEV_BOLD,
    _audio_duration,
    compute_video_duration,
    draw_mixed,
    load_script,
    resolve_image_query,
    sentences as split_script_sentences,
    text_width,
    tts_sentence,
    wrap,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

W, H = 1080, 1920
GOLD = (238, 196, 94)
WHITE = (255, 255, 255)

MAX_LINES_PER_PAGE = 8
DETAIL_SIZE = 54
DETAIL_MAX_W = 960
HEADLINE_SIZE = 76
HEADLINE_MAX_W = 960
GAP = 0.30  # silence between narrated sentences

# Bottom safe zone (Dec 11, run #16): the bottom ~25% of the frame
# (y > 1440 of 1920) is platform UI territory — channel handle,
# caption bar, like/comment buttons cover anything there. ALL text
# must sit above it: headline at the top, detail immediately below
# it. A short story leaves the bottom empty (photo showing) rather
# than centring text into the covered zone.
SAFE_BOTTOM = 1440

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# Generic words that must NEVER be photo-searched (Dec 10: searching
# "box office" on Commons returned a literal post-office box). Only a
# person/film/entity name may be searched; anything in this set (or a
# bare bucket/category name) means "no photo", not a generic search.
GENERIC_QUERIES = {
    "box office", "box", "office", "bollywood", "tollywood", "hollywood",
    "cricket", "news", "match", "film", "movie", "sports", "celebrity",
    "wwe", "test", "odi", "t20", "india", "indian", "hindi news",
    "sports news", "cricket news", "bollywood news", "breaking news",
    "records", "record", "viral", "trending",
}


def is_generic_query(query):
    """True when the query is a generic word/phrase, not a person/
    film/entity name — such a query must never be photo-searched."""
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q or len(q) <= 2:
        return True
    return q in GENERIC_QUERIES


def photo_is_relevant(photo, query):
    """True when a Commons result plausibly depicts the queried entity:
    at least one NON-GENERIC query token (3+ chars) appears in the
    photo title. Generic words ("box", "office", "cricket") must
    never count as a match — a literal post-office box matched
    "box office" that way (Dec 10). A query with no non-generic
    token cannot be verified relevant, so it is rejected; a miss
    falls back to the dark background, never a wrong photo.
    """
    title = (photo.get("title") or "").lower()
    tokens = [t for t in re.findall(r"[\w\u0900-\u097f]+",
                                     (query or "").lower())
              if len(t) >= 3 and t not in GENERIC_QUERIES]
    if not tokens:
        return False
    return any(t in title for t in tokens)
    if not tokens:
        return False
    return any(t in title for t in tokens)


def _download_photo(url, dest, timeout=60):
    """Download one photo. True on success (a real image file)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp, \
                open(dest, "wb") as f:
            f.write(resp.read())
        with Image.open(dest) as im:
            im.verify()
            if min(im.size) < 240:
                raise ValueError(f"photo too small: {im.size}")
        return True
    except Exception as e:  # noqa: BLE001 - no photo is a fallback, not a failure
        print(f"[newstyle] photo download failed for {url}: {e}")
        if os.path.exists(dest):
            os.remove(dest)
        return False


def resolve_photo(query, workdir):
    """Exactly ONE relevant photo for the query, downloaded locally.

    Returns (photo_path, credit_line) — or (None, "") when the query
    is generic/empty or no relevant photo is found. Never raises.
    Credit goes in the description only (photo_credits.txt sidecar),
    never on screen.
    """
    os.makedirs(workdir, exist_ok=True)
    if is_generic_query(query):
        print(f"[newstyle] generic/empty photo query {query!r} — "
              "no photo, dark background")
        return None, ""
    try:
        candidates = get_photos(query, n=4)
    except Exception as e:  # noqa: BLE001 - photos must never block a build
        print(f"[newstyle] photo search failed for {query!r}: {e}")
        return None, ""
    for cand in candidates or []:
        if not photo_is_relevant(cand, query):
            print(f"[newstyle] skipping irrelevant photo: "
                  f"{cand.get('title', '')[:80]!r}")
            continue
        dest = os.path.join(workdir, "photo.jpg")
        if _download_photo(cand.get("url", ""), dest):
            credit = (f"Photos: {cand.get('author') or 'Wikimedia Commons'} "
                      f"({cand.get('license') or 'free license'}, "
                      "Wikimedia Commons)")
            print(f"[newstyle] photo: {cand.get('title', '')[:80]!r}")
            return dest, credit
    print(f"[newstyle] no relevant photo for {query!r} — dark background")
    return None, ""


# AI character images for the no-photo fallback (Dec 11: Anil prefers
# an AI character image every time over a blank dark background —
# celebrity photo first, else a cartoon boy/girl or any character,
# never the celebrity's likeness). Cartoon illustrations in
# assets/characters/, 1080x1920-ish, no real person.
CHARACTER_DIR = os.path.join(ROOT, "assets", "characters")


# Character assets are classified by filename tag: "cricket" = cricket
# boy in a stadium, "lehenga"/"film" = film/festive character,
# "anchor" = neutral news-anchor character. Dec 14: a Bollywood
# evergreen story got the cricket boy because rotation ignored the
# story category. A wrong-sport image is worse than a neutral one —
# the pool is category-matched, and when no matched/neutral character
# exists the dark background wins over a wrong image.
_FILM_CATEGORIES = {"bollywood", "tollywood", "hollywood", "film",
                    "movie", "celebrity", "box_office",
                    "bollywood_release", "bollywood_records"}
_CRICKET_CATEGORIES = {"cricket", "cricket_match", "cricket_records"}
_SPORT_CATEGORIES = {"football", "hockey", "olympic", "olympics",
                     "wwe", "wwe_return", "wwe_records", "asian",
                     "world", "indian", "sports", "sport"}
_CRICKET_WORDS = ("क्रिकेट", "विकेट", "शतक", "बल्लेबाज", "गेंदबाज",
                  "cricket", "wicket")
_FILM_WORDS = ("फिल्म", "बॉलीवुड", "सिनेमा", "एक्टर", "अभिनेता",
               "अभिनेत्री", "bollywood", "film", "movie", "cinema")


def character_category(topic="", script=""):
    """Story category for the character fallback: the topic/category
    string when known, else inferred from the script's own words,
    else "neutral". Never guesses cricket/film without evidence."""
    t = re.sub(r"[^a-z_]", "", (topic or "").strip().lower()
               .replace(" ", "_").replace("-", "_"))
    if t in _CRICKET_CATEGORIES:
        return "cricket"
    if t in _FILM_CATEGORIES:
        return "film"
    if t in _SPORT_CATEGORIES:
        return "sport"
    text = (script or "").lower()
    if any(w in text for w in _CRICKET_WORDS):
        return "cricket"
    if any(w in text for w in _FILM_WORDS):
        return "film"
    return "neutral"


def _character_files():
    return sorted(
        glob.glob(os.path.join(CHARACTER_DIR, "*.webp"))
        + glob.glob(os.path.join(CHARACTER_DIR, "*.jpg"))
        + glob.glob(os.path.join(CHARACTER_DIR, "*.png")))


def _character_pool(category):
    """Files allowed for a category, best match first. Cricket files
    are ONLY for cricket; film files never for sport; the neutral
    anchor fits everything."""
    files = _character_files()
    def tagged(*tags):
        return [f for f in files
                if any(tag in os.path.basename(f).lower()
                       for tag in tags)]
    cricket = tagged("cricket")
    film = tagged("lehenga", "film", "bollywood", "cinema")
    anchor = tagged("anchor", "neutral")
    if category == "cricket":
        return cricket or anchor
    if category == "film":
        return film + anchor
    if category == "sport":
        return anchor
    return anchor or film  # neutral/unknown: never a wrong-sport image


def fallback_character(slot="06:00", category=None, script=""):
    """One AI cartoon character image MATCHING the story category,
    rotating by day+slot so consecutive videos differ. Returns the
    path, or None when no matched/neutral character exists (the dark
    background is the last resort — never a wrong-category image)."""
    cat = category if category in ("cricket", "film", "sport",
                                   "neutral") else \
        character_category(category or "", script)
    pool = _character_pool(cat)
    if not pool:
        return None
    day = datetime.date.today().isoformat()
    h = int(hashlib.md5(f"{day}-{slot}-{cat}".encode()).hexdigest(), 16)
    return pool[h % len(pool)]


def resolve_background(query, workdir, slot="06:00", category=None,
                       script=""):
    """Background for the video: the one relevant photo, else a
    category-matched AI character image, else the plain dark
    background. Returns (path, credit, source) with source in
    ("photo", "character", "dark"). The dark gradient + gold headline
    + white detail go on top of whichever background is used."""
    photo_path, credit = resolve_photo(query, workdir)
    if photo_path:
        return photo_path, credit, "photo"
    char = fallback_character(slot, category=category, script=script)
    if char:
        print(f"[newstyle] no photo — AI character fallback "
              f"({character_category(category or '', script)}): "
              f"{os.path.basename(char)}")
        return char, "", "character"
    print("[newstyle] no photo and no category-matched character "
          "image — dark background")
    return render_dark_background(
        os.path.join(workdir, "dark_bg.png")), "", "dark"


def render_dark_background(path):
    """Plain dark background for the no-photo fallback: vertical
    charcoal gradient with a soft centre glow. No face, no photo,
    nothing that could be wrong — just a clean dark slide."""
    img = Image.new("RGB", (W, H), (0, 0, 0))
    px = img.load()
    for y in range(H):
        # Darker at the top and bottom (text zones), lighter middle.
        if y < 700:
            v = int(26 + 10 * (y / 700))
        elif y < 1150:
            v = 36
        else:
            v = int(36 - 14 * ((y - 1150) / (H - 1150)))
        for x in range(W):
            glow = int(8 * max(0, 1 - abs(x - W // 2) / (W // 2)))
            px[x, y] = (v + glow, v + glow, v + glow + 2)
    img.save(path)
    return path


def build_pages(detail_sentences, headline):
    """Group detail sentences into pages of <= MAX_LINES_PER_PAGE
    lines. Returns list of (sentences, detail_lines). The headline
    repeats on every page (same format: headline on top, 6-8 lines
    below)."""
    dummy = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(dummy)
    pages, cur_sents, cur_lines = [], [], []
    for s in detail_sentences:
        lines = wrap(draw, s, DETAIL_SIZE, DETAIL_MAX_W, bold=True)
        if cur_lines and len(cur_lines) + len(lines) > MAX_LINES_PER_PAGE:
            pages.append((cur_sents, cur_lines))
            cur_sents, cur_lines = [], []
        cur_sents.append(s)
        cur_lines.extend(lines)
    if cur_sents:
        pages.append((cur_sents, cur_lines))
    return pages


def render_page(detail_lines, headline):
    """1080x1920 transparent PNG: gold headline in a dark pill on top,
    white detail lines TOP-ALIGNED immediately below the pill (Dec 11:
    the old bottom-anchored detail left a big empty gap in the middle
    and ran under the platform UI at the bottom). No text may extend
    below SAFE_BOTTOM (y=1440) — a short story leaves the bottom
    empty (photo showing) instead."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    hl_lines = wrap(draw, headline, HEADLINE_SIZE, HEADLINE_MAX_W, bold=True)
    lh = 96
    block_h = len(hl_lines) * lh
    pill_x0, pill_y0 = 40, 90
    pill_x1, pill_y1 = W - 40, 90 + block_h + 36
    draw.rounded_rectangle([pill_x0, pill_y0, pill_x1, pill_y1],
                           radius=28, fill=(0, 0, 0, 165))
    y = pill_y0 + 18
    for line in hl_lines:
        lw = text_width(draw, line, HEADLINE_SIZE, bold=True)
        draw_mixed(draw, ((W - lw) // 2, y), line, HEADLINE_SIZE, GOLD,
                   bold=True, stroke=2, stroke_fill=(0, 0, 0))
        y += lh
    line_h = 80
    # Top-aligned: detail starts right below the headline pill and
    # runs down — never bottom-anchored into the covered zone.
    y = pill_y1 + 48
    for line in detail_lines:
        lw = text_width(draw, line, DETAIL_SIZE, bold=True)
        draw_mixed(draw, ((W - lw) // 2, y), line, DETAIL_SIZE, WHITE,
                   bold=True, stroke=2, stroke_fill=(0, 0, 0))
        y += line_h
    return img


def text_bounds(img):
    """Bounding box (x0, y0, x1, y1) of the non-transparent pixels in
    a rendered page — the text extent. None when the page is empty."""
    return img.getbbox()


def render_gradient():
    """Full-frame dark gradient: dark top (headline zone) and dark
    bottom (detail zone), clear middle so the photo still shows."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px = img.load()
    for y in range(H):
        if y < 620:  # top: 175 -> 0
            a = int(175 * (1 - y / 620))
        elif y < 1020:  # middle: clear
            a = 0
        else:  # bottom: 0 -> 205
            a = int(205 * (y - 1020) / (H - 1020))
        for x in range(W):
            px[x, y] = (0, 0, 0, a)
    return img


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("FAILED:", " ".join(cmd))
        print(r.stderr[-2000:])
        raise SystemExit(1)
    return r


def _verify_encoding(out_mp4, narr_dur):
    """Fail loudly unless the output is Meta-compatible: yuv420p
    TV-range + stereo, duration >= narration + 1.0s (never cut)."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,pix_fmt,channels",
         "-of", "csv=p=0", out_mp4], capture_output=True, text=True)
    pix = [l for l in probe.stdout.splitlines() if "yuv" in l]
    ch = [l for l in probe.stdout.splitlines() if l.startswith("audio,")]
    if not pix or "yuv420p" not in pix[0] or "yuvj" in pix[0]:
        raise SystemExit(f"[verify] FAIL: video pix_fmt is not yuv420p: {pix}")
    if not ch or ",2" not in ch[0]:
        raise SystemExit(f"[verify] FAIL: audio is not stereo: {ch}")
    print(f"[verify] encoding OK: {pix[0].strip()} + stereo")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", out_mp4], capture_output=True, text=True)
    vdur = float(probe.stdout.strip())
    ok = vdur >= narr_dur + 1.0
    print(f"[verify] video {vdur:.2f}s vs narration {narr_dur:.2f}s "
          f"(need >= {narr_dur + 1.0:.2f}s): {'PASS' if ok else 'FAIL'}")
    if not ok:
        raise SystemExit("[verify] FAIL: video is cut before the narration ends")


def split_headline_detail(detail_sentences, headline, narrate_headline):
    """Normalise (headline, detail, narrate_headline) for a build.

    The headline is shown on every page and spoken first; it is never
    also a detail line — a duplicated hook was narrated twice in the
    first E2E run. When the headline is empty it IS the first
    sentence. A single-sentence video shows the headline as its only
    page and narrates it once.
    Returns (headline, detail, narrate_headline)."""
    headline = (headline or "").strip()
    detail = [s.strip() for s in detail_sentences if s and s.strip()]
    if not headline and not detail:
        raise SystemExit("no headline and no sentences — nothing to build")
    if not headline:
        headline = detail[0]
    if detail and detail[0] == headline:
        detail = detail[1:]
    if not detail:
        detail = [headline]
        narrate_headline = False
    return headline, detail, narrate_headline


def page_time_ranges(pages, sent_durs, narrate_headline, video_dur, gap=0.30):
    """Display ranges for each page, from sentence durations.

    `pages` is build_pages() output (list of (sentences, lines)).
    narrated[0] is the headline when spoken, so detail sentence k
    sits at narrated index k+1 and the headline's duration shifts
    later pages. Page 1 carries the headline, so when the headline
    is spoken first the page must be visible from t=0 — otherwise
    the video opens with seconds of bare photo and no text. The
    last page stays up to the end of the video."""
    offset = 1 if narrate_headline else 0
    starts, t = [], 0.0
    for d in sent_durs:
        starts.append(t)
        t += d + gap
    ranges, di = [], 0
    for sents, _ in pages:
        a = offset + di
        b = offset + di + len(sents) - 1
        start = 0.0 if (narrate_headline and not ranges) else starts[a]
        ranges.append((start, starts[b] + sent_durs[b]))
        di += len(sents)
    ranges[-1] = (ranges[-1][0], video_dur)  # last page stays to the end
    return ranges


def build_newstyle_video(detail_sentences, headline, photo_path, out_mp4,
                         workdir, narrate_headline=True):
    """Build one new-style video. `detail_sentences` are the spoken
    detail lines (headline is shown on every page; it is also spoken
    first when `narrate_headline` is True — the sample builder keeps
    it unspoken to preserve the approved sample exactly). Returns
    the output path. Raises SystemExit on TTS/ffmpeg/verify failure.
    """
    os.makedirs(workdir, exist_ok=True)
    headline, detail, narrate_headline = split_headline_detail(
        detail_sentences, headline, narrate_headline)

    pages = build_pages(detail, headline)
    print(f"[pages] {len(pages)} page(s):",
          [len(ln) for _, ln in pages], "detail lines each")
    for i, (_, ln) in enumerate(pages):
        assert len(ln) <= MAX_LINES_PER_PAGE, "page too long!"
    page_imgs = []
    for i, (_, lines) in enumerate(pages):
        p = os.path.join(workdir, f"page{i}.png")
        rendered = render_page(lines, headline)
        bounds = text_bounds(rendered)
        if bounds and bounds[3] > SAFE_BOTTOM:
            raise SystemExit(
                f"[layout] FAIL: page {i} text extends to y={bounds[3]} "
                f"> SAFE_BOTTOM {SAFE_BOTTOM} — text would run under "
                "the platform UI")
        rendered.save(p)
        page_imgs.append(p)
    render_gradient().save(os.path.join(workdir, "gradient.png"))

    bg = photo_path if photo_path and os.path.exists(photo_path) else None
    if bg is None:
        bg = render_dark_background(os.path.join(workdir, "dark_bg.png"))

    # --- TTS: headline (optional) + detail sentences, Kokoro hm_omega
    narrated = ([headline] if narrate_headline else []) + detail
    sent_files, sent_durs = [], []
    for i, s in enumerate(narrated):
        out = os.path.join(workdir, f"sent{i}.mp3")
        if not tts_sentence(s, out):
            raise SystemExit(f"TTS failed for sentence {i}: {s[:40]}")
        sent_files.append(out)
        sent_durs.append(_audio_duration(out))
        print(f"[tts] sent{i}: {sent_durs[-1]:.2f}s")

    silence = os.path.join(workdir, "gap.mp3")
    _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
          "anullsrc=r=44100:cl=mono", "-t", f"{GAP:.2f}",
          "-c:a", "libmp3lame", "-q:a", "4", silence])
    concat = os.path.join(workdir, "concat.txt")
    with open(concat, "w") as f:
        # Absolute paths: the concat demuxer resolves relative paths
        # against the concat file's own directory, which would double
        # a workdir-relative path.
        for i, sf in enumerate(sent_files):
            f.write(f"file '{os.path.abspath(sf)}'\n")
            if i < len(sent_files) - 1:
                f.write(f"file '{os.path.abspath(silence)}'\n")
    narration = os.path.join(workdir, "narration.mp3")
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
          "-i", concat, "-c", "copy", narration])
    narr_dur = _audio_duration(narration)
    video_dur = compute_video_duration(narr_dur)  # narration + 1.5s tail
    print(f"[audio] narration {narr_dur:.2f}s -> video {video_dur:.2f}s")

    # --- page time ranges from sentence timings.
    ranges = page_time_ranges(pages, sent_durs, narrate_headline,
                              video_dur, GAP)
    print("[pages] time ranges:", [(round(a, 1), round(b, 1))
                                   for a, b in ranges])

    # --- video: one photo (or dark bg), slow Ken Burns zoom, gradient,
    # page overlays, music. Final step forces TV-range yuv420p (the
    # JPEG photo is full-range yuvj420p; -pix_fmt alone does NOT fix
    # the range flag — run #11, Dec 10).
    nframes = int(video_dur * 30)
    music = os.path.join(ROOT, "assets", "music", "Limit_70.oga")
    filt = (
        f"[0:v]scale=2160:3840:force_original_aspect_ratio=increase,"
        f"crop=2160:3840,zoompan=z='min(zoom+0.0006,1.12)':d={nframes}:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps=30[bg];"
        f"[bg][1:v]overlay=0:0[bg2]"
    )
    last = "bg2"
    for i, (pimg, (s, e)) in enumerate(zip(page_imgs, ranges)):
        inp = 2 + i
        filt += (f";[{inp}:v]format=rgba,"
                 f"fade=t=in:st={s:.2f}:d=0.4:alpha=1,"
                 f"fade=t=out:st={max(s, e - 0.4):.2f}:d=0.4:alpha=1[pg{i}];"
                 f"[{last}][pg{i}]overlay=0:0:enable='between(t,{s:.2f},{e:.2f})'[v{i}]")
        last = f"v{i}"
    n_audio = 2 + len(page_imgs)  # narration input index
    m_audio = 3 + len(page_imgs)  # music input index
    filt += (
        f";[{last}]scale=in_range=pc:out_range=tv,format=yuv420p[vout];"
        f"[{n_audio}:a]aresample=44100,volume=1.0[voice];"
    )
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", bg,
           "-loop", "1", "-i", os.path.join(workdir, "gradient.png")]
    for p in page_imgs:
        cmd += ["-loop", "1", "-i", p]
    cmd += ["-i", narration]
    if os.path.exists(music):
        cmd += ["-i", music]
        filt += (
            f"[{m_audio}:a]aloop=loop=-1:size=2e+09,aresample=44100,"
            f"volume=0.25,afade=t=in:st=0:d=2,"
            f"afade=t=out:st={video_dur - 2:.2f}:d=2[music];"
            f"[voice][music]amix=inputs=2:duration=first:"
            f"dropout_transition=0[aout]"
        )
    else:
        print("[newstyle] WARNING: bundled music missing — voice only")
        filt += "[voice]anull[aout]"
    cmd += ["-filter_complex", filt,
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{video_dur:.2f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart",
            out_mp4]
    _run(cmd)
    print("[done]", out_mp4)
    _verify_encoding(out_mp4, narr_dur)
    # Thumbnail for EVERY video: first page as the cover.
    thumb = out_mp4.replace(".mp4", "_thumbnail.jpg")
    _run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", out_mp4,
          "-frames:v", "1", thumb])
    print("[thumbnail]", thumb)
    return out_mp4


def select_draft(drafts_path, expect_topic_id=None):
    """The draft to build from a drafts file. Without an expected id
    it is drafts[0]; with one, the draft whose bank_topic_id or
    topic_id matches it — anything else is a story mismatch (run #16:
    a Rohit title on a Shikhar video) and fails the build, never
    ships."""
    with open(drafts_path, encoding="utf-8") as f:
        drafts = json.load(f).get("drafts", [])
    if not drafts:
        raise SystemExit("No drafts in drafts file")
    if expect_topic_id:
        for d in drafts:
            if d.get("bank_topic_id") == expect_topic_id or \
                    d.get("topic_id") == expect_topic_id:
                return d
        raise SystemExit(
            f"[newstyle] FAIL: no draft for topic {expect_topic_id} — "
            "refusing to build a mismatched video")
    return drafts[0]


def main():
    ap = argparse.ArgumentParser(description="Build 1080x1920 Hindi "
                                 "news video (new one-photo style).")
    ap.add_argument("--news", default="")
    ap.add_argument("--drafts", default="")
    ap.add_argument("--script", default="")
    ap.add_argument("--topic", default="")
    ap.add_argument("--expect-topic-id", default="",
                    help="Bank topic id the selected draft must belong "
                         "to — a mismatch fails the build (run #16: "
                         "Rohit title on a Shikhar video)")
    ap.add_argument("--image-query", default="",
                    help="Person/film name to search Commons for "
                         "(default: entity extracted from the script; "
                         "never the bucket/category name)")
    ap.add_argument("--related-query", default=[], action="append",
                    help="Accepted for make_video.py CLI compatibility; "
                         "the new style uses ONE photo only, so related "
                         "queries are ignored")
    ap.add_argument("--slot", default="06:00")
    ap.add_argument("--out", default="output/video.mp4")
    ap.add_argument("--workdir", default="output/work")
    args = ap.parse_args()

    if args.drafts:
        # The draft is selected by identity, never by position:
        # drafts[0] is not necessarily this topic's draft (run #16).
        d = select_draft(args.drafts, args.expect_topic_id or None)
        script, hook, topic = (d["script"], d.get("hook", ""),
                               args.topic or d.get("topic")
                               or "celebrity")
    else:
        script, hook, topic = load_script(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    os.makedirs(args.workdir, exist_ok=True)
    all_sents = split_script_sentences(script)
    headline = (hook or "").strip()
    detail = list(all_sents)
    if headline and detail:
        # The hook is the script's first line: it is the headline,
        # not a detail line — but it IS narrated first.
        first = detail[0].strip(" .।")
        if first == headline.strip(" .।") or \
                headline.startswith(first) or first.startswith(headline):
            detail = detail[1:]
    if not headline and detail:
        # Headline IS the first sentence: narrate it once (as the
        # headline), not twice — drop it from the detail lines.
        headline = detail[0]
        detail = detail[1:]
    query = resolve_image_query(script, hook, topic,
                                args.image_query or None)
    # Photo first; no photo -> AI character image; no character ->
    # dark background (Dec 11: a character image every time the
    # celebrity photo is missing, so the video looks made with
    # effort, never blank when a character exists).
    photo_path, credit, _source = resolve_background(
        query, args.workdir, args.slot, category=topic, script=script)
    if credit:
        # Photo credit goes in the video DESCRIPTION only — never on
        # screen. Persisted as a sidecar so run.py can append it.
        with open(os.path.join(args.workdir, "photo_credits.txt"), "w",
                  encoding="utf-8") as f:
            f.write(credit)
        print(f"[newstyle] photo credits: {credit}")
    build_newstyle_video(detail, headline, photo_path, args.out,
                         args.workdir, narrate_headline=True)


if __name__ == "__main__":
    main()
