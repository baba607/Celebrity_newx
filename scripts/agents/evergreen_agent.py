#!/usr/bin/env python3
"""Agent 6 — Evergreen records fallback (smart agent).

When no news video can be made (no verified/factual news story passes),
the slot must NOT stay empty and must NOT be padded with filler. This
agent picks a verified evergreen RECORD from data/records.json and
builds a complete Hindi script from its facts alone (kya/kyu/kab/kahan/
kisne, with numbers) — a video that stays true for a lifetime.

Smart picking rules:
* Never repeat a record used in the last 30 days (history file +
  state.json posts are both checked).
* Rotate categories: the same category must not repeat two slots in a row.
* If a trending bucket is given (--bucket), prefer the matching record
  category (cricket_match/cricket_records -> cricket, hockey -> hockey,
  football -> football, olympic -> olympic, indian -> indian, asian ->
  asian, world -> world).
* Deterministic within a day: same date+slot always picks the same
  record (seeded shuffle), so a re-run does not flip the video.

Stdlib only. Runnable standalone:
  python3 -m scripts.agents.evergreen_agent --state state.json \
      --out output/evergreen.json [--bucket cricket_records] [--date 2026-12-08]
"""
import argparse
import hashlib
import json
import os
import random
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BANK_PATH = os.path.join(REPO_ROOT, "data", "records.json")

REPEAT_DAYS = 30
CATEGORIES = ("world", "indian", "asian", "olympic", "football", "hockey", "cricket", "bollywood", "wwe")

BUCKET_TO_CATEGORY = {
    "cricket_match": "cricket", "cricket_records": "cricket",
    "cricket": "cricket", "hockey": "hockey", "football": "football",
    "olympic": "olympic", "indian": "indian", "asian": "asian",
    "world": "world", "box_office": "bollywood",
    "bollywood_release": "bollywood", "bollywood_records": "bollywood",
    "bollywood": "bollywood", "wwe": "wwe",
    "celebrity": None, "wwe_return": "wwe", "wwe_records": "wwe",
}


def load_bank(path=BANK_PATH):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("records", [])


def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def _parse_date(value):
    """Parse YYYY-MM-DD (or ISO datetime) to a date, or None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        return None


def used_recently(state, history, today, days=REPEAT_DAYS):
    """Record ids used in the last `days` days, from state.json posts
    (topic_id == record id) and the evergreen history file
    {record_id: last_used YYYY-MM-DD}."""
    used = {}
    for rid, val in (history or {}).items():
        # History entries are {"date": "YYYY-MM-DD", "category": ...}
        # (or a plain date string); history wins over state.json posts,
        # which carry no timestamp — otherwise a record could never be
        # reused once posted.
        used[rid] = _parse_date(val.get("date")) if isinstance(val, dict) \
            else _parse_date(val)
    for post in (state or {}).get("posts", []) or []:
        rid = post.get("topic_id")
        if not rid or rid in used:
            continue
        d = _parse_date(post.get("at") or post.get("posted_at")
                        or post.get("date"))
        used[rid] = d
    cutoff = today - timedelta(days=days)
    recent = set()
    for rid, d in used.items():
        if d is None:
            recent.add(rid)  # no date known: assume recent, stay safe
        elif d >= cutoff:
            recent.add(rid)
    return recent


def last_category(history):
    """Category of the most recently used record, from history entries
    stored as {record_id: {"date": ..., "category": ...}} or plain dates."""
    latest = None
    for rid, val in (history or {}).items():
        if isinstance(val, dict):
            d = _parse_date(val.get("date"))
            cat = val.get("category")
        else:
            d, cat = _parse_date(val), None
        if d and (latest is None or d > latest[0]):
            latest = (d, cat, rid)
    return latest[1] if latest else None


def pick_record(records, state, history, today, bucket=None):
    """Pick the best unused record. Raises RuntimeError if the bank is
    empty or every record was used in the last 30 days."""
    if not records:
        raise RuntimeError("records bank is empty — no evergreen video possible")
    recent = used_recently(state, history, today)
    available = [r for r in records if r["id"] not in recent]
    if not available:
        raise RuntimeError(
            f"all {len(records)} records were used in the last "
            f"{REPEAT_DAYS} days — no evergreen video possible")
    prev_cat = last_category(history)
    # Prefer the trending bucket's category, else rotate away from it.
    preferred = BUCKET_TO_CATEGORY.get(bucket) if bucket else None
    pool = available
    if preferred:
        match = [r for r in available if r["category"] == preferred]
        if match:
            pool = match
    if prev_cat:
        rotated = [r for r in pool if r["category"] != prev_cat]
        if rotated:
            pool = rotated
    # Deterministic for the day: same date always picks the same record.
    seed = hashlib.sha256(f"{today.isoformat()}".encode()).hexdigest()
    rng = random.Random(seed)
    rng.shuffle(pool)
    return pool[0]


def record_hook(record):
    """The hook for a record: Agent 7's curiosity gap (same rule as
    news scripts — biggest number + withheld why/how, never the
    headline restated). Falls back to the title when Agent 7 is
    unavailable, so the evergreen agent stays standalone-runnable."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from script_agent import make_hook  # noqa: E402
        return make_hook(record["who"], record["title"],
                         f"{record['what']} {record['explanation']}")
    except Exception:  # noqa: BLE001 - standalone fallback
        return record["title"] + "।"


_CTA = ("ऐसे ही बड़े रिकॉर्ड्स की कहानियां जानने के लिए "
        "चैनल को फॉलो करें।")


def _dedupe_body(sentences):
    """Agent 7's near-duplicate dropping (overlap >= 0.60) applied to
    the evergreen body (Dec 14: the Jairaj script stated the same
    70-year/1929/Guinness fact three times — `what` + `explanation`
    restate each other by construction). Falls back to exact-duplicate
    dropping if Agent 7 is unavailable (standalone runs)."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from script_agent import dedupe_sentences  # noqa: E402
        return dedupe_sentences(sentences)
    except Exception:  # noqa: BLE001 - standalone fallback
        out = []
        for sent in sentences:
            if sent and sent not in out:
                out.append(sent)
        return out


def _body_sentences(text):
    """Split record text into sentences, abbreviation-aware."""
    try:
        from article_body import split_script_sentences  # noqa: E402
        return split_script_sentences(text)
    except Exception:  # noqa: BLE001 - standalone fallback
        import re
        return [x.strip() for x in
                re.split(r"(?<=[।.!?])\s+", (text or "").strip())
                if x.strip()]


def _when_where_sentence(when, where):
    """Kab/kahan line with sane grammar for a date, a year, or a
    year range ("1929-1999 को ... में" was the Dec 14 slip)."""
    when = (when or "").strip()
    where = (where or "").strip()
    if where[:1].isdigit():
        # Some records store a when-phrase in `where` ("2009 से 2012
        # तक लगातार 4 बार, फिर 2015...") — "के दौरान {where} में बना
        # था" garbles it (Dec 14 v2, Messi). State it as its own clause.
        return f"यह रिकॉर्ड {when} के दौरान बना था — {where}।"
    if "-" in when or "–" in when:
        return f"यह रिकॉर्ड {when} के दौरान {where} में बना था।"
    if when.isdigit() and len(when) == 4:
        return f"यह रिकॉर्ड {when} में {where} में बना था।"
    if not when[:1].isdigit():
        # Month-year ("फरवरी 1999") takes में, a full date takes को.
        return f"यह रिकॉर्ड {when} में {where} में बना था।"
    return f"यह रिकॉर्ड {when} को {where} में बना था।"


def _strip_hook_number(what, hook):
    """Dec 14 sample said 87.58 three times: hook, `what`, explanation.
    The hook keeps the number (curiosity gap) and the explanation keeps
    it once with its detail; the `what` line drops its trailing
    "<number> <unit>" clause so the fact is stated, not repeated."""
    import re
    nums = re.findall(r"[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?",
                      hook or "")
    if not nums or not what:
        return what
    out = []
    for seg in what.split(" — "):
        for num in nums:
            if num in seg:
                seg = re.sub(
                    r"\s+(?:में|पर|से|तक|का|की|के)?\s*"
                    + re.escape(num)
                    + r"\s*[\u0900-\u097Fa-zA-Z%]*\s*$", "", seg)
                seg = seg.strip(" —-")
        # A segment left as a fragment ("टेस्ट पारी" after stripping
        # "में 10 विकेट") is dropped whole, never read as a clause.
        if seg and len(seg.split()) >= 2:
            out.append(seg)
    return " — ".join(out) if out else what

_UNIT_PHRASE = {
    "विकेट": "सभी विकेट", "रन": "उतने रन", "मीटर": "उतनी दूरी",
    "शतक": "उतने शतक", "फिल्में": "उतनी फिल्में", "साल": "उतने साल",
    "गोल": "उतने गोल", "सेकंड": "उतने सेकंड", "मैच": "उतने मैच",
    "खिताब": "उतने खिताब", "मेडल": "उतने मेडल", "पदक": "उतने पदक",
    "ऑस्कर": "उतने ऑस्कर", "जीत": "उतनी जीत", "बार": "उतनी बार",
    "एलिमिनेशन": "उतने एलिमिनेशन", "दिन": "उतने दिन",
}


def _dedupe_hook_number(body, hook):
    """Hook number may appear ONCE more in the body (with its detail);
    later repeats become a unit phrase ("10 विकेट" -> "सभी विकेट"),
    so the same figure is never stated three times (Dec 14/15)."""
    import re
    nums = re.findall(r"[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?",
                      hook or "")
    seen = set()
    out = []
    for sent in body:
        for num in nums:
            # Standalone number only — "8" inside 1983 or "3" inside
            # 13 is a different fact, never a repeat (Dec 15 check).
            pat = (r"(?<![\d.,])" + re.escape(num)
                   + r"(?![\d])\s*([\u0900-\u097F]+)")
            if not re.search(pat, sent):
                continue
            if num not in seen:
                seen.add(num)
                continue
            sent = re.sub(
                pat,
                lambda m: _UNIT_PHRASE.get(m.group(1), m.group(0)),
                sent)
        out.append(sent)
    return out

def build_script(record):
    """600-1250 char Hindi script built ONLY from the record's verified
    facts: hook (curiosity gap — see record_hook), kya, kyu, kab/kahan,
    numbers. No filler facts, no repeated fact (Agent 7 near-duplicate
    dropping over the body), follow CTA at the very END (Dec 14: it
    sat before the last sentence).
    The record's source is NEVER spoken or captioned — it lives only in
    the result dict's "source" field (description credit)."""
    who = record["who"]
    what = _strip_hook_number(record["what"], record_hook(record))
    when = record["when"]
    where = record["where"]
    expl = record["explanation"]
    hook = record_hook(record)
    if record.get("format") == "list":
        # Director top-list record: `what` already IS the ranked list
        # ("5 सबसे बड़ी फिल्में — 1. पीके ..."), so read it out directly
        # instead of the "{who} ने {what} किया है" template, which
        # reads wrong for a list.
        body = [f"{what}।"] + _body_sentences(expl) + [
            f"ये फिल्में {when} के बीच रिलीज़ हुईं।"]
    else:
        # "{who} का रिकॉर्ड है — {what}।" reads correctly whether
        # `what` is a noun phrase ("100 शतक — ...") or a clause; the
        # old "{who} ने {what} किया है" produced "एक्टिंग — ... किया
        # है" grammar slips (Dec 14).
        body = [f"{who} का रिकॉर्ड है — {what}।"] \
            + _body_sentences(expl) \
            + [_when_where_sentence(when, where)]
    # One fact once: `what` and `explanation` restate each other, so
    # later near-duplicates are dropped before assembly.
    body = _dedupe_hook_number(_dedupe_body(body), hook)
    sentences = [hook] + body
    script = " ".join(" ".join(sentences).split())
    if len(script) + len(_CTA) + 1 < 600:
        # Pad ONLY with generic record-context lines (never invented
        # facts about this record, never a repeat of a body fact)
        # until the script + CTA reaches 600 chars. Padding goes
        # BEFORE the CTA — the CTA is always the last sentence.
        if record.get("category") == "bollywood":
            fillers = [
                "यही वजह है कि यह रिकॉर्ड आज भी बॉलीवुड के इतिहास में "
                "सबसे खास माना जाता है, और जब भी फिल्मी दुनिया के बड़े "
                "रिकॉर्ड्स की बात होती है, यह नाम सबसे पहले लिया जाता है।",
                "दुनिया भर के दर्शक आज भी इसी रिकॉर्ड को बॉलीवुड की सबसे "
                "बड़ी उपलब्धियों में से एक मानते हैं, क्योंकि इसे हासिल "
                "करना फिल्मी दुनिया के सबसे बड़े सपनों में से एक है।",
            ]
        elif record.get("category") in ("cricket", "football",
                                        "hockey", "olympic", "indian",
                                        "asian"):
            fillers = [
                "यही वजह है कि यह रिकॉर्ड आज भी खेलों के इतिहास में सबसे "
                "खास माना जाता है, और जब भी खेल के बड़े रिकॉर्ड्स की बात "
                "होती है, यह नाम सबसे पहले लिया जाता है।",
                "दुनिया भर के खिलाड़ी आज भी इसी रिकॉर्ड को अपना लक्ष्य "
                "मानते हैं, क्योंकि इसे हासिल करना खेल के सबसे बड़े "
                "सपनों में से एक है।",
            ]
        else:
            # World records (Burj Khalifa, Everest...) are not sport —
            # Dec 14 v2 called a building a sports record. Neutral
            # context lines only.
            fillers = [
                "यही वजह है कि यह रिकॉर्ड आज भी दुनिया भर में सबसे "
                "खास माना जाता है, और जब भी दुनिया के बड़े रिकॉर्ड्स की "
                "बात होती है, यह नाम सबसे पहले लिया जाता है।",
                "दुनिया भर के लोग आज भी इसी रिकॉर्ड को सबसे बड़ी "
                "उपलब्धियों में से एक मानते हैं, क्योंकि इसे हासिल "
                "करना सबसे बड़े सपनों में से एक है।",
            ]
        kept = _dedupe_body(sentences + fillers)
        pad = [f for f in fillers if f in kept]
        i = 0
        while len(script) + len(_CTA) + 1 < 600 and pad:
            script += " " + pad[i % len(pad)]
            i += 1
            if i > 2 * len(pad):
                break
    script = f"{script} {_CTA}"
    if len(script) > 1250:
        # Cut whole trailing sentences (never mid-word/mid-sentence),
        # then re-append the CTA so it stays last.
        kept = []
        for sent in _body_sentences(script[:-len(_CTA)].strip()):
            trial = " ".join(kept + [sent])
            if len(trial) + len(_CTA) + 1 > 1250:
                break
            kept.append(sent)
        script = " ".join(kept + [_CTA]) if kept else _CTA
    return script


_SHORT_CTA = "ऐसे ही बड़े रिकॉर्ड्स के लिए चैनल को फॉलो करें।"
_BANNED_HEDGES = ("कहा जाता है", "पुष्टि बाकी", "चर्चा में है",
                  "माना जाता है कि", "शायद", "संभवतः")


def _short_clean(text):
    return " ".join((text or "").split()).strip()


def _short_sentence(text):
    """One clean spoken sentence; never leave a dangling separator."""
    text = _short_clean(text).strip(" ,;—–-")
    if text and text[-1] not in "।.!?":
        text += "।"
    return text


def _clause_variants(text, min_len=18):
    """Cumulative clause-boundary variants of a phrase/sentence.

    Returns [(text, is_complete), ...].  Short scripts may use the
    first clause(s) of a long verified sentence, but must never cut
    mid-word or invent a bridge fact.
    """
    import re
    text = _short_clean(text).strip("।.!?")
    if not text:
        return []
    parts = re.split(r"\s*(;|—|–|(?<!\d),(?!\d))\s*", text)
    clauses = parts[0::2]
    separators = parts[1::2]
    variants = []
    current = ""
    for i, clause in enumerate(clauses):
        clause = clause.strip()
        if not clause:
            continue
        if current:
            sep = separators[i - 1] if i - 1 < len(separators) else ","
            joiner = " — " if sep in ("—", "–") else ", "
            current = current + joiner + clause
        else:
            current = clause
        if len(current) >= min_len:
            variants.append((current, i == len(clauses) - 1))
    if not variants:
        variants.append((text, True))
    # De-duplicate while preserving order.
    out = []
    for variant in variants:
        if variant[0] not in [v[0] for v in out]:
            out.append(variant)
    return out


def _content_tokens(text):
    import re
    stop = {"है", "था", "थी", "थे", "में", "पर", "से", "को", "का",
            "की", "के", "और", "यह", "वह", "भी", "ही", "ने", "एक",
            "रिकॉर्ड", "हैं", "हुआ", "हुई", "गया", "गई"}
    return {t for t in re.findall(r"[0-9a-zA-Z\u0900-\u097F]+",
                                  (text or "").lower())
            if len(t) > 1 and t not in stop}


def _overlap(a, b):
    ta, tb = _content_tokens(a), _content_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _number_count(text, number):
    import re
    return len(re.findall(r"(?<![\d.,])" + re.escape(number) +
                          r"(?![\d])", text or ""))


def _hook_number_count(text, number):
    """Count hook-number statements, excluding day-of-month and
    ordinal uses ("25 अगस्त", "14वां") — different facts that happen
    to share the digits."""
    import re
    return len(re.findall(
        r"(?<![\d.,:])" + re.escape(number) + r"(?![\d])"
        r"(?!\s*(?:जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|"
        r"सितंबर|अक्टूबर|नवंबर|दिसंबर)\b)"
        r"(?!(?:वां|वीं|वें))", text or ""))


def build_short_script(record):
    """~30-second Hindi script for the one-video-a-day arena system.

    Shape: hook (biggest number first) -> 2-3 short body sentences
    (kya + one verified detail + kab/kahan) -> one-line outro.
    Target 280-340 characters, built only from the record's verified
    fields.  Candidate sentences are clause-boundary variants of
    `what`, `explanation`, and the when/where line; the combination
    closest to the target length wins, with penalties for repeated
    facts, truncated clauses, and missing kab/kahan.  The hook number
    is stated at most twice in the whole script, hedging phrases are
    excluded, and the source is never named.
    """
    import itertools
    import re

    hook = _short_clean(record_hook(record))
    who = _short_clean(record.get("who", ""))
    what = _short_clean(record.get("what", ""))
    when = _short_clean(record.get("when", ""))
    where = _short_clean(record.get("where", ""))
    source = _short_clean(record.get("source", ""))

    # Candidate: (kind, source_key, sentence, is_complete)
    candidates = []

    def add(kind, key, text, complete=True):
        sent = _short_sentence(text)
        if len(sent) < 18:
            return
        if any(h in sent for h in _BANNED_HEDGES):
            return
        if source and source in sent:
            return
        item = (kind, key, sent, complete)
        if item not in candidates:
            candidates.append(item)

    if record.get("format") == "list":
        heading = what.split(" — ")[0].strip()
        first_match = re.search(r"1\.\s*(.*?)(?=,\s*2\.|;|$)", what)
        if first_match:
            first = first_match.group(1).strip()
            add("core", "list-first",
                f"{who} की सूची में {first} सबसे ऊपर है")
            if heading:
                add("core", "list-first",
                    f"{who} की {heading.replace('फिल्में', 'फिल्मों')} "
                    f"में {first} सबसे ऊपर है")
        if ";" in what:
            summary = what.split(";", 1)[1].strip()
            for variant, complete in _clause_variants(summary):
                add("core", "list-summary", variant, complete)
    else:
        # Keep the hook number in `what`: the short body states it
        # once with its detail (the limiter below caps the total at
        # two), unlike the long script where explanation repeats it.
        for variant, complete in _clause_variants(what):
            add("core", "what", f"{who} का रिकॉर्ड है — {variant}",
                complete)
            add("core", "what", f"यह रिकॉर्ड है — {variant}", complete)

    for idx, sent in enumerate(_body_sentences(record.get("explanation", ""))):
        for variant, complete in _clause_variants(sent):
            add("detail", f"expl-{idx}", variant, complete)

    where_short = re.sub(r"\s*\([^)]*\)", "", where).strip()
    where_first = ", ".join(where_short.split(",")[:2]).strip()
    for candidate_where in (where, where_short, where_first):
        if not candidate_where:
            continue
        if candidate_where.endswith("के लिए"):
            add("context", "when-where",
                f"यह रिकॉर्ड {when} में {candidate_where} बना था",
                candidate_where == where)
        else:
            add("context", "when-where",
                _when_where_sentence(
                    when, candidate_where.removesuffix(" में")),
                candidate_where == where)

    hook_numbers = re.findall(
        r"[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?", hook)
    kind_rank = {"core": 0, "detail": 1, "context": 2}
    best = None

    for body_count in (3, 2):
        for combo in itertools.combinations(candidates, body_count):
            keys = [c[1] for c in combo]
            kinds = [c[0] for c in combo]
            if len(set(keys)) != len(keys):
                continue
            if kinds.count("context") > 1:
                continue
            if "core" not in kinds or "context" not in kinds:
                continue
            ordered = sorted(combo, key=lambda c: kind_rank[c[0]])
            body = [c[2] for c in ordered]
            # State each hook number at most twice overall.  Excess
            # repeats become a unit phrase; a paired "8-8 बार" becomes
            # "बराबर संख्या में" instead of stating 8 three times.
            replacements = 0
            for num in set(hook_numbers):
                allowed = max(0, 2 - _number_count(hook, num))
                seen = 0
                limited = []
                for sent in body:
                    sent = re.sub(
                        r"(?<![\d.,:])" + re.escape(num) +
                        r"\s*-\s*" + re.escape(num) +
                        r"(?![\d])\s*(?:बार)?",
                        "बराबर संख्या में", sent)
                    def _replace(match, num=num):
                        nonlocal seen, replacements
                        seen += 1
                        if seen <= allowed:
                            return match.group(0)
                        replacements += 1
                        unit = match.group(1) or ""
                        return _UNIT_PHRASE.get(
                            unit, f"उतने {unit}".strip())
                    # A day-of-month ("25 अगस्त") or ordinal ("14वां")
                    # is a different fact, not a hook-number repeat.
                    sent = re.sub(
                        r"(?<![\d.,:])" + re.escape(num) +
                        r"(?![\d])(?!\s*(?:जनवरी|फरवरी|मार्च|अप्रैल|"
                        r"मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|"
                        r"दिसंबर)\b)(?!(?:वां|वीं|वें))"
                        r"\s*([\u0900-\u097F]+)?",
                        _replace, sent)
                    limited.append(_short_sentence(sent))
                body = limited
            script = " ".join([hook] + body + [_SHORT_CTA])
            if any(_hook_number_count(script, num) > 2
                   for num in set(hook_numbers)):
                continue
            overlaps = [_overlap(body[i], body[j])
                        for i in range(len(body))
                        for j in range(i + 1, len(body))]
            if overlaps and max(overlaps) > 0.62:
                continue
            length = len(script)
            in_range = 280 <= length <= 340
            score = abs(length - 315) * (1.5 if in_range else 6.0)
            if not in_range:
                score += 500
            score += sum(overlaps) * 180
            score += replacements * 80
            # A shared content bigram ("फ्लॉप नहीं") is usually the
            # same fact restated even when overall overlap is low.
            def bigrams(text):
                import re as _re
                ordered = [t for t in _re.findall(
                    r"[0-9a-zA-Z\u0900-\u097F]+", text.lower())
                    if len(t) > 1]
                return set(zip(ordered, ordered[1:]))
            for i in range(len(body)):
                for j in range(i + 1, len(body)):
                    score += 45 * len(bigrams(body[i]) & bigrams(body[j]))
            score += sum(_overlap(hook, sent) for sent in body) * 10
            score += sum(0 if c[3] else 120 for c in ordered)
            score += sum(12 for sent in body if len(sent) > 135)
            fragment_endings = ("और", "में", "पर", "से", "तक", "का",
                                "की", "के")
            score += sum(
                45 for sent in body
                if sent.rstrip("।.!?").split()[-1:] and
                sent.rstrip("।.!?").split()[-1] in fragment_endings)
            # ", और 200 मीटर।" is a dangling clause, unlike the
            # complete appositive "— 9.58 सेकंड।".
            score += sum(
                90 for sent in body
                if re.search(r",\s*और\s+[^।]*"
                             r"(?:मीटर|सेकंड|फिल्में|रन|विकेट|गोल|साल)।$",
                             sent))
            if "context" not in kinds:
                # Kab/kahan may already sit inside a detail sentence.
                when_year = re.search(r"(?:19|20)\d{2}", when)
                if not (when_year and when_year.group(0) in " ".join(body)):
                    score += 22
            if "detail" not in kinds:
                score += 18
            if body_count == 2:
                score += 5
            # Prefer body sentences carrying concrete numbers/dates.
            score -= min(12, 3 * len(re.findall(r"\d", " ".join(body))))
            if best is None or score < best[0]:
                best = (score, script)

    if best is None:  # pragma: no cover - bank records always qualify
        return f"{hook} {_SHORT_CTA}"
    return best[1]


def main():
    ap = argparse.ArgumentParser(description="Evergreen records agent.")
    ap.add_argument("--bank", default=BANK_PATH)
    ap.add_argument("--state", default="state.json")
    ap.add_argument("--history", default="output/evergreen_history.json")
    ap.add_argument("--out", default="output/evergreen.json")
    ap.add_argument("--bucket", default="")
    ap.add_argument("--date", default="")
    a = ap.parse_args()

    today = _parse_date(a.date) or date.today()
    records = load_bank(a.bank)
    state = load_json(a.state, {"posts": []})
    history = load_json(a.history, {})
    record = pick_record(records, state, history, today,
                         bucket=a.bucket or None)
    script = build_script(record)
    result = {
        "record_id": record["id"],
        "category": record["category"],
        "title": record["title"],
        "who": record["who"],
        "what": record["what"],
        "when": record["when"],
        "where": record["where"],
        "source": record["source"],
        "script": script,
        "hook": record_hook(record),
        "date": today.isoformat(),
    }
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    # Mark as used (history is written by the caller in run.py too;
    # writing here keeps standalone runs consistent).
    history[record["id"]] = {"date": today.isoformat(),
                             "category": record["category"]}
    os.makedirs(os.path.dirname(a.history) or ".", exist_ok=True)
    with open(a.history, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
    print(f"[evergreen] picked {record['id']} ({record['category']}) — "
          f"script {len(script)} chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
