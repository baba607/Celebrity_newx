#!/usr/bin/env python3
"""Instagram Reels publisher (Graph API).

Needs a public URL -> upload the video to a TEMPORARY GitHub Release,
publish the Reel, then DELETE the release immediately (gh_release.py).
Returns media id or raises.

Live run #4 failed with 400 on media_publish because publish was called
immediately after container creation, while the container was still
processing. This module now polls the container status until FINISHED
before publishing, and retries media_publish once after a 30s wait if
it returns 400. Graph API v25.0; the container is created with
share_to_feed=true so the Reel also appears in the feed; after a
successful publish the permalink is fetched and logged.
"""
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh_release import temporary_public_url, delete_release  # noqa: E402

GRAPH = "https://graph.facebook.com/v25.0"

POLL_INTERVAL_SECONDS = 10
POLL_TIMEOUT_SECONDS = 600  # 10 minutes (60 x 10s polls)
PUBLISH_RETRY_WAIT_SECONDS = 30


def _raise_for_status(r, what):
    """raise_for_status that keeps the error body in the message.

    A bare 400 tells nobody anything (run #11, Dec 10: FB + IG both
    failed with bare 400s and the log had no body to diagnose). The
    HTTPError type and its .response are preserved so the retry-on-400
    logic in publish() keeps working.
    """
    try:
        r.raise_for_status()
    except requests.exceptions.HTTPError as e:
        body = (getattr(r, "text", "") or "")[:500]
        raise requests.exceptions.HTTPError(
            f"{e} — {what} response: {body}",
            response=getattr(e, "response", r))


def get_container_status(creation_id, token):
    """GET /{creation_id}?fields=status_code,status. Returns the JSON."""
    r = requests.get(f"{GRAPH}/{creation_id}",
                     params={"fields": "status_code,status",
                             "access_token": token}, timeout=60)
    _raise_for_status(r, "Instagram container status")
    return r.json()


def wait_for_finished(creation_id, token, timeout=POLL_TIMEOUT_SECONDS,
                      interval=POLL_INTERVAL_SECONDS):
    """Poll until the container is FINISHED.

    Raises RuntimeError if the container reports ERROR/EXPIRED, or if
    it never reaches FINISHED within `timeout` seconds.
    """
    deadline = time.monotonic() + timeout
    while True:
        data = get_container_status(creation_id, token)
        status = (data.get("status_code") or "").upper()
        if status == "FINISHED":
            return data
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(
                f"Instagram container {creation_id} failed with status "
                f"{status}: {data}")
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Instagram container {creation_id} did not finish within "
                f"{timeout}s (last status: {status or data})")
        print(f"[ig] container {creation_id} status {status or 'unknown'} — "
              f"waiting {interval}s", flush=True)
        time.sleep(interval)


def _publish_once(ig_user, creation_id, token):
    r = requests.post(f"{GRAPH}/{ig_user}/media_publish", data={
        "creation_id": creation_id, "access_token": token}, timeout=120)
    _raise_for_status(r, "Instagram media_publish")
    mid = r.json().get("id")
    if not mid:
        raise RuntimeError(f"Instagram publish failed: {r.text}")
    return mid


def get_permalink(media_id, token):
    """GET /{media_id}?fields=permalink. Returns the permalink URL."""
    r = requests.get(f"{GRAPH}/{media_id}",
                     params={"fields": "permalink", "access_token": token},
                     timeout=60)
    _raise_for_status(r, "Instagram permalink")
    link = r.json().get("permalink")
    if not link:
        raise RuntimeError(f"Instagram permalink missing for {media_id}: "
                           f"{r.text}")
    return link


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
    url, release_id = temporary_public_url(video_path)
    try:
        r = requests.post(f"{GRAPH}/{ig_user}/media", data={
            "media_type": "REELS", "video_url": url, "caption": caption,
            "share_to_feed": "true",
            "access_token": token}, timeout=120)
        _raise_for_status(r, "Instagram container creation")
        creation_id = r.json().get("id")
        if not creation_id:
            raise RuntimeError(f"Instagram container failed: {r.text}")
        # Wait for Instagram to finish processing the container before
        # publishing — publishing an IN_PROGRESS container returns 400.
        wait_for_finished(creation_id, token)
        try:
            mid = _publish_once(ig_user, creation_id, token)
        except requests.exceptions.HTTPError as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status != 400:
                raise
            # One retry: wait, re-check the container, publish once more.
            print("[ig] media_publish returned 400 — waiting "
                  f"{PUBLISH_RETRY_WAIT_SECONDS}s, re-checking container, "
                  "then retrying once", file=sys.stderr)
            time.sleep(PUBLISH_RETRY_WAIT_SECONDS)
            wait_for_finished(creation_id, token)
            mid = _publish_once(ig_user, creation_id, token)
        try:
            permalink = get_permalink(mid, token)
        except Exception as e:  # noqa: BLE001
            # The Reel is live; a failed permalink lookup must not fail
            # the publish — log loudly and carry on.
            print(f"[ig] WARNING: published {mid} but permalink fetch "
                  f"failed: {e}", file=sys.stderr)
            permalink = None
        if permalink:
            print(f"[ig] published reel {mid} — {permalink}")
        else:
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
