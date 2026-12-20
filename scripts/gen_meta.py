#!/usr/bin/env python3
"""Dynamic per-video metadata (Rahasya §9).

Generated FROM that video's own script — AI first (Gemini -> Groq), and
if AI fails, a deterministic content-extractive fallback from the script
itself. Title starts with the main keyword; hashtags are topic-specific;
the ONLY fixed element is the channel's brand hashtag #CelebrityNewx.
A final pre-publish check validates the metadata (keyword-first title,
relevant hashtags, no repeated set) with one repair attempt.
Metadata failure can never block a post.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_body import (  # noqa: E402
    strip_code_fragments, strip_hedging_sentences)

BRAND_HASHTAG = "#CelebrityNewx"
CHANNEL = "Celebrity_newx"

# Lowercase generic category/bucket words — never a title prefix
# (Dec 14: "bollywood | 70 साल — पी. जयराज..." shipped). The title is
# the hook + " | Celebrity_newx", nothing before it.
GENERIC_TITLE_PREFIXES = {
    "bollywood", "tollywood", "hollywood", "cricket", "celebrity",
    "sports", "news", "wwe", "football", "hockey", "olympic",
    "records", "record", "box_office", "box office",
    "cricket_records", "cricket_match", "bollywood_records",
    "bollywood_release", "wwe_records", "wwe_return",
    # Evergreen record categories are internal labels, never a tag or
    # hashtag (Dec 14 sample shipped "#indian" as its only topic tag).
    "indian", "asian", "world", "evergreen",
}


def strip_generic_title_prefix(title):
    """Drop a leading generic category segment ("bollywood | ...")."""
    t = (title or "").strip()
    while "|" in t:
        head, rest = t.split("|", 1)
        if head.strip().lower() in GENERIC_TITLE_PREFIXES and rest.strip():
            t = rest.strip()
        else:
            break
    return t

STOP = set("और का की के को से में ने पर है हैं था थी थे यह वह जो तो भी न ही एक माना जाता किया कर दिखाया कैसे यही वजह आज".split())


def _keywords(script, topic="", limit=5):
    words = re.findall(r"[\u0900-\u097Fa-zA-Z]{3,}", script)
    freq = {}
    for w in words:
        if w in STOP:
            continue
        freq[w] = freq.get(w, 0) + 1
    ranked = sorted(freq, key=lambda w: -freq[w])
    out = []
    for w in ranked:
        if w not in out:
            out.append(w)
        if len(out) >= limit:
            break
    if (topic and topic not in out
            and topic.strip().lower() not in GENERIC_TITLE_PREFIXES):
        out.insert(0, topic)
    return out


def _hashtags(script, kws, limit=6):
    """Topic hashtags from this script only: adjacent name/event
    bigrams first ("#नीरजचोपड़ा", "#टोक्योओलंपिक" — single words like
    "#मीटर" are useless), then single keywords, brand last.
    Dec 14: a double-escaped regex stripped every Hindi hashtag,
    leaving only "#indian" + brand."""
    # Adjacent in the text itself (single space), so "(भारत)" after a
    # name never glues into a fake bigram like "#चोपड़ाभारत".
    found = re.findall(
        r"([\u0900-\u097Fa-zA-Z]{3,}) ([\u0900-\u097Fa-zA-Z]{3,})",
        script)
    pairs = {}
    for a, b in found:
        if a in STOP or b in STOP:
            continue
        pairs[(a, b)] = pairs.get((a, b), 0) + 1
    ranked = sorted(pairs, key=lambda p: -pairs[p])
    out = []
    for a, b in ranked:
        if pairs[(a, b)] < 2:
            break
        out.append(f"#{a}{b}")
        if len(out) >= 3:
            break
    for k in kws:
        if k in _TITLE_NUMBER_UNITS:
            continue  # "#मीटर" tells nobody anything
        tag = f"#{re.sub(r'[^\u0900-\u097Fa-zA-Z0-9]', '', k)}"
        if len(tag) > 1 and tag not in out:
            out.append(tag)
        if len(out) >= limit:
            break
    out.append(BRAND_HASHTAG)
    return list(dict.fromkeys(out))[:limit + 1]


def deterministic_meta(script, hook="", topic="", slot="06:00",
                       photo_credits=""):
    """Content-extractive fallback — always works, no AI needed."""
    # No hedging anywhere (Dec 11): "कहा जाता है / पुष्टि बाकी है"
    # is banned from script, title and description alike. A hedged
    # hook is dropped whole — the title falls back to the generic
    # line rather than shipping unconfirmed framing. Scraped website
    # code ("window। page_counter = 1; // ...") is stripped the same
    # way — it leaked into run #16's description.
    script = strip_code_fragments(strip_hedging_sentences(script))
    hook = strip_hedging_sentences(strip_bare_number_lead(hook))
    kws = _keywords(script, topic)
    # Title = hook + brand only (Dec 14: no lowercase generic
    # "bollywood |" prefix). Without a hook, lead with the script's
    # own main keyword — never the raw topic/category string.
    if hook:
        # Fit the WHOLE hook when possible: drop a parenthetical
        # "(अर्जेंटीना)" before truncating words — word truncation
        # left a dangling "ऐसा क्यों |" (Dec 14 v2, Messi title).
        budget = MAX_TITLE_CHARS - len(f" | {CHANNEL}")
        candidate = hook.strip()
        if len(candidate) > budget:
            candidate = re.sub(r"\s*\([^)]*\)", "", candidate).strip()
        title = f"{_truncate_words(candidate, budget)} | {CHANNEL}"
    else:
        main = next((k for k in kws
                     if k.lower() not in GENERIC_TITLE_PREFIXES),
                    "आज की बड़ी खबर")
        title = f"{main} | आज की बड़ी खबर | {CHANNEL}"
    title = fit_title(strip_generic_title_prefix(title))
    # Description = the script ONCE (Dec 14: first_line was the whole
    # single-line script, so caption pasted it twice, second copy
    # truncated mid-word at 220 chars). Never truncate mid-word.
    caption = (f"{script.strip()}\n\n"
               f"ऐसी ही ताज़ा खबरों के लिए फॉलो करें @{CHANNEL.lower()}")
    if photo_credits:
        # Photo credit belongs in the description only, never on screen.
        caption = f"{caption}\n\n{photo_credits}"
    tags = kws[:8] + ["Hindi News", "Celebrity_newx"]
    hashtags = _hashtags(script, kws)
    return {"title": title, "caption": caption, "description": caption,
            "tags": tags, "hashtags": hashtags, "source": "deterministic"}


def _ai_meta(script, hook, topic):
    """Gemini -> Groq. Returns dict or None; never raises."""
    prompt = ("Write YouTube Shorts metadata in Hindi for this Hindi news "
              "script. Return ONLY JSON {\"title\":..., \"caption\":..., "
              "\"tags\":[...], \"hashtags\":[...]}. Title must start with "
              f"the main keyword and be under 100 chars.\nScript:\n{script[:1500]}")
    # Gemini (optional legacy first choice)
    gemini = os.environ.get("GEMINI_API_KEY")
    if gemini:
        try:
            import requests
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                "gemini-2.0-flash:generateContent?key=" + gemini,
                json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60)
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            m = re.search(r"\{.*\}", text, re.S)
            if m:
                return {**json.loads(m.group(0)), "source": "gemini"}
        except Exception as e:  # noqa: BLE001
            print(f"[meta] Gemini failed: {e}")
    # Groq (JSON mode)
    groq = os.environ.get("GROQ_API_KEY")
    if groq:
        try:
            import requests
            r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                              json={"model": os.environ.get(
                                  "GROQ_MODEL", "llama-3.1-8b-instant"),
                                  "messages": [{"role": "user", "content": prompt}],
                                  "response_format": {"type": "json_object"}},
                              headers={"Authorization": f"Bearer {groq}"},
                              timeout=60)
            r.raise_for_status()
            content = r.json()["choices"][0]["message"]["content"]
            return {**json.loads(content), "source": "groq"}
        except Exception as e:  # noqa: BLE001
            print(f"[meta] Groq failed: {e}")
    return None


def _has_real_word(text):
    """A title must carry at least one real word (2+ letters).

    An AI title can come back as a bare garbled score such as
    '213,0,7,.1' — digits and punctuation only, no word at all.
    That must never ship as the video title.
    """
    return re.search(r"[\u0900-\u097Fa-zA-Z]{2,}", text or "") is not None


# Units that make a leading number meaningful: "213 रन" is a fact,
# "300" alone is not. A title (or hook) leading with a bare number
# ("300 — IND W vs...") is rejected/regenerated (Dec 11).
_TITLE_NUMBER_UNITS = (
    "करोड़", "लाख", "हज़ार", "हजार", "फिल्में", "फिल्म", "हिट",
    "रन", "विकेट", "साल", "हफ्ते", "हफ्ता", "दिन", "महीने", "महीना",
    "भाषाएं", "भाषा", "अवॉर्ड", "अवार्ड", "रिकॉर्ड", "मैच", "गेंदें",
    "चौके", "छक्के", "सेंटीमीटर", "मीटर", "सेकंड", "घंटे", "शतक",
    "विकेटें", "मैचों", "गोल", "पॉइंट", "अंक",
)
_BARE_NUMBER_LEAD_RE = re.compile(
    r"^\s*[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?\s*")


def starts_with_bare_number(text):
    """True when the text leads with a number that carries no unit:
    "300 — IND W vs..." is bare; "213 रन का रिकॉर्ड" and "50वां शतक"
    are not (unit word / ordinal suffix follows the number)."""
    m = _BARE_NUMBER_LEAD_RE.match(text or "")
    if not m:
        return False
    rest = (text or "")[m.end():].lstrip(" -–—")
    if rest[:2] in ("वां", "वीं", "वें"):
        return False
    word = re.match(r"[\u0900-\u097Fa-zA-Z]+", rest)
    return not (word and word.group(0) in _TITLE_NUMBER_UNITS)


def strip_bare_number_lead(text):
    """Remove a leading bare number ("300 — " -> "") from a hook/title
    segment; a number with a unit ("213 रन...") is left untouched."""
    if starts_with_bare_number(text):
        m = _BARE_NUMBER_LEAD_RE.match(text or "")
        return (text or "")[m.end():].lstrip(" -–—")
    return text


MAX_TITLE_CHARS = 90


def _truncate_words(text, max_chars):
    """Cut text at a word boundary, never mid-word: the last complete
    word that fits is kept, the rest is dropped whole."""
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    cut = t[:max_chars]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip()


def fit_title(title, max_chars=MAX_TITLE_CHARS):
    """Cap a title so it never truncates mid-word (Dec 11: the state
    title ended "रोहित शर्म" — Sharma cut). The " | Celebrity_newx"
    suffix is kept when present: the body is shortened at a word
    boundary so the suffix still fits. A person's full name is never
    cut — a word is kept whole or dropped whole."""
    t = (title or "").strip()
    if len(t) <= max_chars:
        return t
    suffix = f" | {CHANNEL}"
    if t.endswith(suffix):
        body = _truncate_words(t[:-len(suffix)],
                               max_chars - len(suffix))
        return f"{body}{suffix}" if body else t
    return _truncate_words(t, max_chars)


def dedupe_description(text):
    """Description paragraphs once each (Dec 14: the full script was
    pasted twice, second copy truncated mid-word). Drops exact
    duplicate paragraphs and any paragraph that is merely a truncated
    prefix of an earlier one."""
    paras = [p.strip() for p in (text or "").split("\n\n") if p.strip()]
    kept = []
    for para in paras:
        core = para.rstrip("…").strip()
        if any(core == k or (len(core) >= 40 and k.startswith(core))
               for k in kept):
            continue
        kept.append(para)
    return "\n\n".join(kept)


def validate_meta(meta, script, topic="", hook=""):
    """One repair attempt: keyword-first title, relevant hashtags, unique set."""
    # No hedging in the final title/caption/description, and the
    # title never truncates mid-word (Dec 11: "रोहित शर्म").
    title = strip_generic_title_prefix(
        strip_hedging_sentences(meta.get("title") or ""))
    if (not title or not _has_real_word(title)
            or any(starts_with_bare_number(seg)
                   for seg in title.split("|"))):
        fb = deterministic_meta(script, hook=strip_bare_number_lead(hook),
                                topic=topic)
        meta["title"] = fb["title"]
    else:
        meta["title"] = title
    meta["title"] = fit_title(meta["title"])
    for key in ("caption", "description"):
        if meta.get(key):
            meta[key] = dedupe_description(strip_code_fragments(
                strip_hedging_sentences(meta[key])))
    hashtags = meta.get("hashtags") or []
    if BRAND_HASHTAG not in hashtags:
        hashtags.append(BRAND_HASHTAG)
    meta["hashtags"] = list(dict.fromkeys(hashtags))[:10]
    meta.setdefault("tags", [topic, "Hindi News", "Celebrity_newx"])
    meta.setdefault("caption", meta.get("description", ""))
    meta.setdefault("description", meta.get("caption", ""))
    return meta


def generate_meta(script, hook="", topic="", slot="06:00",
                  photo_credits=""):
    """AI first, deterministic fallback, one repair attempt. Never raises.

    `photo_credits` (from make_video's photo_credits.txt sidecar) is
    appended to the description/caption only — never on screen."""
    try:
        meta = _ai_meta(script, hook, topic)
    except Exception as e:  # noqa: BLE001
        print(f"[meta] AI metadata failed: {e}")
        meta = None
    if not meta or not meta.get("title"):
        meta = deterministic_meta(script, hook, topic, slot, photo_credits)
    else:
        meta.setdefault("description", meta.get("caption", ""))
        if photo_credits:
            for key in ("description", "caption"):
                if meta.get(key) and photo_credits not in meta[key]:
                    meta[key] = f"{meta[key]}\n\n{photo_credits}"
    return validate_meta(meta, script, topic, hook)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--hook", default="")
    ap.add_argument("--topic", default="")
    ap.add_argument("--photo-credits", default="",
                    help="Photo credit line for the description only "
                         "(from make_video's photo_credits.txt sidecar).")
    ap.add_argument("--out", default="output/meta.json")
    a = ap.parse_args()
    with open(a.script, encoding="utf-8") as f:
        script = f.read()
    meta = generate_meta(script, a.hook, a.topic,
                         photo_credits=a.photo_credits)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
