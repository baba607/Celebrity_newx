#!/usr/bin/env python3
"""Thin CLI wrapper over the per-platform publishers (Rahasya layout).

Kept for backward compatibility with the earlier skeleton:
  python3 scripts/publish.py --video output/video.mp4 --dry-run
Prefer scripts/run.py for the full vault-first flow.
DRY-RUN BY DEFAULT. In dry-run, missing secrets exit 0.
Live runs: any YT/FB/IG failure exits 1 (see run.py for state recording).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish_yt, publish_fb, publish_ig, publish_tg, publish_threads  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Publish video (dry-run first).")
    ap.add_argument("--video", required=True)
    ap.add_argument("--title", default="आज की ताज़ा खबरें | Celebrity_newx")
    ap.add_argument("--description", default="")
    ap.add_argument("--meta", default="")
    ap.add_argument("--platforms", default="facebook,instagram,youtube")
    ap.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    ap.add_argument("--no-dry-run", dest="dry_run", action="store_false")
    args = ap.parse_args()
    if not os.path.exists(args.video):
        print(f"[publish] ERROR: video not found: {args.video}", file=sys.stderr)
        raise SystemExit(1)
    meta = {}
    if args.meta and os.path.exists(args.meta):
        meta = json.load(open(args.meta, encoding="utf-8"))
    meta.setdefault("title", args.title)
    meta.setdefault("description", args.description)
    meta.setdefault("caption", f"{args.title}\n\n{args.description}".strip())
    pubs = {"facebook": publish_fb.publish, "instagram": publish_ig.publish,
            "youtube": publish_yt.publish, "threads": publish_threads.publish,
            "telegram": publish_tg.publish}
    results, failed = {}, []
    for p in [x.strip() for x in args.platforms.split(",") if x.strip()]:
        try:
            results[p] = pubs[p](args.video, meta, args.dry_run)
        except Exception as e:  # noqa: BLE001
            results[p] = f"FAILED: {e}"
            if p in ("facebook", "instagram", "youtube"):
                failed.append(p)
            print(f"[publish] {p} FAILED: {e}", file=sys.stderr)
    print(f"[publish] Done: {results} (dry_run={args.dry_run})")
    return 1 if (failed and not args.dry_run) else 0


if __name__ == "__main__":
    sys.exit(main())
