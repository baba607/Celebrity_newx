#!/usr/bin/env python3
"""Pipeline orchestrator — agents 1 -> 2 -> 3 -> 7, with agent 6 fallback.

  trend_agent    (what's trending today)
    -> research_agent (facts for each trend, never invented)
    -> verify_agent   (verify + per-video SEO)
    -> script_agent   (Agent 7: one logical, non-repetitive script per
                        selected story — AI when a key exists, else
                        deterministic; every fact used at most once)
    -> evergreen_agent (ONLY if no news story was selected:
                        verified records video from data/records.json)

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
from script_agent import write_script  # noqa: E402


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

    # Agent 7 — script writer. One logical, non-repetitive script per
    # selected story (AI when a free key exists, else deterministic;
    # every fact used at most once). The script is ATTACHED to the
    # story; a story whose script is None (no usable facts) keeps its
    # place in `selected` — dropping verified stories here would break
    # the verify -> gen_scripts contract, and run.py decides the
    # evergreen fallback from whether any DRAFT exists, not from
    # pipeline selection.
    scripts = []
    for story in selected:
        try:
            draft = write_script(story, story.get("topic", "celebrity"))
        except Exception as e:  # noqa: BLE001 - never block the slot
            print(f"[pipeline] agent 7 (script) failed for "
                  f"{story.get('title', '')[:50]!r}: {e}")
            draft = None
        story["script"] = draft
        if draft is None:
            print(f"[pipeline] agent 7 (script): no script for "
                  f"{story.get('title', '')[:50]!r} — story kept, "
                  f"no draft attached")
        else:
            scripts.append(draft)
    print(f"[pipeline] agent 7 (script): {len(scripts)} scripts written")
    # Agent 6 — evergreen fallback (documented step, NOT executed here):
    # if `selected` is empty, the slot must NOT stay empty. run.py then
    # calls scripts/agents/evergreen_agent.py, which picks one verified
    # record from data/records.json (never repeated within 30 days,
    # category rotated) and builds its script. The pipeline never
    # invents a news story to fill the slot.
    fallback = None
    if not selected:
        fallback = {
            "agent": "evergreen_agent",
            "reason": "no news story passed verification — "
                      "run scripts/agents/evergreen_agent.py",
            "bank": "data/records.json",
        }
        print("[pipeline] agent 6 (evergreen fallback): no news selected — "
              "evergreen record video will be used")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "trends": trends,
        "stories": stories,
        "verified": verified,
        "selected": selected,
        "scripts": scripts,
        "summary": summary,
        "evergreen_fallback": fallback,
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
