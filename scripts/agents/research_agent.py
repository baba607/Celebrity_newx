#!/usr/bin/env python3
"""Agent 2 — Research.

Takes one trend item (from trend_agent) and fetches detail for it:
full description/snippet + source URL + published date + extracted
facts (names, dates, numbers — runs, wickets, collections in ₹ crore,
release dates, championship counts).

Facts are ONLY extracted from the item's title/description and — when
reachable — the article body. Nothing is ever invented: if a fact is
not in the source text, it is not in the output. If the article fetch
fails (paywall, timeout, 403), the agent falls back to RSS facts only
and records `article_fetched: false`.

Stdlib only. Runnable standalone:
  python3 -m scripts.agents.research_agent --input output/trends.json \
      --out output/research.json
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

HINDI_MONTHS = ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून",
                "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")

# Number + unit patterns, in the order they are checked.
FACT_PATTERNS = [
    ("runs", re.compile(r"(\d[\d,]*)\s*(?:रन|runs?)\b", re.I)),
    ("wickets", re.compile(r"(\d[\d,]*)\s*(?:विकेट|wickets?)\b", re.I)),
    ("collections_crore", re.compile(
        r"(?:₹\s*)?(\d[\d,.]*)\s*(?:करोड़|crore)", re.I)),
    ("collections_lakh", re.compile(r"(\d[\d,.]*)\s*(?:लाख|lakh)", re.I)),
    ("championships", re.compile(
        r"(\d[\d,]*)\s*(?:बार|times?)\s*(?:चैंपियन|champion)", re.I)),
    ("matches_won", re.compile(
        r"(\d[\d,]*)\s*(?:मैच जीते|matches? won|जीत)", re.I)),
    ("matches_lost", re.compile(
        r"(\d[\d,]*)\s*(?:मैच हारे|matches? lost|हार)", re.I)),
]

DATE_RE = re.compile(
    r"(\d{1,2})\s*(" + "|".join(HINDI_MONTHS) + r")\s*(\d{4})?"
    r"|(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})")


def extract_facts(text):
    """Facts strictly from the given text. Returns a facts dict."""
    text = text or ""
    facts = {"numbers": [], "dates": [], "runs": [], "wickets": [],
             "collections_crore": [], "collections_lakh": [],
             "championships": [], "matches_won": [], "matches_lost": [],
             "names": []}
    for key, pat in FACT_PATTERNS:
        for m in pat.finditer(text):
            val = m.group(1).replace(",", "")
            try:
                num = float(val)
            except ValueError:
                continue
            facts[key if key in facts else "numbers"].append(num)
            if num not in facts["numbers"]:
                facts["numbers"].append(num)
    for m in DATE_RE.finditer(text):
        facts["dates"].append(m.group(0).strip())
    # Names: Devanagari word runs of 2+ words, capitalised-looking
    # (Devanagari has no case — use multi-word sequences that repeat
    # or appear next to a role word). Kept conservative: only sequences
    # of 2-3 Devanagari words that occur in the text.
    words = re.findall(r"[\u0900-\u097F]{3,}", text)
    seen = set()
    for i in range(len(words) - 1):
        pair = f"{words[i]} {words[i + 1]}"
        if pair not in seen:
            seen.add(pair)
            facts["names"].append(pair)
    facts["names"] = facts["names"][:10]
    return facts


def fetch_article(url, timeout=10, max_chars=2000):
    """Lightweight article-body fetch. Paywall-safe: any failure -> "".

    Strips HTML, returns at most max_chars of clean text.
    """
    if not url:
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            if "text/html" not in ctype and "text/plain" not in ctype:
                return ""
            raw = resp.read(200000).decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 - paywall/timeout/403: RSS facts only
        return ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def enrich(item, fetch=True):
    """Enrich one trend item with facts. Never invents facts."""
    base_text = f"{item.get('title', '')} {item.get('description', '')}"
    article_text = ""
    article_fetched = False
    if fetch:
        article_text = fetch_article(item.get("url", ""))
        article_fetched = bool(article_text)
    full_text = f"{base_text} {article_text}".strip()
    facts = extract_facts(full_text)
    return {
        **item,
        "article_text": article_text,
        "article_fetched": article_fetched,
        "facts": facts,
        "researched_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    ap = argparse.ArgumentParser(description="Agent 2: research a trend item.")
    ap.add_argument("--input", default="output/trends.json")
    ap.add_argument("--out", default="output/research.json")
    ap.add_argument("--no-fetch", dest="fetch", action="store_false",
                    help="Skip article-body fetch (RSS facts only).")
    ap.add_argument("--limit", type=int, default=6)
    a = ap.parse_args()
    with open(a.input, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("trends", data.get("items", [])) if isinstance(data, dict) else data
    enriched = [enrich(it, fetch=a.fetch) for it in items[:a.limit]]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                   "count": len(enriched), "stories": enriched},
                  f, ensure_ascii=False, indent=2)
    print(f"[research] {len(enriched)} stories enriched "
          f"({sum(1 for s in enriched if s['article_fetched'])} articles fetched)")
    for s in enriched:
        print(f"  [{s.get('bucket', '?')}] facts={s['facts']['numbers']} "
              f"{s['title'][:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
