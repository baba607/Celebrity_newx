#!/usr/bin/env python3
"""YouTube Shorts publisher (Data API v3). Returns video id or raises.

Failure = exception -> run.py records it in state.json and exits 1.
Never green-wash: success is only claimed when the API returns a video id.
"""
import os
import sys


def publish(video_path, meta, dry_run=False):
    title = meta.get("title", "आज की ताज़ा खबरें | Celebrity_newx")
    if dry_run:
        print(f"[yt] DRY-RUN would upload {video_path} as {title!r}")
        return "dry-run"
    client_id = os.environ.get("YT_CLIENT_ID")
    client_secret = os.environ.get("YT_CLIENT_SECRET")
    refresh = os.environ.get("YT_REFRESH_TOKEN")
    if not (client_id and client_secret and refresh):
        raise RuntimeError("YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN not set")
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from google.oauth2.credentials import Credentials
    except ImportError as e:
        raise RuntimeError(f"google-api-python-client not installed: {e}")
    creds = Credentials(None, refresh_token=refresh,
                        token_uri="https://oauth2.googleapis.com/token",
                        client_id=client_id, client_secret=client_secret)
    youtube = build("youtube", "v3", credentials=creds)
    body = {"snippet": {"title": title[:100],
                        "description": meta.get("description", ""),
                        "tags": meta.get("tags", ["Celebrity_newx"]),
                        "categoryId": "24"},
            "status": {"privacyStatus": "public",
                       "selfDeclaredMadeForKids": False}}
    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    resp = youtube.videos().insert(part="snippet,status", body=body,
                                   media_body=media).execute()
    vid = resp.get("id")
    if not vid:
        raise RuntimeError(f"YouTube upload returned no video id: {resp}")
    print(f"[yt] uploaded https://youtube.com/shorts/{vid}")
    return vid


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8")) if os.path.exists(a.meta) else {}
    print(publish(a.video, meta, a.dry_run))
