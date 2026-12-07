#!/usr/bin/env python3
"""Pre-run checks. Fails loudly on hard requirements; missing optional
secrets are reported, not fatal (publish is dry-run / vault-first then).
Exit 0 = safe to build; exit 1 = do not build.
"""
import os
import shutil
import subprocess
import sys

REQUIRED_SECRETS = ["FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN", "IG_USER_ID",
                    "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"]
OPTIONAL_SECRETS = ["GOOGLE_TTS_API_KEY", "OPENROUTER_API_KEY", "NVIDIA_API_KEY",
                    "CLOUDFLARE_API_TOKEN", "GROQ_API_KEY", "AGNES_API_KEY",
                    "PIXABAY_API_KEY", "PEXELS_API_KEY", "GEMINI_API_KEY",
                    "THREADS_USER_ID", "THREADS_ACCESS_TOKEN",
                    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]


def check():
    problems, warnings = [], []
    if not shutil.which("ffmpeg"):
        problems.append("ffmpeg not found")
    else:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    font = "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"
    if not os.path.exists(font):
        warnings.append("Noto Sans Devanagari Bold not found — hook/title may fall back")
    for mod in ("yaml", "PIL", "requests"):
        try:
            __import__(mod)
        except ImportError:
            problems.append(f"Python module missing: {mod}")
    if not os.path.exists("topics.json"):
        problems.append("topics.json missing")
    if not os.path.exists("config/topics.yaml"):
        problems.append("config/topics.yaml missing")
    dry = os.environ.get("DRY_RUN", "") == "1"
    for s in REQUIRED_SECRETS:
        if not os.environ.get(s):
            (warnings if dry else problems).append(f"secret missing: {s}")
    for s in OPTIONAL_SECRETS:
        if not os.environ.get(s):
            warnings.append(f"optional secret not set: {s} (fallback will be used)")
    for w in warnings:
        print(f"[preflight] WARN: {w}")
    for p in problems:
        print(f"[preflight] FAIL: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(check())
