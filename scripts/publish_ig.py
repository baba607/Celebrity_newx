#!/usr/bin/env python3
"""Instagram Reels publisher (Graph API).

Needs a public URL -> upload the video to a TEMPORARY GitHub Release,
publish the Reel, then DELETE the release immediately (gh_release.py).
Returns media id or raises.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh_release import temporary_public_url, delete_release  # noqa: E402

GRAPH = "https://graph.facebook.com/v21.0"


def publish(video_path, meta, dry_run=False):
    caption = meta.get("caption", meta.get("title", ""))
    ig_user = os.environ.get("IG_USER_ID")
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN")
    if dry_run:
        print(f"[ig] DRY-RUN would create a reel for IG user {ig_user} "
              f"from {video_path} with caption {caption[:60]!r}")
        return "dry-run"
    if not ig_user or not token:
        raise RuntimeError("IG_USER_ID / FB_PAGE_ACCESS_TOKEN not set")
    import requests
    url, release_id = temporary_public_url(video_path)
    try:
        r = requests.post(f"{GRAPH}/{ig_user}/media", data={
            "media_type": "REELS", "video_url": url, "caption": caption,
            "access_token": token}, timeout=120)
        r.raise_for_status()
        creation_id = r.json().get("id")
        if not creation_id:
            raise RuntimeError(f"Instagram container failed: {r.text}")
        r2 = requests.post(f"{GRAPH}/{ig_user}/media_publish", data={
            "creation_id": creation_id, "access_token": token}, timeout=120)
        r2.raise_for_status()
        mid = r2.json().get("id")
        if not mid:
            raise RuntimeError(f"Instagram publish failed: {r2.text}")
        print(f"[ig] published reel {mid}")
        return mid
    finally:
        # Temporary release is deleted immediately, success or failure.
        try:
            delete_release(release_id, os.environ.get("GITHUB_TOKEN") or "")
            print("[ig] temporary release deleted")
        except Exception as e:  # noqa: BLE001
            print(f"[ig] WARNING: temporary release not deleted: {e}")


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8")) if os.path.exists(a.meta) else {}
    print(publish(a.video, meta, a.dry_run))
