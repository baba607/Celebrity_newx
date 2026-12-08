#!/usr/bin/env python3
"""Agent 3 — Verify + SEO.

Two jobs, in order:

1. Verify — wraps scripts/verify_news.py (imported, NOT duplicated):
   status VERIFIED / DEVELOPING / UNVERIFIED / REJECTED, with the
   sensitive-topic hard gate (death, divorce, affair, arrest, serious
   illness, legal allegation: only VERIFIED may be used).

2. SEO — builds per-video metadata FROM THAT VIDEO'S OWN story:
   title, description (2-3 lines, with the real facts), tags (10-15,
   from topic + trending keywords + names + bucket keywords), keywords
   list, hashtags. NEVER reuses one fixed tag/description set — every
   video's SEO is generated from its own story, so two different
   stories always get different tags/descriptions.

Stdlib + PyYAML only. Runnable standalone:
  python3 -m scripts.agents.verify_agent --input output/research.json \
      --out output/verified_seo.json
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from verify_news import verify_items, select_top, load_verification_config  # noqa: E402
from gen_meta import deterministic_meta  # noqa: E402

BUCKET_TAGS = {
    "bollywood_release": ["Bollywood Release", "New Movie", "Film Release Date"],
    "box_office": ["Box Office Collection", "Movie Collection", "Hit Ya Flop"],
    "cricket_match": ["Cricket Match", "Live Score", "India Cricket"],
    "cricket_records": ["Cricket Records", "World Record", "Cricket History"],
    "wwe_return": ["WWE Return", "WWE News", "Wrestling"],
    "wwe_records": ["WWE Records", "WWE Champion", "WWE History"],
    "celebrity": ["Celebrity News", "Bollywood News"],
}

BUCKET_KEYWORDS = {
    "bollywood_release": ["release date", "trailer", "new film"],
    "box_office": ["box office", "collection", "crore", "hit", "flop"],
    "cricket_match": ["match", "score", "runs", "wickets"],
    "cricket_records": ["record", "records", "history"],
    "wwe_return": ["return", "wwe", "comeback"],
    "wwe_records": ["champion", "records", "wwe"],
    "celebrity": ["celebrity", "bollywood"],
}

STOP = set("और का की के को से में ने पर है हैं था थी थे यह वह जो तो भी न ही एक".split())


def _story_keywords(story, limit=6):
    text = f"{story.get('title', '')} {story.get('description', '')}"
    words = re.findall(r"[\u0900-\u097Fa-zA-Z]{3,}", text)
    freq = {}
    for w in words:
        if w in STOP:
            continue
        freq[w] = freq.get(w, 0) + 1
    return sorted(freq, key=lambda w: -freq[w])[:limit]


def _facts_line(facts):
    """One description line from REAL extracted facts only."""
    parts = []
    if facts.get("runs"):
        parts.append(f"{int(facts['runs'][0])} रन")
    if facts.get("wickets"):
        parts.append(f"{int(facts['wickets'][0])} विकेट")
    if facts.get("collections_crore"):
        parts.append(f"₹{facts['collections_crore'][0]:g} करोड़")
    if facts.get("championships"):
        parts.append(f"{int(facts['championships'][0])} बार चैंपियन")
    if facts.get("dates"):
        parts.append(facts["dates"][0])
    return " • ".join(parts)


def build_seo(story):
    """Per-video SEO from this story only. Never a fixed shared set."""
    bucket = story.get("bucket", "celebrity")
    facts = story.get("facts", {}) or {}
    kws = _story_keywords(story)
    names = (facts.get("names") or [])[:3]
    # Description: 2-3 lines, facts first, then the story line.
    desc_lines = []
    facts_line = _facts_line(facts)
    if facts_line:
        desc_lines.append(f"आंकड़े: {facts_line}।")
    title_text = (story.get("title", "") or "").strip()
    if title_text:
        desc_lines.append(title_text)
    desc_lines.append(
        f"पूरी जानकारी के लिए वीडियो देखें और @{ 'celebrity_newx' } को फॉलो करें।")
    description = "\n".join(desc_lines[:3])

    tags = []
    for t in (names + kws + BUCKET_TAGS.get(bucket, []) +
              [story.get("topic", ""), "Hindi News", "Celebrity_newx"]):
        if t and t not in tags:
            tags.append(t)
    tags = tags[:15]
    keywords = list(dict.fromkeys(
        kws + BUCKET_KEYWORDS.get(bucket, []) + names))[:12]
    hashtags = [f"#{re.sub(r'[^\\u0900-\\u097Fa-zA-Z0-9]', '', k)}"
                for k in (kws[:4] + names[:2])]
    hashtags = [h for h in hashtags if len(h) > 1]
    hashtags.append("#CelebrityNewx")
    # Base title/description from the deterministic per-script meta,
    # then override with the fact-rich description built above.
    base = deterministic_meta(
        story.get("title", "") or story.get("description", ""),
        hook=title_text[:60], topic=story.get("topic", ""))
    seo = {
        "title": base["title"],
        "description": description,
        "caption": f"{base['title']}\n\n{description}",
        "tags": tags,
        "keywords": keywords,
        "hashtags": list(dict.fromkeys(hashtags))[:10],
        "source": "verify_agent",
    }
    return seo


def verify_and_seo(stories, config_path="config/topics.yaml", limit=3):
    """Verify enriched stories, select top usable, attach per-video SEO."""
    cfg = load_verification_config(config_path)
    verified, summary = verify_items(stories, cfg)
    selected = select_top(verified, limit=limit)
    for story in selected:
        story["seo"] = build_seo(story)
    return verified, selected, summary


def main():
    ap = argparse.ArgumentParser(description="Agent 3: verify + per-video SEO.")
    ap.add_argument("--input", default="output/research.json")
    ap.add_argument("--out", default="output/verified_seo.json")
    ap.add_argument("--config", default="config/topics.yaml")
    ap.add_argument("--limit", type=int, default=3)
    a = ap.parse_args()
    with open(a.input, encoding="utf-8") as f:
        data = json.load(f)
    stories = data.get("stories", data.get("items", [])) if isinstance(data, dict) else data
    verified, selected, summary = verify_and_seo(stories, a.config, a.limit)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                   "summary": summary, "selected": selected,
                   "items": verified},
                  f, ensure_ascii=False, indent=2)
    print(f"[verify] {summary['verified']} verified, "
          f"{summary['developing']} developing, {summary['unverified']} "
          f"unverified, {summary['rejected']} rejected — "
          f"{len(selected)} selected")
    for s in selected:
        print(f"  [{s['status']}] {s['title'][:70]} | tags: "
              f"{', '.join(s['seo']['tags'][:4])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
