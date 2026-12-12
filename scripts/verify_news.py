#!/usr/bin/env python3
"""Balanced news verification for Celebrity_newx.

Runs between fetch_news.py and gen_scripts.py. It checks every fetched
story for importance, trend, authenticity and freshness — but it NEVER
lets verification alone block all videos:

* VERIFIED stories are used. Anything else is REJECTED — never hedged
  into a video (Anil, Dec 11: no "कहा जाता है...", no "पुष्टि बाकी
  है", no "चर्चा में है". Verify once; if it checks out, state it
  directly as fact; if it cannot be verified, reject the story and
  fall through to the evergreen fallback).
* If fewer than 3 usable stories exist, 1-2 videos are made from the
  best usable ones. UNVERIFIED / REJECTED stories are NEVER used to
  fill the quota.

Scoring (0-100): verification 35, trending 25, freshness 15,
audience interest 15, video potential 10. Verification is a hard gate
for sensitive topics only — a high total score never overrides it.

Statuses:
* VERIFIED   — score >= 70 with >= 2 independent sources, OR 1 trusted
               source with original statement/evidence.
* DEVELOPING — no longer assigned: a story that is credible but not
               fully confirmed is REJECTED (Dec 11 — never hedged into
               a video). The label survives only in old reports.
* UNVERIFIED — score < 50, or social-only / anonymous claim.
* REJECTED   — duplicate of a kept story, > 24h old, fake/death-hoax
               pattern, a sensitive topic without strong evidence, or
               any story that is not fully confirmed.

Stdlib + PyYAML only. No network calls — verification here is based on
the fetched items' source, corroboration, date and evidence fields.
Trending is popularity only, never proof of truth.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is in requirements.txt
    yaml = None

# --- defaults (overridable from config/topics.yaml `verification:`) -----
DEFAULT_TRUSTED = [
    "variety", "hollywood reporter", "deadline", "people",
    "hindustan times", "indian express", "bbc hindi", "bbc",
    "times of india", "ndtv", "news18", "ani", "pti",
]
DEFAULT_WEIGHTS = {"verification": 35, "trending": 25, "freshness": 15,
                   "audience": 15, "video": 10}
DEFAULT_TOPIC_WEIGHTS = {"bollywood": 15, "celebrity": 14, "cricket": 13,
                         "tollywood": 12, "hollywood": 12, "wwe": 8}
# Sources that are not publishers at all — a post there is a rumour
# until an established publisher confirms it.
LOW_SOURCE_HINTS = ("google news", "social media", "instagram", "twitter",
                    "facebook", "youtube", "viral", "unknown", "anonymous",
                    "whatsapp", "telegram", "reddit", "x.com")
# A story that only says a rumour exists is not a confirmed story.
FAKE_PATTERNS = (
    "death hoax", "मौत की अफवाह", "निधन की अफवाह", "fake news",
    "फर्जी खबर", "फेक न्यूज़", "फेक खबर", "अफवाह फैल",
    "झूठी खबर", "misleading",
)
# Sensitive topics: death, divorce, affair, arrest, serious illness,
# legal allegation — in Hindi and English, as they appear in headlines.
SENSITIVE_PATTERNS = (
    "मौत", "निधन", "death", "died", "passes away", "demise",
    "तलाक", "divorce", "अफेयर", "affair",
    "गिरफ्तार", "arrest", "arrested",
    "बीमार", "गंभीर बीमारी", "serious illness", "hospitalised",
    "hospitalized", "icu", "आरोप", "allegation", "alleged",
    "मुकदमा", "lawsuit", "court case", "एफआईआर", "fir ",
)
EVIDENCE_HINTS = (
    "official", "statement", "announcement", "interview", "confirmed",
    "आधिकारिक", "बयान", "घोषणा", "इंटरव्यू", "पुष्टि", "कन्फर्म",
)

# --- substance: is this actually NEWS? ---------------------------------
# "श्रद्धा रो पड़ी" is gossip, not news — a story must have at least one
# of: numbers (collections, runs, wickets, records, dates), a concrete
# event (release, match result, award, announcement) or a verifiable
# achievement. Pure emotional/viral stories (someone cried, someone
# looked sad, a photo went viral with no event behind it) score 0 and
# are SKIPPED, even if trending. Quality over quantity: fewer videos,
# all complete and substantive.
SUBSTANCE_POINTS_PER_CATEGORY = 2
SUBSTANCE_MIN_PASS = 2  # any one category present passes

# A number only counts as substance when it is a quantity: next to a
# unit (crore/runs/wickets/...) or a 3+ digit figure that is not a year.
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER_RE = re.compile(r"[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?")
_NUMBER_UNITS = (
    "करोड़", "crore", "लाख", "lakh", "अरब", "billion", "million",
    "रन", "runs", "विकेट", "wicket", "शतक", "century", "अर्धशतक",
    "%", "₹", "$", "स्कोर", "score", "पॉइंट", "points",
    "सेकंड", "second", "मैचों",
)
_EVENT_KEYWORDS = (
    "रिलीज़", "रिलीज", "release", "ट्रेलर", "trailer", "टीज़र", "teaser",
    "जीत", "won", "हारा", "हराया", "lost", "पुरस्कार", "award",
    "घोषणा", "announced", "announcement", "डेब्यू", "debut",
    "वापसी", "comeback", "return", "चैंपियन", "champion",
    "शादी", "wedding", "मैच", "match", "टॉस", "toss",
    "कलेक्शन", "collection", "कमाई", "बॉक्स ऑफिस", "box office",
    "लॉन्च", "launch", "नॉमिनेट", "nominat",
)
_ACHIEVEMENT_KEYWORDS = (
    "रिकॉर्ड", "record", "तोड़ा", "तोड़", "broke", "broken",
    "सबसे तेज", "fastest", "सबसे ज्यादा", "most",
    "पहला खिलाड़ी", "मील का पत्थर", "milestone",
    "चैंपियनशिप", "championship", "ट्रॉफी", "trophy",
    "इतिहास रचा", "इतिहास", "history",
)
# Emotion/viral-only markers: used only for the rejection reason when a
# story scores 0 — they never count as substance themselves.
_EMOTION_MARKERS = (
    "रो पड़ी", "रो पड़े", "रोया", "रोई", "रोने लगी", "आंसू",
    "cried", "tears", "भावुक", "emotional", "वायरल", "viral",
    "तस्वीर", "फोटो", "photo", "लुक", "look", "दिखीं", "दिखे",
    "नज़र आई", "नज़र आए", "शॉक", "shocked", "हैरान",
)


def _has_quantity_number(text):
    """A real quantity: number + unit, or a 3+ digit non-year figure."""
    for m in _NUMBER_RE.finditer(text):
        window = text[max(0, m.start() - 20): m.end() + 20].lower()
        if any(u in window for u in _NUMBER_UNITS):
            return True
        digits = m.group(0).translate(_DEVA_DIGITS).replace(".", "").replace(",", "")
        if len(digits) >= 3:
            try:
                val = int(digits)
            except ValueError:
                continue
            if not 1900 <= val <= 2100:  # a bare year is not a quantity
                return True
    return False


def substance_score(item):
    """Substance of a story, 0-6, with reasons.

    Returns (score, reasons). 2 points per category present:
    numbers, concrete event, verifiable achievement. Score 0 means
    pure emotional/viral gossip with no news substance — REJECT.
    """
    text = " ".join([
        item.get("title", "") or "",
        item.get("description", "") or "",
        item.get("article_text", "") or "",
    ]).lower()
    reasons = []
    score = 0
    if _has_quantity_number(text):
        score += SUBSTANCE_POINTS_PER_CATEGORY
        reasons.append("numbers: collections/runs/records figure present")
    if any(kw in text for kw in _EVENT_KEYWORDS):
        score += SUBSTANCE_POINTS_PER_CATEGORY
        reasons.append("concrete event: release/match/award/announcement")
    if any(kw in text for kw in _ACHIEVEMENT_KEYWORDS):
        score += SUBSTANCE_POINTS_PER_CATEGORY
        reasons.append("verifiable achievement: record/milestone/championship")
    if score == 0:
        if any(m in text for m in _EMOTION_MARKERS):
            reasons.append("emotional/viral only — no numbers, event or "
                           "achievement behind it")
        else:
            reasons.append("no numbers, no concrete event, no achievement")
    return score, reasons


def has_substance(item):
    """True when a story has at least one substance category."""
    score, _ = substance_score(item)
    return score >= SUBSTANCE_MIN_PASS


# --- concrete fact: is there anything real to report? ------------------
# Dec 11: a "how to watch" preview (IND W vs SA W Test, no result yet)
# and a zero-fact filler story ("साउथ अफ्रीका ने किया सूपड़ा साफ...
# चर्चा में है, अलग-अलग राय...") both became videos. Substance alone
# does not catch them: "मैच" matches an event keyword and "7 साल बाद"
# looks like a number. A story is usable ONLY with a concrete fact:
# a scoreline/result, a record, a dated event, or an announcement.
# A bare time-gap number ("7 साल बाद") or "charcha mein hai /
# alag-alag rai" filler does NOT count.
_SCORELINE_RE = re.compile(r"\d{1,3}\s*[-–—]\s*\d{1,3}")
_RESULT_VERBS = (
    "हराया", "जीता", "जीती", "जीत", "won", "beat", "defeated",
    "हारा", "हारी", "lost", "चैंपियन", "champion",
)
_PREVIEW_MARKERS = (
    "how to watch", "start time", "venue and how to watch",
    "where to watch", "live streaming", "कैसे देखें", "कब शुरू होगा",
    "कहाँ देखें", "कहां देखें", "कैसे देख सकते हैं",
)


def has_concrete_fact(text):
    """True when the text carries at least one concrete fact: a
    scoreline/result, a quantity number, a record/achievement, or a
    concrete event keyword. A bare time-gap ("7 साल बाद") or filler
    ("चर्चा में है", "अलग-अलग राय") does not count."""
    t = (text or "").lower()
    if _SCORELINE_RE.search(t):
        return True
    if _has_quantity_number(t):
        return True
    if any(kw in t for kw in _ACHIEVEMENT_KEYWORDS):
        return True
    if any(kw in t for kw in _EVENT_KEYWORDS):
        return True
    return False


def is_preview_no_result(item):
    """True for a preview / how-to-watch article with no result yet:
    the title/body is about when/where/how to watch, and nothing in
    it reports a scoreline or a result. Such a story has nothing to
    tell the viewer — it must fall through to the evergreen fallback,
    never become a video."""
    text = " ".join([
        item.get("title", "") or "",
        item.get("description", "") or "",
        item.get("article_text", "") or "",
    ]).lower()
    if not any(m in text for m in _PREVIEW_MARKERS):
        return False
    if _SCORELINE_RE.search(text):
        return False
    if any(v in text for v in _RESULT_VERBS):
        return False
    return True
SOURCE_SUFFIX_SEPS = (" - ", " | ", " – ", " — ", " : ")

MAX_AGE_HOURS = 24


def load_verification_config(path="config/topics.yaml"):
    """Read the `verification:` section; fall back to defaults."""
    cfg = {"trusted_sources": list(DEFAULT_TRUSTED),
           "weights": dict(DEFAULT_WEIGHTS),
           "topic_weights": dict(DEFAULT_TOPIC_WEIGHTS)}
    if yaml is None:
        return cfg
    try:
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except (OSError, ValueError):
        return cfg
    ver = raw.get("verification") or {}
    if ver.get("trusted_sources"):
        cfg["trusted_sources"] = [str(s).lower() for s in ver["trusted_sources"]]
    if ver.get("weights"):
        cfg["weights"].update({k: int(v) for k, v in ver["weights"].items()})
    if ver.get("topic_weights"):
        cfg["topic_weights"].update({k: int(v) for k, v in ver["topic_weights"].items()})
    return cfg


def normalize_title(title):
    """Lowercase, strip source suffix, strip punctuation, collapse spaces.

    "IPL में बड़ा उलटफेर - Amar Ujala" and
    "IPL में बड़ा उलटफेर | ABP News" normalise to the same story.
    """
    t = (title or "").strip()
    for sep in SOURCE_SUFFIX_SEPS:
        if sep in t:
            head, _, tail = t.rpartition(sep)
            # A trailing segment is a source suffix when it is short.
            if head.strip() and len(tail.strip()) <= 40:
                t = head.strip()
                break
    t = t.lower()
    t = re.sub(r"[^\w\s]", " ", t, flags=re.UNICODE)
    return re.sub(r"\s+", " ", t).strip()


def _norm_source(source):
    return re.sub(r"\s+", " ", (source or "").strip().lower())


def source_tier(source, trusted):
    """'trusted' | 'medium' | 'low' for a source name."""
    s = _norm_source(source)
    if not s:
        return "low"
    if any(h in s for h in LOW_SOURCE_HINTS):
        return "low"
    if any(t in s for t in trusted):
        return "trusted"
    return "medium"


def detect_sensitive(title):
    t = (title or "").lower()
    return any(p in t for p in SENSITIVE_PATTERNS)


def _is_fake_pattern(title):
    t = (title or "").lower()
    return any(p in t for p in FAKE_PATTERNS)


def _has_evidence(item):
    if item.get("has_original_statement") or item.get("original_source"):
        return True
    if item.get("evidence_urls"):
        return True
    text = f"{item.get('title', '')} {item.get('url', '')}".lower()
    return any(h in text for h in EVIDENCE_HINTS)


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


def score_breakdown(item, confirmation_count, age_hours, cfg):
    """Return the 0-100 score split by component (weights from config)."""
    w = cfg["weights"]
    tier = source_tier(item.get("source", ""), cfg["trusted_sources"])
    evidence = _has_evidence(item)

    # Verification (35): tier + corroboration + original evidence.
    tier_pts = {"trusted": 20, "medium": 12, "low": 4}[tier]
    corr_pts = min(max(confirmation_count - 1, 0), 3) * 4
    ev_pts = 3 if evidence else 0
    verification = min(w["verification"], tier_pts + corr_pts + ev_pts)

    # Trending (25): how many independent sources carry the same story.
    # Popularity only — never proof of truth.
    trending = min(w["trending"], 4 + max(confirmation_count - 1, 0) * 7)

    # Freshness (15): newer is better; >24h is rejected elsewhere.
    if age_hours is None:
        freshness = 7
    elif age_hours <= 2:
        freshness = 15
    elif age_hours <= 6:
        freshness = 12
    elif age_hours <= 12:
        freshness = 9
    elif age_hours <= 24:
        freshness = 5
    else:
        freshness = 0

    # Audience interest (15): topic weight for this channel's audience.
    topic = (item.get("topic") or "celebrity").lower()
    audience = min(w["audience"],
                   cfg["topic_weights"].get(topic, 10))

    # Video potential (10): a headline of usable length makes a video.
    title_len = len((item.get("title") or "").strip())
    video = 10 if 15 <= title_len <= 140 else 6

    total = verification + trending + freshness + audience + video
    return {"verification": verification, "trending": trending,
            "freshness": freshness, "audience": audience, "video": video,
            "total": min(100, total)}


def verify_items(items, cfg=None, now=None):
    """Deduplicate + score + status every item.

    Returns (verified_items, summary). verified_items keeps every unique
    story (duplicates are merged into it); summary counts the statuses.
    """
    cfg = cfg or load_verification_config()
    now = now or datetime.now(timezone.utc)
    trusted = cfg["trusted_sources"]

    # --- dedup: same normalised story from many sites = one story ------
    groups = {}
    order = []
    duplicates_removed = 0
    for item in items or []:
        key = normalize_title(item.get("title", ""))
        if not key:
            continue
        if key in groups:
            groups[key].append(item)
            duplicates_removed += 1
        else:
            groups[key] = [item]
            order.append(key)

    verified = []
    for key in order:
        group = groups[key]
        # Representative: best source tier, then newest.
        tier_rank = {"trusted": 0, "medium": 1, "low": 2}
        def _rep_key(i):
            age = _age_hours(i, now)
            return (tier_rank[source_tier(i.get("source", ""), trusted)],
                    age if age is not None else 1e9)
        rep = sorted(group, key=_rep_key)[0]
        sources = []
        urls = []
        for i in group:
            s = _norm_source(i.get("source", ""))
            if s and s not in sources:
                sources.append(s)
            if i.get("url") and i["url"] not in urls:
                urls.append(i["url"])
        confirmation_count = len(sources) or 1
        age = _age_hours(rep, now)
        sensitive = detect_sensitive(rep.get("title", ""))
        evidence = _has_evidence(rep) or any(_has_evidence(i) for i in group)
        breakdown = score_breakdown(
            {**rep, "has_original_statement": evidence},
            confirmation_count, age, cfg)
        score = breakdown["total"]
        tier = source_tier(rep.get("source", ""), trusted)
        has_trusted = any(
            source_tier(i.get("source", ""), trusted) == "trusted"
            for i in group)
        # Substance: gossip with no numbers/event/achievement is not
        # news, however viral. Checked AFTER the sensitive gate, so the
        # sensitive hard gate keeps its own status/reason.
        sub_score, sub_reasons = substance_score(
            {**rep, "description": " ".join(
                (i.get("description", "") or "") for i in group)})

        # --- status (sensitive gate first) ------------------------------
        if age is not None and age > MAX_AGE_HOURS:
            status, reason = "REJECTED", "outdated: older than 24h"
        elif _is_fake_pattern(rep.get("title", "")) and not evidence:
            status, reason = "REJECTED", "fake/death-hoax pattern, no evidence"
        elif sensitive and not (
                confirmation_count >= 2 and (has_trusted or evidence)
                and score >= 70):
            # Sensitive + no strong evidence: never auto-publish as
            # fact, and never hedge it either (Dec 11) — REJECTED.
            status, reason = ("REJECTED",
                              "sensitive topic without full confirmation")
        elif is_preview_no_result(
                {**rep, "description": " ".join(
                    (i.get("description", "") or "") for i in group),
                 "article_text": rep.get("article_text", "") or ""}):
            # A preview / how-to-watch piece with no result yet has
            # nothing to tell the viewer (Dec 11: IND W vs SA W Test
            # preview became a video of scraped boilerplate). Checked
            # before substance: a preview has no substance anyway, and
            # the preview reason is the informative one.
            status, reason = ("REJECTED",
                              "preview/how-to-watch, no result yet")
        elif sub_score < SUBSTANCE_MIN_PASS:
            # No substance even if trending: emotional/viral gossip is
            # never a video. Quality over quantity — fewer videos, all
            # complete and substantive.
            status, reason = ("REJECTED",
                              "no substance: " + "; ".join(sub_reasons))
        elif (score >= 70 and confirmation_count >= 2) or \
                (tier == "trusted" and evidence and score >= 50):
            status, reason = "VERIFIED", "corroborated / trusted + evidence"
        elif score >= 50:
            # Credible but not fully confirmed: REJECTED, never hedged
            # into a video (Dec 11). Verify once; if it checks out it
            # is VERIFIED above.
            status, reason = ("REJECTED",
                              "not fully confirmed — verify once or reject, "
                              "never hedge")
        else:
            status, reason = "UNVERIFIED", "weak / social-only / anonymous source"

        verified.append({
            **rep,
            "title": rep.get("title", ""),
            "url": rep.get("url", ""),
            "published_at": rep.get("published_at", ""),
            "source": rep.get("source", ""),
            "original_source": rep.get("original_source")
                             or (sources[0] if sources else ""),
            "sources": sources,
            "evidence_urls": urls,
            "confirmation_count": confirmation_count,
            "score": score,
            "score_breakdown": breakdown,
            "substance_score": sub_score,
            "substance_reasons": sub_reasons,
            "status": status,
            "status_reason": reason,
            "sensitive": sensitive,
            "held_for_review": False,
            "usable": status == "VERIFIED",
            "verification": {
                "source": rep.get("source", ""),
                "original_source": rep.get("original_source")
                                 or (sources[0] if sources else ""),
                "date": rep.get("published_at", ""),
                "confirmation_count": confirmation_count,
                "evidence_urls": urls,
                "status": status,
                "score_breakdown": breakdown,
                "sensitive": sensitive,
            },
        })

    counts = {"VERIFIED": 0, "DEVELOPING": 0, "UNVERIFIED": 0, "REJECTED": 0}
    for v in verified:
        counts[v["status"]] += 1
    summary = {
        "total_collected": len(items or []),
        "unique_stories": len(verified),
        "duplicates_removed": duplicates_removed,
        "verified": counts["VERIFIED"],
        "developing": counts["DEVELOPING"],
        "unverified": counts["UNVERIFIED"],
        "rejected": counts["REJECTED"],
        "usable": sum(1 for v in verified if v["usable"]),
    }
    return verified, summary


def select_top(verified, limit=3):
    """Top VERIFIED stories, by score.

    Never pads with UNVERIFIED / REJECTED stories — returns 1-2 (or
    0) when that is all that passed. DEVELOPING is never usable
    (Dec 11): an unconfirmed story is rejected, never hedged.
    """
    usable = [v for v in verified if v.get("usable")]
    usable.sort(key=lambda v: -v["score"])
    seen, selected = set(), []
    for v in usable:
        key = normalize_title(v.get("title", ""))
        if key in seen:
            continue
        seen.add(key)
        selected.append(v)
        if len(selected) >= limit:
            break
    return selected


def build_report(verified, selected, summary, now):
    date = now.strftime("%Y-%m-%d")
    lines = [
        "# Celebrity News Daily Report",
        "",
        f"Date: {date} • Research started: 04:00 AM IST",
        f"Research time: {now.strftime('%Y-%m-%d %H:%M IST')}",
        "",
        "## Research Summary",
        "",
        f"- Total stories collected: {summary['total_collected']}",
        f"- Duplicate stories removed: {summary['duplicates_removed']}",
        f"- Unique stories: {summary['unique_stories']}",
        f"- Verified stories: {summary['verified']}",
        f"- Developing stories: {summary['developing']}",
        f"- Unverified stories: {summary['unverified']}",
        f"- Rejected stories: {summary['rejected']}",
        f"- Usable for video: {summary['usable']}",
        "",
        "## Top Stories Selected",
        "",
    ]
    if selected:
        for i, v in enumerate(selected, 1):
            lines.append(
                f"{i}. {v['title']} — Verification: {v['status']} — "
                f"Score: {v['score']} — {v['status_reason']} "
                f"(sources: {v['confirmation_count']}, "
                f"source: {v['source']}, date: {v['published_at']})")
    else:
        lines.append("No usable story passed verification — no video today.")
    lines += ["", "## Video Production Status", ""]
    for i, v in enumerate(selected, 1):
        lines.append(f"- Video {i}: Ready for production "
                     f"({v['status']}, score {v['score']})")
    if not selected:
        lines.append("- No video queued.")
    lines.append("")
    lines.append("Note: trending is popularity only, not proof of truth. "
                "A story that is not fully confirmed is REJECTED — never "
                "hedged into a video.")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Verify fetched news (balanced).")
    ap.add_argument("--news", default="output/news.json")
    ap.add_argument("--out", default="output/verified_news.json")
    ap.add_argument("--report-json", default="output/report.json")
    ap.add_argument("--report-md", default="output/report.md")
    ap.add_argument("--config", default="config/topics.yaml")
    ap.add_argument("--now", default="",
                    help="ISO timestamp to use as 'now' (tests only).")
    ap.add_argument("--limit", type=int, default=3)
    a = ap.parse_args()

    cfg = load_verification_config(a.config)
    with open(a.news, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("items", []) if isinstance(data, dict) else data
    now = (datetime.fromisoformat(a.now.replace("Z", "+00:00"))
           if a.now else datetime.now(timezone.utc))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    verified, summary = verify_items(items, cfg, now)
    selected = select_top(verified, limit=a.limit)
    report_md = build_report(verified, selected, summary, now)

    out = {"generated_at": now.isoformat(),
           "research_started": "04:00 AM IST",
           "summary": summary,
           "selected": selected,
           "items": verified}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    report = {"date": now.strftime("%Y-%m-%d"),
              "research_started": "04:00 AM IST",
              **summary,
              "selected": [
                  {"title": v["title"], "status": v["status"],
                   "score": v["score"], "reason": v["status_reason"],
                   "source": v["source"], "url": v["url"],
                   "published_at": v["published_at"]}
                  for v in selected],
              "video_production_status": "pending"}
    with open(a.report_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with open(a.report_md, "w", encoding="utf-8") as f:
        f.write(report_md)
    print(f"Verified {summary['unique_stories']} unique stories "
          f"({summary['duplicates_removed']} duplicates removed): "
          f"{summary['verified']} verified, {summary['developing']} "
          f"developing, {summary['unverified']} unverified, "
          f"{summary['rejected']} rejected — "
          f"{len(selected)} selected for video")
    for v in selected:
        print(f"  [{v['status']}] {v['score']} {v['title']}")
    if not selected:
        print("WARNING: no usable story — no video will be made this run",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
