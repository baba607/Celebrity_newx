#!/usr/bin/env python3
"""Facebook Page video publisher (Graph API). Returns post id or raises."""
import os

GRAPH = "https://graph.facebook.com/v21.0"


def publish(video_path, meta, dry_run=False):
    title = meta.get("title", "आज की ताज़ा खबरें | Celebrity_newx")
    page_id = os.environ.get("FB_PAGE_ID")
    token = os.environ.get("FB_PAGE_ACCESS_TOKEN")
    if dry_run:
        print(f"[fb] DRY-RUN would post {video_path} to Page {page_id} as {title!r}")
        return "dry-run"
    if not page_id or not token:
        raise RuntimeError("FB_PAGE_ID / FB_PAGE_ACCESS_TOKEN not set")
    import requests
    with open(video_path, "rb") as f:
        r = requests.post(f"{GRAPH}/{page_id}/videos",
                          data={"title": title,
                                "description": meta.get("description", ""),
                                "access_token": token},
                          files={"source": f}, timeout=300)
    r.raise_for_status()
    pid = r.json().get("id")
    if not pid:
        raise RuntimeError(f"Facebook upload returned no id: {r.text}")
    print(f"[fb] published post {pid}")
    return pid


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8")) if os.path.exists(a.meta) else {}
    print(publish(a.video, meta, a.dry_run))
