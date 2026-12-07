#!/usr/bin/env python3
"""Telegram auto-post (OPTIONAL extra). Failure never fails the video.

Sends the video to TELEGRAM_CHAT_ID via TELEGRAM_BOT_TOKEN.
Returns message id or raises; run.py treats TG failure as non-fatal.
"""
import os


def publish(video_path, meta, dry_run=False):
    caption = meta.get("caption", meta.get("title", ""))
    if dry_run:
        print(f"[tg] DRY-RUN would send {video_path} to Telegram chat "
              f"{os.environ.get('TELEGRAM_CHAT_ID')}")
        return "dry-run"
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
    import requests
    with open(video_path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendVideo",
                          data={"chat_id": chat, "caption": caption[:1024]},
                          files={"video": f}, timeout=300)
    r.raise_for_status()
    mid = r.json().get("result", {}).get("message_id")
    print(f"[tg] sent message {mid}")
    return mid


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8")) if os.path.exists(a.meta) else {}
    print(publish(a.video, meta, a.dry_run))
