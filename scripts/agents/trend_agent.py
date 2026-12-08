#!/usr/bin/env python3
"""Agent 1 — Trend watcher.

Finds what's trending TODAY for Celebrity_newx.

Input : list of fetched news items (output/news.json format) — each with
        title, description, source, url, published_at, topic, origin.
Output: ranked trend list — each item with bucket, trend_score and
        why_trending.

Buckets (evergreen, lifetime — docs/content-rules.md):
  bollywood_release, box_office, cricket_match, cricket_records,
  wwe_return, wwe_records, celebrity (fallback).

Scoring (0-100): freshness 40 + source tier 25 + bucket keyword
matches 25 + corroboration 10. Trending is popularity only — never
proof of truth (verification is agent 3's job).

Stdlib + PyYAML only. No network calls — it ranks what fetch_news.py
already fetched. Runnable standalone:
  python3 -m scripts.agents.trend_agent --news output/news.json \
      --out output/trends.json
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

# Substance gate (scripts/verify_news.py): a trend with no numbers,
# concrete event or achievement is gossip, not news — it never reaches
# research/scripting, however viral it is.
try:
    from verify_news import substance_score, SUBSTANCE_MIN_PASS
except ImportError:  # pragma: no cover - verify_news is stdlib-only
    substance_score = None
    SUBSTANCE_MIN_PASS = 2

# Evergreen bucket keyword maps (Hindi + English as they appear in
# headlines). A bucket matches when any keyword appears in title/desc.
BUCKETS = {
    "bollywood_release": [
        "रिलीज़", "रिलीज", "release date", "रिलीज़ डेट", "trailer",
        "ट्रेलर", "फिल्म रिलीज़", "पहले दिन", "रिलीज होगी", "रिलीज हो",
        "आ रही है", "release", "teaser", "टीज़र",
    ],
    "box_office": [
        "बॉक्स ऑफिस", "box office", "कलेक्शन", "कमाई", "करोड़",
        "crore", "collection", "hit", "हिट", "flop", "फ्लॉप",
        "सुपरहिट", "ब्लॉकबस्टर", "blockbuster", "ओपनिंग",
    ],
    "cricket_match": [
        "मैच", "match", "स्कोर", "score", "रन", "विकेट", "wicket",
        "आज का मैच", "कल का मैच", "toss", "टॉस", "प्लेइंग", "innings",
        "पारी", "शतक", "century", "अर्धशतक", "भारत बनाम", "vs ",
    ],
    "cricket_records": [
        "रिकॉर्ड", "record", "रिकॉर्ड तोड़ा", "नया रिकॉर्ड", "सबसे ज्यादा",
        "सबसे तेज", "पहला खिलाड़ी", "इतिहास", "milestone", "मील का पत्थर",
    ],
    "wwe_return": [
        "wwe", "return", "वापसी", "लौट", "comeback", "raw", "smackdown",
        " WrestleMania".lower(), "wrestlemania", "रॉयल रंबल",
    ],
    "wwe_records": [
        "wwe", "champion", "चैंपियन", "चैंपियनशिप", "title", "टाइटल",
        "कितनी बार", "सबसे ज्यादा बार", "undefeated", "जीत", "हारा",
    ],
    "celebrity": [
        "सेलिब्रिटी", "बॉलीवुड", "bollywood", "अभिनेता", "अभिनेत्री",
        "actor", "actress", "शादी", "जन्मदिन",
    ],
}

# WWE keywords must also be present for the WWE buckets (a "record"
# headline about cricket must not land in wwe_records).
BUCKET_GUARDS = {
    "wwe_return": ("wwe",),
    "wwe_records": ("wwe",),
}

DEFAULT_BUCKET_WEIGHTS = {
    "bollywood_release": 15, "box_office": 15, "cricket_match": 15,
    "cricket_records": 14, "wwe_return": 10, "wwe_records": 10,
    "celebrity": 12,
}


def load_bucket_weights(config_path="config/topics.yaml"):
    """Bucket weights from config (insights_agent adjusts them)."""
    weights = dict(DEFAULT_BUCKET_WEIGHTS)
    if yaml is None:
        return weights
    try:
        with open(config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except (OSError, ValueError):
        return weights
    bw = raw.get("bucket_weights") or {}
    for k, v in bw.items():
        if k in weights:
            weights[k] = int(v)
    return weights


def detect_bucket(item):
    """Best evergreen bucket for an item (keyword matches, guarded)."""
    text = f"{item.get('title', '')} {item.get('description', '')}".lower()
    best, best_hits = "celebrity", 0
    for bucket, keywords in BUCKETS.items():
        if bucket == "celebrity":
            continue
        guards = BUCKET_GUARDS.get(bucket, ())
        if guards and not any(g in text for g in guards):
            continue
        hits = sum(1 for kw in keywords if kw.lower() in text)
        if hits > best_hits:
            best, best_hits = bucket, hits
    return best, best_hits


def _age_hours(item, now):
    raw = item.get("published_at") or ""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def _source_tier(source):
    s = (source or "").lower()
    trusted = ("hindustan times", "indian express", "times of india",
               "ndtv", "news18", "ani", "pti", "bbc", "variety",
               "hollywood reporter", "deadline", "people")
    low = ("google news", "social media", "instagram", "twitter",
           "facebook", "youtube", "viral", "unknown", "whatsapp")
    if any(h in s for h in low):
        return "low"
    if any(t in s for t in trusted):
        return "trusted"
    return "medium"


def trend_score(item, bucket, hits, age_hours, confirmations, weights):
    """0-100: freshness 40 + source tier 25 + bucket match 25 + corroboration 10."""
    if age_hours is None:
        freshness = 20
    elif age_hours <= 2:
        freshness = 40
    elif age_hours <= 6:
        freshness = 34
    elif age_hours <= 12:
        freshness = 26
    elif age_hours <= 24:
        freshness = 16
    else:
        freshness = 6
    tier = {"trusted": 25, "medium": 16, "low": 6}[_source_tier(item.get("source", ""))]
    bucket_pts = min(25, hits * 8 + weights.get(bucket, 12) // 2)
    corroboration = min(10, max(confirmations - 1, 0) * 5)
    return min(100, freshness + tier + bucket_pts + corroboration)


def rank_items(items, weights=None, now=None, limit=6):
    """Rank fetched items as trends. Returns list of trend dicts.

    Zero-substance items (emotional/viral gossip with no numbers,
    event or achievement) are dropped BEFORE ranking — trending is
    popularity only, and popularity must never promote gossip into a
    video. Quality over quantity: fewer trends, all substantive.
    """
    weights = weights or load_bucket_weights()
    now = now or datetime.now(timezone.utc)
    if substance_score is not None:
        kept, dropped = [], 0
        for it in items or []:
            sub_score, sub_reasons = substance_score(it)
            if sub_score < SUBSTANCE_MIN_PASS:
                dropped += 1
                print(f"[trend] skipped (no substance): "
                      f"{it.get('title', '')[:60]!r} — "
                      f"{'; '.join(sub_reasons)}")
                continue
            kept.append({**it, "substance_score": sub_score,
                         "substance_reasons": sub_reasons})
        if dropped:
            print(f"[trend] {dropped} zero-substance item(s) skipped")
        items = kept
    # Corroboration: same normalised title from several sources.
    def _norm(t):
        t = re.sub(r"[^\w\s]", " ", (t or "").lower(), flags=re.UNICODE)
        return re.sub(r"\s+", " ", t).strip()
    counts = {}
    for it in items or []:
        counts[_norm(it.get("title", ""))] = counts.get(_norm(it.get("title", "")), 0) + 1
    ranked = []
    for item in items or []:
        bucket, hits = detect_bucket(item)
        age = _age_hours(item, now)
        score = trend_score(item, bucket, hits, age,
                            counts.get(_norm(item.get("title", "")), 1), weights)
        why = []
        if age is not None and age <= 6:
            why.append(f"fresh ({age:.1f}h old)")
        if hits:
            why.append(f"{hits} {bucket} keyword match(es)")
        if counts.get(_norm(item.get("title", "")), 1) > 1:
            why.append(f"corroborated by {counts[_norm(item.get('title',''))]} sources")
        why.append(f"source tier {_source_tier(item.get('source',''))}")
        ranked.append({**item, "bucket": bucket, "bucket_hits": hits,
                       "trend_score": score,
                       "why_trending": "; ".join(why)})
    ranked.sort(key=lambda x: -x["trend_score"])
    return ranked[:limit] if limit else ranked


def main():
    ap = argparse.ArgumentParser(description="Agent 1: find what's trending today.")
    ap.add_argument("--news", default="output/news.json")
    ap.add_argument("--out", default="output/trends.json")
    ap.add_argument("--config", default="config/topics.yaml")
    ap.add_argument("--limit", type=int, default=6)
    a = ap.parse_args()
    with open(a.news, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("items", []) if isinstance(data, dict) else data
    weights = load_bucket_weights(a.config)
    ranked = rank_items(items, weights, limit=a.limit)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                   "count": len(ranked), "trends": ranked},
                  f, ensure_ascii=False, indent=2)
    print(f"[trend] {len(ranked)} trends ranked")
    for t in ranked:
        print(f"  [{t['bucket']}] {t['trend_score']} {t['title']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
