#!/usr/bin/env python3
"""Agent 4 — Publish.

Thin wrapper over the existing per-platform publishers
(scripts/publish_yt.py, publish_fb.py, publish_ig.py, plus the
optional Threads/Telegram publishers). It takes a verified story +
a built video and publishes it with THAT video's SEO metadata
(title/description/tags from agent 3 — never a shared set), then
records the per-platform result.

Contract:
  input : video path + meta dict (title, description, caption, tags,
          hashtags — as built by verify_agent.build_seo)
  output: {"results": {platform: id-or-"dry-run"}, "failed": [...]}

Dry-run by default (safe). Live runs: any YT/FB/IG failure is
recorded and returned in `failed` — never reported as success.

Runnable standalone:
  python3 -m scripts.agents.publish_agent --video output/video_1100.mp4 \
      --meta output/meta.json --dry-run
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import publish_yt  # noqa: E402
import publish_fb  # noqa: E402
import publish_ig  # noqa: E402
import publish_threads  # noqa: E402
import publish_tg  # noqa: E402

REQUIRED = ("youtube", "facebook", "instagram")
PUBLISHERS = {"youtube": publish_yt.publish, "facebook": publish_fb.publish,
              "instagram": publish_ig.publish,
              "threads": publish_threads.publish,
              "telegram": publish_tg.publish}


def publish_video(video, meta, dry_run=True, platforms=None):
    """Publish one video with its own SEO meta. Returns (results, failed)."""
    if not os.path.exists(video):
        raise FileNotFoundError(f"video not found: {video}")
    meta = dict(meta or {})
    meta.setdefault("title", "आज की ताज़ा खबरें | Celebrity_newx")
    meta.setdefault("description", meta.get("caption", ""))
    platforms = platforms or ("youtube", "facebook", "instagram")
    results, failed = {}, []
    for platform in platforms:
        fn = PUBLISHERS.get(platform)
        if fn is None:
            results[platform] = f"FAILED: unknown platform {platform}"
            failed.append(platform)
            continue
        try:
            results[platform] = fn(video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"FAILED: {e}"
            if platform in REQUIRED:
                failed.append(platform)
            print(f"[publish] {platform} FAILED: {e}", file=sys.stderr)
    # Optional platforms never fail the run.
    for platform in ("threads", "telegram"):
        if platform in (platforms or ()):
            continue
        try:
            results[platform] = PUBLISHERS[platform](video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"optional FAILED: {e}"
    return results, failed


def main():
    ap = argparse.ArgumentParser(description="Agent 4: publish a video.")
    ap.add_argument("--video", required=True)
    ap.add_argument("--meta", default="output/meta.json")
    ap.add_argument("--story", default="",
                    help="Optional verified story JSON (its seo is used as meta).")
    ap.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    ap.add_argument("--no-dry-run", dest="dry_run", action="store_false")
    ap.add_argument("--platforms", default="youtube,facebook,instagram")
    a = ap.parse_args()
    meta = {}
    if a.story and os.path.exists(a.story):
        with open(a.story, encoding="utf-8") as f:
            meta = json.load(f).get("seo", {})
    if a.meta and os.path.exists(a.meta):
        with open(a.meta, encoding="utf-8") as f:
            meta = {**json.load(f), **{k: v for k, v in meta.items() if v}}
    results, failed = publish_video(
        a.video, meta, a.dry_run,
        [p.strip() for p in a.platforms.split(",") if p.strip()])
    print(f"[publish] Done: {results} (dry_run={a.dry_run})")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
