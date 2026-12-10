"""New-style sample builder (Anil, 2026-12-10) — ONE photo, headline on top,
detail below in pages (headline + max 8 lines per page), dark gradient so
text is always readable, no credit/source on screen, music 0.25.

Local-only sample builder. Does NOT push, does NOT post.
Usage: .venv/bin/python scripts/newstyle_sample.py [--photo PATH]
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from make_video import (  # noqa: E402
    DEV_BOLD,
    _audio_duration,
    compute_video_duration,
    draw_mixed,
    font_for,
    text_width,
    tts_sentence,
    wrap,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "output", "newstyle_work")
os.makedirs(WORK, exist_ok=True)

W, H = 1080, 1920
GOLD = (238, 196, 94)
WHITE = (255, 255, 255)

HEADLINE = "900 — क्रिस्टियानो रोनाल्डो ने ये कैसे कर दिखाया?"

# Each fact exactly once, no repeats, no source named, no filler.
SENTENCES = [
    "5 सितंबर 2024 की रात लिस्बन में क्रिस्टियानो रोनाल्डो ने इतिहास रच दिया।",
    "पुर्तगाल ने नेशंस लीग में क्रोएशिया को 2-1 से हराया, और रोनाल्डो ने 34वें मिनट में नूनो मेंडिस के क्रॉस पर अपना 900वां करियर गोल दागा।",
    "इसके साथ ही वे आधिकारिक मैचों में 900 गोल करने वाले दुनिया के पहले खिलाड़ी बन गए।",
    "यह उनका पुर्तगाल के लिए 131वां गोल था, और 39 साल की उम्र में उन्होंने घुटनों के बल बैठकर जश्न मनाया।",
    "900 गोलों में क्लब फुटबॉल के 769 गोल और देश के लिए 131 गोल शामिल हैं।",
    "रोनाल्डो बोले, 900 गोल किसी और मील के पत्थर जैसे लगते हैं, लेकिन सिर्फ मैं जानता हूं कि हर दिन मेहनत करके 900वें गोल तक पहुंचना कितना मुश्किल है।",
    "ऐसी ही बड़ी खबरों के लिए फॉलो करें Celebrity_newx।",
]

MAX_LINES_PER_PAGE = 8
DETAIL_SIZE = 54
DETAIL_MAX_W = 960
HEADLINE_SIZE = 76
HEADLINE_MAX_W = 960


def build_pages():
    """Group sentences into pages of <= MAX_LINES_PER_PAGE detail lines.
    Returns list of (sentences, detail_lines). Headline repeats on every
    page (same format: headline on top, 6-8 lines below)."""
    dummy = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(dummy)
    pages, cur_sents, cur_lines = [], [], []
    for s in SENTENCES:
        lines = wrap(draw, s, DETAIL_SIZE, DETAIL_MAX_W, bold=True)
        if cur_lines and len(cur_lines) + len(lines) > MAX_LINES_PER_PAGE:
            pages.append((cur_sents, cur_lines))
            cur_sents, cur_lines = [], []
        cur_sents.append(s)
        cur_lines.extend(lines)
    if cur_sents:
        pages.append((cur_sents, cur_lines))
    return pages


def render_page(detail_lines):
    """1080x1920 transparent PNG: gold headline in a dark pill on top,
    white detail lines bottom-anchored in the dark lower zone."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # --- headline (top, centred, dark pill behind) ---
    hl_lines = wrap(draw, HEADLINE, HEADLINE_SIZE, HEADLINE_MAX_W, bold=True)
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
    # --- detail (bottom-anchored, centred) ---
    line_h = 80
    y = H - 150 - len(detail_lines) * line_h
    for line in detail_lines:
        lw = text_width(draw, line, DETAIL_SIZE, bold=True)
        draw_mixed(draw, ((W - lw) // 2, y), line, DETAIL_SIZE, WHITE,
                   bold=True, stroke=2, stroke_fill=(0, 0, 0))
        y += line_h
    return img


def render_gradient():
    """Full-frame dark gradient: dark top (headline zone) and dark bottom
    (detail zone), clear middle so the photo still shows."""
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


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("FAILED:", " ".join(cmd))
        print(r.stderr[-2000:])
        raise SystemExit(1)
    return r


def main():
    photo = sys.argv[sys.argv.index("--photo") + 1] if "--photo" in sys.argv \
        else os.path.join("/tmp/cricket_check", "ronaldo1.jpg")
    assert os.path.exists(photo), f"photo missing: {photo}"

    pages = build_pages()
    print(f"[pages] {len(pages)} page(s):",
          [len(ln) for _, ln in pages], "detail lines each")
    for i, (_, ln) in enumerate(pages):
        assert len(ln) <= MAX_LINES_PER_PAGE, "page too long!"
    page_imgs = []
    for i, (_, lines) in enumerate(pages):
        p = os.path.join(WORK, f"page{i}.png")
        render_page(lines).save(p)
        page_imgs.append(p)
    render_gradient().save(os.path.join(WORK, "gradient.png"))

    # --- TTS, one file per sentence (Kokoro hm_omega, lang="hi") ---
    sent_files, sent_durs = [], []
    for i, s in enumerate(SENTENCES):
        out = os.path.join(WORK, f"sent{i}.mp3")
        if not tts_sentence(s, out):
            raise SystemExit(f"TTS failed for sentence {i}: {s[:40]}")
        sent_files.append(out)
        sent_durs.append(_audio_duration(out))
        print(f"[tts] sent{i}: {sent_durs[-1]:.2f}s")

    # --- narration: sentences + 0.30s gaps, real duration decides video ---
    GAP = 0.30
    silence = os.path.join(WORK, "gap.mp3")
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         "anullsrc=r=44100:cl=mono", "-t", f"{GAP:.2f}",
         "-c:a", "libmp3lame", "-q:a", "4", silence])
    concat = os.path.join(WORK, "concat.txt")
    with open(concat, "w") as f:
        for i, sf in enumerate(sent_files):
            f.write(f"file '{sf}'\n")
            if i < len(sent_files) - 1:
                f.write(f"file '{silence}'\n")
    narration = os.path.join(WORK, "narration.mp3")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", concat, "-c", "copy", narration])
    narr_dur = _audio_duration(narration)
    video_dur = compute_video_duration(narr_dur)  # narration + 1.5s tail
    print(f"[audio] narration {narr_dur:.2f}s -> video {video_dur:.2f}s")

    # --- page time ranges from sentence timings ---
    ranges, t = [], 0.0
    idx = 0
    for sents, _ in pages:
        start = t
        for _ in sents:
            t += sent_durs[idx] + GAP
            idx += 1
        ranges.append((start, t - GAP))  # end = last sentence end (no gap)
    ranges[-1] = (ranges[-1][0], video_dur)  # last page stays to the end
    print("[pages] time ranges:", [(round(a, 1), round(b, 1))
                                   for a, b in ranges])

    # --- video: one photo, slow Ken Burns zoom, gradient, page overlays ---
    nframes = int(video_dur * 30)
    music = os.path.join(ROOT, "assets", "music", "Limit_70.oga")
    out_mp4 = os.path.join(ROOT, "output", "newstyle_sample.mp4")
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
    # Final video step: force limited (TV) range yuv420p. The JPEG photo
    # is full-range (yuvj420p); without this the range flag survives
    # -pix_fmt and Meta rejects the file with a bare 400 on both the
    # Facebook /videos and Instagram /media endpoints (run #11, Dec 10).
    # The old make_video.py pipeline already outputs yuv420p + stereo —
    # match it exactly here.
    filt += (
        f";[{last}]scale=in_range=pc:out_range=tv,format=yuv420p[vout];"
        f"[{n_audio}:a]aresample=44100,volume=1.0[voice];"
        f"[{m_audio}:a]aloop=loop=-1:size=2e+09,aresample=44100,volume=0.25,"
        f"afade=t=in:st=0:d=2,afade=t=out:st={video_dur - 2:.2f}:d=2[music];"
        f"[voice][music]amix=inputs=2:duration=first:dropout_transition=0[aout]"
    )
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", photo,
           "-loop", "1", "-i", os.path.join(WORK, "gradient.png")]
    for p in page_imgs:
        cmd += ["-loop", "1", "-i", p]
    cmd += ["-i", narration, "-i", music,
            "-filter_complex", filt,
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{video_dur:.2f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart",
            out_mp4]
    run(cmd)
    print("[done]", out_mp4)
    # verify: video >= audio + 1.0s, AND Meta-compatible encoding —
    # yuv420p (TV range) + stereo. A yuvj420p/mono file fails Facebook
    # and Instagram with a bare 400 (run #11) — never ship one again.
    probe2 = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,pix_fmt,channels",
         "-of", "csv=p=0", out_mp4], capture_output=True, text=True)
    pix = [l for l in probe2.stdout.splitlines() if "yuv" in l]
    ch = [l for l in probe2.stdout.splitlines()
          if l.startswith("audio,")]
    if not pix or "yuv420p" not in pix[0] or "yuvj" in pix[0]:
        raise SystemExit(f"[verify] FAIL: video pix_fmt is not yuv420p: "
                         f"{pix}")
    if not ch or ",2" not in ch[0]:
        raise SystemExit(f"[verify] FAIL: audio is not stereo: {ch}")
    print(f"[verify] encoding OK: {pix[0].strip()} + stereo")
    # verify: video >= audio + 1.0s
    vd = _audio_duration(out_mp4)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", out_mp4], capture_output=True, text=True)
    vdur = float(probe.stdout.strip())
    print(f"[verify] video {vdur:.2f}s vs narration {narr_dur:.2f}s "
          f"(need >= {narr_dur + 1.0:.2f}s): "
          f"{'PASS' if vdur >= narr_dur + 1.0 else 'FAIL'}")


if __name__ == "__main__":
    main()
