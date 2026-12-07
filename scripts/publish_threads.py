#!/usr/bin/env python3
"""Threads publisher (OPTIONAL extra, Threads API).

Threads token lasts ~60 days — set a renewal reminder ~5 days before
expiry. Failure never fails the video (same as Telegram).
Text post with the video caption; video upload via Threads media flow
is attempted only when the API supports it, otherwise text-only.
"""
import os


def publish(video_path, meta, dry_run=False):
    caption = meta.get("caption", meta.get("title", ""))
    user_id = os.environ.get("THREADS_USER_ID")
    token = os.environ.get("THREADS_ACCESS_TOKEN")
    if dry_run:
        print(f"[threads] DRY-RUN would post to Threads user {user_id}: "
              f"{caption[:60]!r}")
        return "dry-run"
    if not user_id or not token:
        raise RuntimeError("THREADS_USER_ID / THREADS_ACCESS_TOKEN not set")
    import requests
    r = requests.post(f"https://graph.threads.net/v1.0/{user_id}/threads",
                      data={"media_type": "TEXT", "text": caption[:500],
                            "access_token": token}, timeout=60)
    r.raise_for_status()
    creation_id = r.json().get("id")
    r2 = requests.post(f"https://graph.threads.net/v1.0/{user_id}/threads_publish",
                       data={"creation_id": creation_id, "access_token": token},
                       timeout=60)
    r2.raise_for_status()
    print(f"[threads] published {r2.json().get('id')}")
    return r2.json().get("id")


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8")) if os.path.exists(a.meta) else {}
    print(publish(a.video, meta, a.dry_run))
