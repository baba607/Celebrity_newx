# Celebrity_newx — Daily Hindi News Video Automation

Hindi news, **3 short vertical videos a day** (06:00 / 11:00 / 15:00 IST),
posted to **YouTube Shorts, Facebook Page `Celebrity.newx`, Instagram Reels
`celebrity_newx`** (Threads + Telegram are optional extras). Built on the
proven "Rahasya Bharat" automation setup — same voice, same video style,
same reliability rules — adapted for **news** instead of evergreen topics.

## Two deliberate differences from the Rahasya reference

1. **This repo is currently PUBLIC** (`baba607/Celebrity_newx`). The
   reference system uses a **private** repo. ⚠️ **Recommendation to Anil:
   make this repo private before adding any secrets** (Settings → General →
   Danger Zone → Change visibility → Make private). Secrets are still
   stored only in GitHub Secrets, never in files — but a private repo is
   the reference's design and much safer for an automation that holds
   publishing tokens.
2. **3 news slots/day (06:00, 11:00, 15:00 IST), not 2 evergreen slots.**
   Scripts are built from the **latest fetched news** each slot, not from
   an evergreen topic bank. `topics.json` is a news-topic bank seeded with
   `script: null`; `gen_scripts.py` fills scripts from news.

## What it does

1. **Script drafts** (`.github/workflows/script-drafts.yml`, ~1.5h before
   each video) — fetch latest Hindi news, write scripts via the free AI
   chain (OpenRouter → NVIDIA → Cloudflare → Groq), QC + hook scoring.
2. **Daily video** (`.github/workflows/daily-video.yml`) — preflight +
   offline unit-test gate → vault-first retry → fetch news → script →
   TTS + visuals + music + captions → MP4 → vault → publish → state.
3. **Publish** — YouTube Shorts, Facebook Page video, Instagram Reel
   (via a temporary GitHub Release, deleted immediately after publishing).
   Threads + Telegram are optional; their failure never fails the video.

## Schedule — 3 videos a day (IST)

| Run | IST | UTC (cron) | Script-draft cron (UTC) |
|-----|-----|-----------|-------------------------|
| Morning | 06:00 | 00:30 | 23:00 (prev day) |
| Midday | 11:00 | 05:30 | 04:00 |
| Evening | 15:00 | 09:30 | 08:00 |

Both workflows also run on `workflow_dispatch` (slot + dry_run inputs).

## News mix

- **Celebrity, Cricket, Bollywood, Tollywood, Hollywood** — main topics
- **WWE** — only occasionally (max 1 item, only in the 11:00 run, <24h old)
- **Target mix: 70% Indian news / 30% world news**
- **Always latest only** — items older than the recency window are dropped
- **Language: Hindi (hi)** — Hindi sources, Hindi script, Hindi captions

## Video setup (Rahasya, applied exactly)

- **1080×1920, 30fps, H.264 MP4, 60–90 seconds**
- **Voice:** Kokoro-82M primary via kokoro-onnx, voice `hm_omega`
  (`KOKORO_TTS_VOICE`); fallback Google Cloud TTS `hi-IN-Neural2-B`;
  fallback edge-tts `hi-IN-MadhurNeural`, rate `+1%`, pitch `-2Hz`.
  Sentence-by-sentence TTS; Hindi number-speaking rule
  (1100–1999 "sau" style, 2000+ "hazaar" style, ₹=रुपये, %=प्रतिशत;
  captions keep original digits).
- **Visuals:** Wikimedia Commons real photos → Agnes AI
  (`agnes-image-2.1-flash`) → Pollinations → Pixabay/Pexels stock clips
  cropped to 1080×1920. Ken Burns `zoompan z='min(zoom+0.0007,1.14)'`.
- **Overlay:** Noto Sans Devanagari Bold — hook white fontsize 84, black
  border 3; title gold `0xEEC45E` fontsize 64.
- **Captions:** word-timed via faster-whisper (words always the script's
  own); fallback to sentence captions from TTS timings. Never blocks build.
- **Music:** `assets/music.json` (free CC tracks), volume `0.25`,
  fade-in 2s, looped/trimmed.
- **Script:** Devanagari Hindi 820–1000 chars (QC 600–1250), first line is
  the hook; hook rubric Thospan/Jigyasa/Wazan/Judav/Lambai, verdict
  60% avg + 40% weakest, below 55 = rewrite; smart CTA at end; facts vs
  legend separated; no invented dates/numbers.
- **Reliability:** vault-first (permanent GitHub Release tag `vault`,
  retry vault first, delete vault copy only when all platforms confirm);
  dynamic metadata from the script itself (`gen_meta.py`, AI then
  deterministic fallback); any YT/FB/IG failure = exit 1, recorded in
  `state.json` — never green-wash; `state.json` committed back each run.

## Secrets — never put tokens in files

All credentials are GitHub Secrets only — see `docs/secrets.md` for the
full list (FB/IG, YouTube OAuth, Google TTS, OpenRouter, NVIDIA,
Cloudflare, Groq, Agnes, Pixabay, Pexels, Gemini optional, Threads +
Telegram optional). **No real key/token is in this repo.**

## Project layout

```text
topics.json                               news-topic bank (script:null seeding)
state.json                                posted record / per-platform results
config/topics.yaml                        news fetch config (topics, mix, RSS)
scripts/run.py                            orchestrator: vault -> build -> publish
scripts/gen_scripts.py                    script factory (AI chain, QC, hook score)
scripts/fetch_news.py                     latest Hindi news -> output/news.json
scripts/make_video.py                     TTS + visuals + music + captions -> MP4
scripts/stock_media.py                    Wikimedia / Agnes / Pollinations / stock
scripts/word_captions.py                  faster-whisper word timings (+fallback)
scripts/gen_meta.py                       dynamic title/caption/tags/hashtags
scripts/vault.py / gh_release.py          vault + temporary Release hosting
scripts/publish_yt.py / publish_fb.py / publish_ig.py
scripts/publish_threads.py / publish_tg.py (optional extras)
scripts/publish.py                        thin CLI wrapper over the publishers
scripts/preflight.py / summary.py / post_comment.py
scripts/hindi_numbers.py                  Hindi number-speaking rules
assets/music.json                         background-music track list
tests/test_gate.py                        offline unit-test gate
.github/workflows/script-drafts.yml       script writing (news slots)
.github/workflows/daily-video.yml         build + publish (3 crons)
docs/                                     setup guides (steps only, no secrets)
output/                                   generated news/video (git-ignored)
```

## Run it locally

```bash
pip install -r requirements.txt
python3 -m unittest discover -s tests -v        # offline test gate
python3 scripts/fetch_news.py --run 11:00
python3 scripts/gen_scripts.py --slot 11:00
python3 scripts/run.py --slot 11:00 --dry-run   # builds video, no posting
```

Requirements: Python 3.12, ffmpeg, Noto Sans Devanagari Bold
(`fonts-noto-core` on Ubuntu). Kokoro model files go in
`~/.cache/kokoro/` (`kokoro-v1.0.onnx` + `voices-v1.0.bin`); without
them the TTS chain falls through to Google / edge-tts, then silent
with captions.

## Setup guides

- `docs/setup-graph-api.md` — Meta Graph API app, link Instagram to the
  Facebook Page, long-lived Page token
- `docs/setup-youtube.md` — Google Cloud with `realmenewtv92@gmail.com`,
  YouTube Data API v3, OAuth refresh token
- `docs/secrets.md` — exact GitHub Secrets names
