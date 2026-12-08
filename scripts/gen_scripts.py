#!/usr/bin/env python3
"""Script factory (Rahasya §6), adapted for Celebrity_newx NEWS.

Free AI provider chain, in this exact order; a provider with no key is
skipped; on total failure retry the whole round once, then the next model
round. Failures are printed by provider/model name. The factory never
produces nothing because one provider died — if all AI fails, a
deterministic script is built FROM THE FETCHED NEWS ITEM (never invented).

News adaptation: scripts are built from the latest fetched news item
(fetch_news.py output), not from an evergreen topic bank. topics.json
holds news-topic entries with script:null seeding; gen_scripts fills them.

Script rules (non-negotiable):
- Devanagari Hindi, 820-1000 chars (QC accepts 600-1250).
- First line IS the hook (3-second stopper, may open with "...").
- Hook scoring: Thospan/Jigyasa/Wazan/Judav/Lambai, 0-20 each;
  verdict = 60% avg + 40% weakest. Below 55 = rewrite before acceptance.
- Ends with a smart CTA: story-linked comment question + follow appeal.
- Facts vs legend separated ("कहा जाता है..." for legend / unconfirmed).
  No invented dates, names or numbers — only what the news item says.
- QC: every AI draft is scored by a DIFFERENT provider than its
  generator (qc_draft); on QC failure it is regenerated once with the
  next provider and the best draft is kept. With fewer than two
  provider keys QC is skipped and the draft is kept as-is. The
  deterministic fallback never needs a key.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from article_body import (  # noqa: E402
    find_quote_sentences, find_reason_sentences, has_body_facts,
    split_sentences,
)

# --- provider chain (env overrides allowed per provider) -------------------
OPENROUTER_MODELS = os.environ.get("OPENROUTER_MODEL",
    "nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free,"
    "nvidia/nemotron-3.5-lightning:free,openrouter/free").split(",")
NVIDIA_MODELS = os.environ.get("NVIDIA_MODEL",
    "moonshotai/kimi-k3.1-pro,mistralai/mistral-large-4-1t-a52b").split(",")
CLOUDFLARE_MODELS = os.environ.get("CLOUDFLARE_MODEL",
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast,"
    "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b,"
    "@cf/qwen/qwen3-30b-a3b-fp8").split(",")
GROQ_MODELS = os.environ.get("GROQ_MODEL",
    "openai/gpt-oss-120b,llama-3.1-8b-instant").split(",")

SCRIPT_PROMPT = """You write Hindi news narration for a 60-90 second vertical video.
Return ONLY one JSON object: {{"hook": "...", "desc_extra": "...", "script": "...", "stock_query": "..."}}.
Rules:
- script: Devanagari Hindi, 820-1000 characters. First line IS the hook (a 3-second stopper line, may open with "...").
- The viewer must get the FULL news in the video itself — never tell them to go read it elsewhere. Answer in order: KYA hua (what happened), KYU hua (WHY — the reason, never skip it), KAB/KAHAN hua (when/where), KISNE kya kaha/kiya (who said/did what, with quotes where the article has them). Source attribution goes in the description, not as a "go read it there" line.
- End with a smart CTA: a comment question linked to this story (different wording every time) + a follow appeal.
- Use ONLY the facts in the news item and article body below. No invented dates, names or numbers. Unconfirmed claims must be marked "कहा जाता है...".
- One revelation roughly every 10 seconds. No flat encyclopedia tone.
News item (title, source, published, article body): {news}
Topic: {topic}
"""


def score_hook(hook):
    """Rubric 0-20 each; verdict = 60% avg + 40% weakest. Returns dict."""
    h = (hook or "").strip()
    scores = {
        "Thospan": 16 if len(h) >= 20 and any(c.isdigit() for c in h) else
                   (12 if len(h) >= 15 else 8),
        "Jigyasa": 16 if "?" in h or "..." in h or "क्यों" in h or "कैसे" in h
                   else 10,
        "Wazan": 15 if any(w in h for w in
                            ("बड़ी", "सबसे", "पहली", "रिकॉर्ड", "धमाका",
                             "सनसनी", "ब्रेकिंग")) else 10,
        "Judav": 14 if any(w in h for w in
                            ("आप", "आपको", "देश", "भारत", "फैंस", "लोग")) else 9,
        "Lambai": 18 if 15 <= len(h) <= 60 else (12 if len(h) <= 90 else 7),
    }
    avg = sum(scores.values()) / len(scores)
    # Scores are 0-20 each; verdict is scaled to 0-100 so the <55
    # rewrite threshold in the reference makes sense.
    verdict = (0.6 * avg + 0.4 * min(scores.values())) / 20 * 100
    return {"scores": scores, "verdict": round(verdict, 1),
            "pass": verdict >= 55}


def qc_script(script):
    """QC: length 600-1250 chars, first line is hook, ends with CTA."""
    n = len(script.strip())
    if not (600 <= n <= 1250):
        return False, f"script length {n} outside 600-1250"
    hook = script.strip().splitlines()[0] if script.strip() else ""
    verdict = score_hook(hook)
    if not verdict["pass"]:
        return False, f"hook verdict {verdict['verdict']} < 55"
    if "कमेंट" not in script and "comment" not in script.lower() \
            and "फॉलो" not in script:
        return False, "no smart CTA at the end"
    return True, "ok"


def _post_json(url, payload, headers, timeout=90):
    import requests
    r = requests.post(url, json=payload, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _try_openrouter(prompt):
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    for model in OPENROUTER_MODELS:
        try:
            data = _post_json("https://openrouter.ai/api/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}},
                {"Authorization": f"Bearer {key}"})
            return json.loads(data["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001
            print(f"[gen] OpenRouter {model} failed: {e}", file=sys.stderr)
    return None


def _try_nvidia(prompt):
    key = os.environ.get("NVIDIA_API_KEY")
    if not key:
        return None
    for model in NVIDIA_MODELS:
        try:
            data = _post_json("https://integrate.api.nvidia.com/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}]},
                {"Authorization": f"Bearer {key}"})
            text = data["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # noqa: BLE001
            print(f"[gen] NVIDIA {model} failed: {e}", file=sys.stderr)
    return None


def _try_cloudflare(prompt):
    token, account = (os.environ.get("CLOUDFLARE_API_TOKEN"),
                      os.environ.get("CLOUDFLARE_ACCOUNT_ID"))
    if not token or not account:
        return None
    for model in CLOUDFLARE_MODELS:
        try:
            data = _post_json(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model.strip()}",
                {"messages": [{"role": "user", "content": prompt}]},
                {"Authorization": f"Bearer {token}"})
            text = data.get("result", {}).get("response", "")
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # noqa: BLE001
            print(f"[gen] Cloudflare {model} failed: {e}", file=sys.stderr)
    return None


def _try_groq(prompt):
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    for model in GROQ_MODELS:
        try:
            data = _post_json("https://api.groq.com/openai/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}},
                {"Authorization": f"Bearer {key}"})
            return json.loads(data["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001
            print(f"[gen] Groq {model} failed: {e}", file=sys.stderr)
    return None


# --- script QC by a DIFFERENT provider than the generator -------------
# Rahasya Bharat pattern: QC never grades its own work — the scorer is
# always the first available provider in chain order that did NOT write
# the draft. With only one provider key (or none) QC is skipped and the
# draft is kept; the deterministic fallback never touches QC at all.
_PROVIDER_FUNCS = (("openrouter", _try_openrouter),
                   ("nvidia", _try_nvidia),
                   ("cloudflare", _try_cloudflare),
                   ("groq", _try_groq))

_PROVIDER_KEYS = {
    "openrouter": ("OPENROUTER_API_KEY",),
    "nvidia": ("NVIDIA_API_KEY",),
    "cloudflare": ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"),
    "groq": ("GROQ_API_KEY",),
}


def _provider_has_key(name):
    return all(os.environ.get(k) for k in _PROVIDER_KEYS[name])


def _qc_local_checks(script, hook, news_item):
    """Offline QC checks (no key needed): length 600-1250 chars, hook
    quality via score_hook, and the news item's own facts surviving
    into the script — its published date/source and any number in its
    headline. Returns a list of issue strings (empty = all pass)."""
    issues = []
    n = len((script or "").strip())
    if not (600 <= n <= 1250):
        issues.append(f"length {n} outside 600-1250")
    first = (script or "").strip().splitlines()[0] if (script or "").strip() else ""
    verdict = score_hook(hook or first)
    if not verdict["pass"]:
        issues.append(f"hook verdict {verdict['verdict']} < 55")
    date = hindi_date(news_item.get("published_at", ""))
    source = (news_item.get("source", "") or "").strip()
    if date and date not in script and source not in script:
        issues.append("news date/source missing from script")
    for num in re.findall(r"\d[\d,]*",
                          clean_title(news_item.get("title", ""))):
        if num not in script:
            issues.append(f"number {num} from headline missing in script")
    return issues


def qc_draft(script, hook, news_item, generator):
    """Score a generated script with a DIFFERENT provider than the one
    that wrote it. Checks: factual names/dates present (against the
    news item — no invented dates/names/numbers), hook quality, and
    length 600-1250 chars. Returns a verdict dict, or None when no
    second provider key exists (QC skipped gracefully, draft kept)."""
    gen = (generator or "").lower()
    facts = (f"Title: {clean_title(news_item.get('title', ''))}\n"
             f"Source: {news_item.get('source', '')}\n"
             f"Published: {hindi_date(news_item.get('published_at', ''))}\n"
             f"Description: {news_item.get('description', '') or ''}")
    prompt = f"""You are a strict Hindi video-script reviewer. Below is a draft narration (60-90 sec Short) and the news item it must be based on. Check: (1) every name/date/number in the script appears in the news item — flag ANY invented date, name or number; (2) the factual names/dates from the news item are present; (3) the hook stops a scroller in 3 seconds; (4) length 600-1250 characters; (5) the story is complete, not cut off mid-way.

News item:
{facts}

Hook: {hook}
Script: {script}

Return ONLY one JSON object: {{"score": 1-10, "complete": true/false, "facts_ok": true/false, "issues": ["short issue strings"]}}"""
    for name, fn in _PROVIDER_FUNCS:
        if name == gen or not _provider_has_key(name):
            continue
        try:
            raw = fn(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"[gen] QC {name} failed: {e}", file=sys.stderr)
            continue
        if not isinstance(raw, dict):
            continue
        try:
            score = int(raw.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        issues = [str(i)[:120] for i in (raw.get("issues") or [])][:5]
        issues += _qc_local_checks(script, hook, news_item)
        verdict = {"by": name, "generator": gen,
                   "score": max(0, min(10, score)),
                   "complete": bool(raw.get("complete")),
                   "facts_ok": bool(raw.get("facts_ok", True)),
                   "issues": issues[:8]}
        verdict["pass"] = (verdict["score"] >= 6 and verdict["complete"]
                           and verdict["facts_ok"] and not issues)
        print(f"[gen] QC by {name}: score {verdict['score']}/10 "
              f"pass={verdict['pass']} issues={verdict['issues']}",
              file=sys.stderr)
        return verdict
    print(f"[gen] QC skipped: no second provider key set "
          f"(generator was {gen or 'none'})", file=sys.stderr)
    return None


def _generate_with_qc(draft, news_item, prompt, generator):
    """QC the winning draft with a different provider. On QC failure,
    regenerate ONCE with the next provider in the chain; keep the best
    draft (higher QC score wins) and log both verdicts. QC skipped
    (None) keeps the draft as-is."""
    qc = qc_draft(draft["script"], draft.get("hook", ""), news_item,
                  generator)
    if qc is not None:
        draft["qc"] = qc
    if qc is None or qc["pass"]:
        return draft
    print(f"[gen] QC failed for {generator} draft "
          f"(score {qc['score']}/10) — regenerating once with the next "
          f"provider", file=sys.stderr)
    names = [n for n, _ in _PROVIDER_FUNCS]
    gen = generator.lower()
    start = names.index(gen) + 1 if gen in names else 0
    ordered = _PROVIDER_FUNCS[start:] + _PROVIDER_FUNCS[:start]
    for name, fn in ordered:
        if name == gen:
            continue
        try:
            out = fn(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"[gen] regen {name} failed: {e}", file=sys.stderr)
            continue
        if not (out and out.get("script")):
            continue
        ok, why = qc_script(out["script"])
        if not ok:
            print(f"[gen] regen {name} script rejected by QC: {why}",
                  file=sys.stderr)
            continue
        out["source"] = name
        qc2 = qc_draft(out["script"], out.get("hook", ""), news_item, name)
        if qc2 is not None:
            out["qc"] = qc2
        if qc2 is None or qc2["score"] >= qc["score"]:
            print(f"[gen] keeping regenerated {name} draft "
                  f"(QC {qc2['score'] if qc2 else 'skipped'}/10 vs "
                  f"original {qc['score']}/10)", file=sys.stderr)
            return out
        print(f"[gen] regenerated {name} draft scored worse "
              f"({qc2['score']}/10 vs {qc['score']}/10) — keeping "
              f"original {generator} draft", file=sys.stderr)
        return draft
    print("[gen] no replacement draft from the next provider — keeping "
          f"original {generator} draft", file=sys.stderr)
    return draft


# Generic filler that must NEVER appear in a deterministic script.
# A script with no real facts is skipped, never padded with these.
FILLER_PHRASES = (
    "सोशल मीडिया पर भी लोगों की अलग-अलग राय",
    "पूरी सच्चाई अभी सामने आनी बाकी है",
    "हर नई जानकारी पर हमारी नज़र",
    "जैसे ही कोई नया अपडेट आता है",
    "आने वाले दिनों में इस पर और बड़े अपडेट",
    "फिलहाल इतना ही कहा जा सकता है",
    "यह खबर अभी सबसे ज़्यादा चर्चा में है",
    "हर किसी के लिए जानना ज़रूरी है",
)

_HINDI_MONTHS = ("", "जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून",
                 "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")


def clean_title(title):
    """Strip the trailing ' - Source' suffix Google News adds."""
    t = (title or "").strip()
    t = re.sub(r"\s+[-–—]\s+[^-–—]{2,40}$", "", t).strip()
    return t


def hindi_date(iso):
    """'2026-12-08T...' -> '8 दिसंबर 2026'. '' when unparsable."""
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return f"{dt.day} {_HINDI_MONTHS[dt.month]} {dt.year}"
    except (ValueError, TypeError, IndexError):
        return ""


def has_specific_facts(item):
    """True only when the item carries enough to tell the FULL story:
    the article body (or, failing that, the description) has at least
    2 sentences AND a number/date, a reason marker, or a quote. A bare
    headline with no facts is skipped — never a video from it."""
    body = (item.get("article_text") or "").strip()
    if body:
        return has_body_facts(body)
    desc = (item.get("description", "") or "").strip()
    return has_body_facts(desc)


def _split_clauses(text):
    """Split a headline/description into factual clauses (sentences).

    Drops truncation fragments: Google News titles are often cut mid-word
    ("...पर भ...") — a clause whose last word is a single character is
    a cut-off fragment, not a fact."""
    # Split on sentence punctuation and on spaced dashes only: a bare
    # hyphen joins movie names in headlines ("जानें- रामायण- वृषकर्मा"),
    # and splitting there would lose the names.
    parts = re.split(r"[।:;,–—]\s*|\s+[-–—]\s+", text)
    out = []
    for p in parts:
        p = re.sub(r"\s+", " ", p).strip(" .।,")
        p = re.sub(r"\.{2,}\s*$", "", p).strip()
        if len(p) < 12 or p in out:
            continue
        last = p.rsplit(" ", 1)[-1]
        if len(last) <= 1 and not last.isdigit():
            continue  # ends in a 1-char fragment ("...पर भ") — cut off
        out.append(p)
    return out


def _body_text(news_item):
    """Primary text for the script: the full article body when we
    have it, else the RSS description. Returns (text, from_body)."""
    body = (news_item.get("article_text") or "").strip()
    if body:
        return body, True
    return (news_item.get("description", "") or "").strip(), False


def _sentence_redundant(sent, title):
    """True when >=70% of the sentence's words are already in the
    title — it only restates the headline, adds no new fact."""
    words = re.findall(r"[\w\u0900-\u097F]+", sent.lower())
    if not words:
        return True
    title_words = set(re.findall(r"[\w\u0900-\u097F]+", title.lower()))
    return sum(1 for w in words if w in title_words) / len(words) >= 0.7


def _trim_to_length(parts, hook, cta, limit=1250):
    """Drop lowest-priority sentences until the script fits: extra
    KYA sentences first, then extra quotes, then extra reason lines
    (always keep at least one reason sentence when present)."""
    # parts: list of (priority, sentence) — lower priority dropped first.
    # Priority: 0 = droppable first (extra what/quote), 1 = keep if
    # possible (reason, when/where, date line), 2 = never drop.
    def total(ps):
        return len(hook) + 2 + sum(len(s) + 1 for _, s in ps) + len(cta) + 1
    ps = list(parts)
    while total(ps) > limit and any(p == 0 for p, _ in ps):
        for i, (p, _) in enumerate(ps):
            if p == 0:
                del ps[i]
                break
    while total(ps) > limit and sum(1 for p, _ in ps if p == 1) > 2:
        for i, (p, _) in enumerate(ps):
            if p == 1:
                del ps[i]
                break
    return [s for _, s in ps]


def deterministic_script(news_item, topic):
    """Fallback built ONLY from the fetched news item — nothing invented.

    The script must answer, in order, from the ARTICLE BODY (or the
    description when no body was fetched):
      KYA hua  — what happened (first body sentences)
      KYU hua  — WHY it happened (reason sentences: क्योंकि/इसलिए/सुनकर...)
      KAB/KAHAN — when/where (date/place sentences, else the source/date line)
      KISNE kya kaha/kiya — who said/did what (quote sentences)
    The viewer gets the FULL news in the video itself — the source is
    named only in the description/meta, never as a "go read it there".

    If no source yielded a body with real facts, returns None — the
    caller skips the story instead of making a video from a bare
    headline. If the composed script is under 600 chars it is
    incomplete, so None is returned too — never padded with filler.

    DEVELOPING stories (not fully confirmed) are framed with
    "कहा जाता है..." and an explicit not-yet-confirmed line, never
    presented as confirmed fact.
    """
    body, _from_body = _body_text(news_item)
    if not has_body_facts(body):
        print(f"[gen] skipping story with no body facts: "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    title = clean_title(news_item.get("title", ""))
    source = news_item.get("source", "खबर")
    date = hindi_date(news_item.get("published_at", ""))
    developing = news_item.get("verification_status") == "DEVELOPING" or \
        news_item.get("status") == "DEVELOPING"
    clauses = _split_clauses(title)
    # Hook = first substantial clause (a bare label like "Box Office"
    # is not a hook); shortened to a stopper line.
    hook = next((c for c in clauses if len(c) >= 15), clauses[0]
                if clauses else title)
    if len(hook) > 55:
        hook = hook[:55].rsplit(" ", 1)[0].strip()
    hook = hook + "..." if not hook.endswith(("...", "?", "।")) else hook

    # --- classify body sentences (deduped, title-redundant dropped) ---
    # Each sentence belongs to exactly ONE bucket (priority: reason >
    # quote > when > what) — a sentence that is both a reason and a
    # quote (e.g. "...क्योंकि एक दर्शक ने बताया कि...") must appear
    # ONCE, never twice.
    seen, usable = set(), []
    for sent in split_sentences(body):
        if sent in seen:
            continue
        seen.add(sent)
        if _sentence_redundant(sent, title):
            continue
        usable.append(sent)
    reasons = [s for s in usable if s in find_reason_sentences(body)]
    reason_set = set(reasons)
    quotes = [s for s in usable if s in find_quote_sentences(body)
              and s not in reason_set]
    quote_set = set(quotes)
    date_re = re.compile(r"\d{1,2}\s*(?:जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|"
                         r"जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)|"
                         r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}")
    when = [s for s in usable if date_re.search(s)
            and s not in reason_set and s not in quote_set]
    when_set = set(when)
    what = [s for s in usable if s not in reason_set
            and s not in quote_set and s not in when_set]
    # Title clauses are item facts too — use them as extra KYA material
    # when the body is thin (a thin-but-factual story must still reach
    # 600 chars without invented filler). Skip clauses that restate a
    # body sentence.
    for clause in clauses:
        if any(_sentence_redundant(clause, s) for s in usable):
            continue
        if clause not in what:
            what.append(clause)

    # --- compose in order: KYA -> KYU -> KAB/KAHAN -> KISNE -----------
    # (priority, sentence): 0 dropped first, 1 kept if possible.
    parts = []
    for s in what[:3]:
        parts.append((0, s + "।"))
    for s in reasons[:3]:
        parts.append((1, s + "।"))
    for s in when[:2]:
        parts.append((1, s + "।"))
    for s in quotes[:2]:
        parts.append((0, s + "।"))
    if date:
        parts.append((2, f"यह खबर {source} पर {date} को छपी है।"))
    else:
        parts.append((2, f"यह खबर {source} की है।"))
    if developing:
        parts.append((2, "कहा जाता है कि इस खबर की पूरी पुष्टि अभी "
                         "बाकी है, इसलिए इसे चर्चा में चल रही खबर के "
                         "तौर पर सुनिए।"))
    # CTA: question linked to this story's own subject (the hook clause).
    subject = hook.rstrip(".…।")
    cta = (f"आपको क्या लगता है, {subject} को लेकर आगे क्या होगा? "
           "कमेंट में अपनी राय ज़रूर बताइए, और ऐसी ही ताज़ा खबरों के "
           "लिए Celebrity_newx को फॉलो करें।")
    sentences = _trim_to_length(parts, hook, cta)
    script = hook + "\n" + " ".join(sentences) + "\n" + cta
    if len(script.strip()) < 600:
        print(f"[gen] skipping incomplete story "
              f"(script only {len(script.strip())} chars): "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    return {"hook": hook, "desc_extra": f"{title} — {source}",
            "script": script[:1250], "stock_query": topic}


def generate_script(news_item, topic):
    """AI chain (2 rounds), then deterministic news fallback. Returns dict."""
    prompt = SCRIPT_PROMPT.format(news=json.dumps(news_item, ensure_ascii=False),
                                  topic=topic)
    if news_item.get("verification_status") == "DEVELOPING" or \
            news_item.get("status") == "DEVELOPING":
        prompt += ("\nThis story is DEVELOPING (not fully confirmed): "
                   "frame unconfirmed claims with \"कहा जाता है...\" and "
                   "never present them as confirmed fact.")
    for round_no in (1, 2):
        for name, fn in (("OpenRouter", _try_openrouter),
                         ("NVIDIA", _try_nvidia),
                         ("Cloudflare", _try_cloudflare),
                         ("Groq", _try_groq)):
            try:
                out = fn(prompt)
            except Exception as e:  # noqa: BLE001
                print(f"[gen] {name} failed: {e}", file=sys.stderr)
                out = None
            if out and out.get("script"):
                ok, why = qc_script(out["script"])
                if ok:
                    out["source"] = name.lower()
                    return _generate_with_qc(out, news_item, prompt, name)
                print(f"[gen] {name} script rejected by QC: {why}", file=sys.stderr)
        print(f"[gen] round {round_no} failed for all providers", file=sys.stderr)
    print("[gen] all AI providers failed — deterministic news fallback",
          file=sys.stderr)
    out = deterministic_script(news_item, topic)
    if out is None:
        return None  # fact-less item: skipped, never padded with filler
    out["source"] = "deterministic"
    return out


def load_usable_items(news_path, verified_path):
    """Prefer the verified file; fall back to raw news.json if absent.

    From a verified file only VERIFIED / usable DEVELOPING stories are
    used — REJECTED / UNVERIFIED / held sensitive stories are skipped.
    Returns (items, source_label).
    """
    if verified_path and os.path.exists(verified_path):
        with open(verified_path, encoding="utf-8") as f:
            data = json.load(f)
        selected = data.get("selected") or []
        if selected:
            items = []
            for v in selected:
                item = dict(v)
                item["verification_status"] = v.get("status", "")
                items.append(item)
            return items, "verified_news.json"
        # No "selected" list: filter the full verified items instead.
        usable = [v for v in data.get("items", []) if v.get("usable")]
        if usable:
            items = []
            for v in usable:
                item = dict(v)
                item["verification_status"] = v.get("status", "")
                items.append(item)
            return items, "verified_news.json"
        print("WARNING: verified file has no usable stories — "
              "no video will be made from unverified news", file=sys.stderr)
        return [], "verified_news.json"
    with open(news_path, encoding="utf-8") as f:
        news = json.load(f)
    return news.get("items", []), "news.json (unverified fallback)"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--news", default="output/news.json")
    ap.add_argument("--verified", default="output/verified_news.json")
    ap.add_argument("--topics", default="topics.json")
    ap.add_argument("--out", default="output/drafts.json")
    ap.add_argument("--slot", default="06:00")
    a = ap.parse_args()
    items, src_label = load_usable_items(a.news, a.verified)
    print(f"[gen] using {len(items)} usable items from {src_label}")
    if not items:
        print("ERROR: no usable (verified/developing) news items — "
              "run fetch_news.py + verify_news.py first; never use "
              "unverified news to fill the quota", file=sys.stderr)
        raise SystemExit(1)
    with open(a.topics, encoding="utf-8") as f:
        bank = json.load(f)
    drafts = []
    for item in items[:4]:
        topic = item.get("topic", "celebrity")
        out = generate_script(item, topic)
        if out is None:
            continue  # fact-less item: no script, no video from it
        out["topic_id"] = f"news-{item.get('published_at','')[:10]}-{topic}"
        out["slot"] = a.slot
        out["news_url"] = item.get("url", "")
        out["news_source"] = item.get("source", "")
        out["verification_status"] = item.get(
            "verification_status", item.get("status", ""))
        drafts.append(out)
        print(f"[{topic}] hook verdict "
              f"{score_hook(out['hook'])['verdict']} source={out.get('source')}")
    if not drafts:
        print("ERROR: no usable script could be built — every item was "
              "fact-less or rejected; no video will be padded with filler",
              file=sys.stderr)
        raise SystemExit(1)
    # Fill matching bank entries (script:null seeding) with these scripts.
    for d in drafts:
        for t in bank.get("topics", []):
            if t.get("slot") == a.slot and not t.get("script"):
                t.update({"script": d["script"], "hook": d["hook"],
                          "desc_extra": d["desc_extra"],
                          "stock_query": d["stock_query"],
                          "news_url": d["news_url"]})
                break
    with open(a.topics, "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False, indent=2)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"slot": a.slot, "drafts": drafts}, f, ensure_ascii=False, indent=2)
    print(f"Wrote {len(drafts)} drafts to {a.out} and updated {a.topics}")


if __name__ == "__main__":
    main()
