#!/usr/bin/env python3
"""Fetch the latest Hindi news for Celebrity_newx.

Free RSS only — no API key needed.
Primary source: Google News RSS (Hindi, India). Backup: BBC Hindi RSS.

Output: JSON list of items with title, source, url, published_at, topic,
origin ("indian" | "world") and language ("hi").

Mix target (config/topics.yaml): 70% Indian / 30% world news, latest only.
WWE is occasional: at most 1 item, only in the 11:00 IST run, < 24h old.
"""
import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import yaml  # PyYAML, see requirements.txt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_body import fetch_article  # noqa: E402

USER_AGENT = "CelebrityNewxNewsBot/1.0 (+https://github.com/baba607/Celebrity_newx)"


def clean_description(raw):
    """RSS <description> is a snippet (often with HTML). Strip tags and
    entities so scripts have real facts to use, not markup."""
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    # Google News sometimes prefixes the snippet with the source name.
    return text


def parse_rss(xml_bytes):
    """Parse an RSS/Atom feed with the stdlib. Returns list of dicts."""
    root = ET.fromstring(xml_bytes)
    items = []
    # RSS 2.0
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        source = (item.findtext("source") or "").strip()
        desc = clean_description(item.findtext("description") or "")
        if title and link:
            items.append({"title": title, "url": link,
                          "published_raw": pub, "source": source,
                          "description": desc})
    # Atom fallback
    if not items:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("a:entry", ns):
            title = (entry.findtext("a:title", namespaces=ns) or "").strip()
            link_el = entry.find("a:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""
            pub = (entry.findtext("a:updated", namespaces=ns) or "").strip()
            desc = clean_description(
                entry.findtext("a:summary", namespaces=ns) or "")
            if title and link:
                items.append({"title": title, "url": link,
                              "published_raw": pub, "source": "",
                              "description": desc})
    return items


def parse_date(raw):
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def fetch_url(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def google_news_url(query, hl="hi", gl="IN", ceid="IN:hi"):
    q = urllib.parse.quote(query)
    return (f"https://news.google.com/rss/search?q={q}"
            f"&hl={hl}&gl={gl}&ceid={ceid}")


def fetch_all(cfg, run, cutoff):
    """One full fetch pass. Returns list of fresh, de-duplicated items."""
    seen_urls, seen_titles, collected = set(), set(), []

    def add(item, topic, origin):
        url, title = item["url"], item["title"]
        if url in seen_urls or title.lower() in seen_titles:
            return
        dt = parse_date(item.get("published_raw", ""))
        if dt is None or dt < cutoff:
            return
        seen_urls.add(url)
        seen_titles.add(title.lower())
        collected.append({
            "title": title,
            "description": item.get("description", ""),
            "source": item.get("source") or "Google News",
            "url": url,
            "published_at": dt.isoformat(),
            "topic": topic,
            "origin": origin,
            "language": cfg.get("language", "hi"),
        })

    # 1) Google News RSS per topic/query (Hindi, India).
    for topic in cfg["topics"]:
        if topic.get("occasional") and run != "11:00":
            continue  # WWE: only in the 11:00 run
        for query in topic["queries"]:
            try:
                xml = fetch_url(google_news_url(query))
            except Exception as e:  # noqa: BLE001 - one dead feed must not kill the run
                print(f"WARN: Google News feed failed for {query!r}: {e}",
                      file=sys.stderr)
                continue
            for item in parse_rss(xml):
                add(item, topic["name"], topic["origin"])

    # 2) Backup RSS feeds from config (e.g. BBC Hindi).
    for src in cfg.get("sources", []):
        if src.get("type") != "rss":
            continue
        try:
            xml = fetch_url(src["url"])
        except Exception as e:  # noqa: BLE001
            print(f"WARN: backup feed {src['name']} failed: {e}",
                  file=sys.stderr)
            continue
        for item in parse_rss(xml):
            title = item["title"].lower()
            topic = "celebrity"
            for t in cfg["topics"]:
                if t["name"] in title or t.get("label_hi", "") in title:
                    topic = t["name"]
                    break
            add(item, topic, src.get("origin", "world"))

    collected.sort(key=lambda x: x["published_at"], reverse=True)
    return collected


def select(collected, cfg):
    """Enforce the 70/30 Indian/world mix and the WWE cap."""
    max_items = cfg.get("max_items", 6)
    indian_pct = cfg.get("mix", {}).get("indian_percent", 70)
    n_indian = round(max_items * indian_pct / 100)
    indian = [i for i in collected if i["origin"] == "indian"][:n_indian]
    world = [i for i in collected if i["origin"] == "world"][
        : max_items - len(indian)]
    selected = sorted(indian + world,
                      key=lambda x: x["published_at"], reverse=True)
    if len(selected) < max_items:  # backfill if one side ran short
        rest = [i for i in collected if i not in selected]
        selected = sorted(selected + rest[: max_items - len(selected)],
                          key=lambda x: x["published_at"], reverse=True)
    wwe = [i for i in selected if i["topic"] == "wwe"]
    if len(wwe) > 1:  # WWE cap: at most 1 item
        selected = [i for i in selected if i["topic"] != "wwe"] + wwe[:1]
        selected.sort(key=lambda x: x["published_at"], reverse=True)
    return selected


def main():
    ap = argparse.ArgumentParser(description="Fetch latest Hindi news.")
    ap.add_argument("--config", default="config/topics.yaml")
    ap.add_argument("--out", default="output/news.json")
    ap.add_argument("--run", default="",
                    help='Run slot, e.g. "06:00", "11:00", "15:00" (IST). '
                         "WWE is only included for 11:00.")
    ap.add_argument("--max-age-hours", type=int, default=0,
                    help="Override config max_age_hours (0 = use config).")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    now = datetime.now(timezone.utc)
    max_age = args.max_age_hours or cfg.get("max_age_hours", 10)
    collected = fetch_all(cfg, args.run,
                          now - timedelta(hours=max_age))
    if len(collected) < 3:
        # Genuinely re-fetch with the wider fallback window.
        fb_hours = cfg.get("fallback_max_age_hours", 24)
        print(f"Only {len(collected)} items in last {max_age}h; "
              f"re-fetching with {fb_hours}h window", file=sys.stderr)
        collected = fetch_all(cfg, args.run,
                              now - timedelta(hours=fb_hours))

    selected = select(collected, cfg)
    if not selected:
        print("ERROR: no fresh news found at all — check the feeds",
              file=sys.stderr)
        raise SystemExit(1)

    # Full story, not just the headline: try each selected item's own
    # URL for its article body (direct publisher links only — Google
    # News links are skipped inside fetch_article). A missing body
    # does NOT drop the item here; the research agent retries with
    # the other sources + Bing search, and gen_scripts skips any
    # story that still has no body facts. Never blocks the slot.
    for item in selected:
        body = fetch_article(item.get("url", ""), timeout=15,
                             max_chars=3000)
        item["article_text"] = body
        item["article_fetched"] = bool(body)
        if body:
            print(f"  [body] {len(body)} chars: {item['title'][:50]}")

    out = {
        "generated_at": now.isoformat(),
        "language": cfg.get("language", "hi"),
        "run": args.run,
        "count": len(selected),
        "items": selected,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"Wrote {len(selected)} items to {args.out}")
    for item in selected:
        print(f"  [{item['origin']}/{item['topic']}] {item['title']}")


if __name__ == "__main__":
    main()
