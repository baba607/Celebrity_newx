#!/usr/bin/env python3
"""Pipeline orchestrator — agents 1 -> 2 -> 3.

  trend_agent    (what's trending today)
    -> research_agent (facts for each trend, never invented)
    -> verify_agent   (verify + per-video SEO)

Writes:
  output/pipeline.json        — trend list, enriched stories, verified+SEO
  output/verified_news.json   — same shape as scripts/verify_news.py
                                writes, so scripts/gen_scripts.py can
                                consume it unchanged (--verified).

Never blocks the slot: any agent failure is logged and the pipeline
exits non-zero; scripts/run.py then falls back to the old
fetch -> verify -> gen_scripts path.

Stdlib + PyYAML only. Runnable standalone:
  python3 -m scripts.agents.pipeline --news output/news.json \
      --out output/pipeline.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from trend_agent import rank_items, load_bucket_weights  # noqa: E402
from research_agent import enrich  # noqa: E402
from verify_agent import verify_and_seo  # noqa: E402


def run_pipeline(news_path, config_path="config/topics.yaml", limit=6,
                 fetch_articles=True):
    """Run agents 1->2->3. Returns the pipeline dict."""
    with open(news_path, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("items", []) if isinstance(data, dict) else data

    # Agent 1 — trend.
    weights = load_bucket_weights(config_path)
    trends = rank_items(items, weights, limit=limit)
    print(f"[pipeline] agent 1 (trend): {len(trends)} trends")

    # Agent 2 — research.
    stories = [enrich(t, fetch=fetch_articles) for t in trends]
    print(f"[pipeline] agent 2 (research): {len(stories)} enriched, "
          f"{sum(1 for s in stories if s['article_fetched'])} articles fetched")

    # Agent 3 — verify + SEO.
    verified, selected, summary = verify_and_seo(stories, config_path, limit=3)
    print(f"[pipeline] agent 3 (verify+seo): {summary['verified']} verified, "
          f"{summary['developing']} developing, {len(selected)} selected")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "trends": trends,
        "stories": stories,
        "verified": verified,
        "selected": selected,
        "summary": summary,
    }


def main():
    ap = argparse.ArgumentParser(description="Agent pipeline 1->2->3.")
    ap.add_argument("--news", default="output/news.json")
    ap.add_argument("--out", default="output/pipeline.json")
    ap.add_argument("--verified-out", default="output/verified_news.json")
    ap.add_argument("--config", default="config/topics.yaml")
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--no-fetch", dest="fetch", action="store_false",
                    help="Skip article-body fetch (RSS facts only).")
    a = ap.parse_args()
    result = run_pipeline(a.news, a.config, a.limit, a.fetch)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    # verify_news-compatible output so gen_scripts --verified works.
    with open(a.verified_out, "w", encoding="utf-8") as f:
        json.dump({"generated_at": result["generated_at"],
                   "research_started": "04:00 AM IST",
                   "summary": result["summary"],
                   "selected": result["selected"],
                   "items": result["verified"]},
                  f, ensure_ascii=False, indent=2)
    print(f"[pipeline] wrote {a.out} and {a.verified_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
