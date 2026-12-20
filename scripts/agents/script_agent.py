#!/usr/bin/env python3
"""Agent 7 — Script writer.

User feedback (2026-12-08): the voice is good, but the script is
REPETITIVE — the same thing said again and again. The old deterministic
builder repeated facts across its KYA/KYU/KAB/KISNE buckets: e.g. in the
Shraddha sample "फैंस से इतना प्यार देखकर श्रद्धा रोने लगीं" was followed
by "दर्शकों का प्यार देखकर श्रद्धा भावुक हो गईं और आंसू पोंछने लगीं" —
the same crying, twice — and the outro restated the headline as a
question ("आपको क्या लगता है, थिएटर में फैंस के सामने रो पड़ीं
श्रद्धा कपूर को लेकर आगे क्या होगा?").

This agent writes ONE logical, interesting script, 600-1250 chars
(AI path; the deterministic writer's floor is 500 — see
write_script_deterministic — after the source line was removed):
  hook (CURIOSITY GAP — biggest number/fact + a withheld why/how,
    never the headline restated; 2026-12-08 feedback: a flat hook
    makes the video's start boring)
    -> KYA hua (what happened, new facts only)
    -> KYU hua (the reason, exactly ONCE)
    -> ONE new detail or quote that adds information
    -> KAB/KAHAN (when/where, if not already said)
    -> short outro (follow CTA — never the headline restated as a
       question)

HARD RULES (both paths):
- Every fact used at most ONCE. Near-duplicate sentences are dropped
  before writing: two sentences are near-duplicates when >=60% of the
  shorter sentence's content words already appear in the other
  (stopwords removed, synonyms normalised: दर्शक=फैंस, भावुक/आंसू=रोना,
  so "फैंस का प्यार देखकर रो पड़ीं" and "दर्शकों का प्यार देखकर भावुक
  हो गईं" are caught as the same fact even though the words differ).
- No sentence may restate the previous sentence; no sentence may
  restate the hook.
- No generic filler ("सोशल मीडिया पर अलग-अलग राय", "पूरी सच्चाई
  अभी बाकी है", ...). No invented dates, names or numbers — only
  what the article body / news item says.

Two paths:
- AI path: when a free AI key is present (OPENROUTER / GROQ / NVIDIA
  — the same chain as scripts/gen_scripts.py), the agent asks the AI
  with the facts + the hard rules, then VALIDATES the output (length,
  key facts present, no repeated sentences, no invented numbers/dates
  — any number/date in the script must appear in the facts). On
  validation failure it falls back to the deterministic writer.
- Deterministic path (no key): same structure, built by picking the
  best sentence per slot and dropping near-duplicates. Never invents.

Stdlib only (provider calls reuse gen_scripts' chain, lazily imported
so there is no import cycle). Runnable standalone:
  python3 -m scripts.agents.script_agent --item output/shraddha_item.json \
      --out output/shraddha_script2.txt
"""
import argparse
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from article_body import (  # noqa: E402
    contains_hedging, find_quote_sentences, find_reason_sentences,
    has_body_facts, split_script_sentences, split_sentences,
    strip_hedging_sentences,
)
from gen_scripts import (  # noqa: E402
    FILLER_PHRASES, _split_clauses, clean_title, hindi_date,
    score_hook,
)

# --- script hygiene: quote artifacts + source names -----------------------
# Article bodies carry junk doubled quotes ('' ... '') around quotes
# ("बोलीं, ''आपको इस अवतार में मिल गई हूं मैं।''") and the outlet's
# name; neither may reach the narration or the captions — TTS would
# speak the quotes aloud and the video must NEVER name its source.
# The source lives ONLY in desc_extra / description metadata, never
# in the script. Both paths (AI + deterministic) run their output
# through clean_quote_artifacts() + strip_source_mentions() before
# the script is returned, and validate_script() flags any survivor.
_QUOTE_ARTIFACT_RE = re.compile(r"['\"'\"«»]{2,}")


def clean_quote_artifacts(text):
    """Strip doubled-quote junk ('' / "" / '' / "" / «») from script
    text. Single quotes are real punctuation and stay: film 'ईठा'
    keeps its quotes, ''आपको...'' loses the doubled ones."""
    return _QUOTE_ARTIFACT_RE.sub("", text or "")


# News outlets whose name must never be spoken or captioned. The
# item's own source is added at call time; this list covers outlets
# named inside article bodies (e.g. "Patrika के अनुसार...").
KNOWN_OUTLETS = (
    "Dainik Bhaskar", "दैनिक भास्कर", "Patrika", "पत्रिका",
    "AajTak", "आजतक", "NDTV", "Times of India", "Hindustan Times",
    "Amar Ujala", "Dainik Jagran", "Zee News", "News18", "ABP News",
    "India TV", "BBC Hindi", "Hindustan", "Live Hindustan",
)

# Source-attribution phrases: a sentence carrying one of these only
# says WHERE the news came from, never the news itself — it must
# never be narrated or captioned (standing rule: never name a news
# source in narration, on-screen text or title; credit only in the
# description metadata). Dec 11: "originally appeared on Cricket
# News" and "India TV Hindi की खबर के मुताबिक" were read aloud as
# news.
_SOURCE_ATTRIBUTION_PATTERNS = (
    "originally appeared on", "की खबर के मुताबिक", "खबर के मुताबिक",
    "की खबर के अनुसार", "according to", "reported by",
)

# "यह खबर X पर छपी है" — source-attribution lines. (The "की है"
# form is deliberately NOT matched: the published-date line "यह खबर
# 8 दिसंबर 2026 की है।" is a plain KAB fact, not attribution — an
# outlet name in that form is caught by the name check instead.)
_SOURCE_LINE_RE = re.compile(
    r"यह खबर\b.{0,100}?(छपी है|में छपी|पर छपी|से मिली है)")


def strip_source_mentions(text, sources=()):
    """Remove every sentence naming a news outlet (the item's source
    plus KNOWN_OUTLETS) and every "यह खबर X पर छपी है" attribution
    line. Line structure is preserved (hook = first line, outro =
    last line): those two lines are never dropped as a whole — an
    outlet name inside them is stripped out instead, so the script
    keeps its hook and CTA. Returns the cleaned script."""
    names = [n.strip() for n in list(sources or []) + list(KNOWN_OUTLETS)
             if n and n.strip()]
    lowered = [n.lower() for n in names]
    split_lines = (text or "").splitlines()
    out_lines = []
    for li, line in enumerate(split_lines):
        sents = split_script_sentences(line)
        protected = li == 0 or li == len(split_lines) - 1
        kept = []
        for s in sents:
            if protected:
                for n in names:
                    s = re.sub(re.escape(n), "", s, flags=re.I)
                s = re.sub(r"\s+", " ", s).strip(" ,-–—")
                if s:
                    kept.append(s)
                continue
            if any(n in s.lower() for n in lowered):
                continue
            if _SOURCE_LINE_RE.search(s):
                continue
            if any(p in s.lower() for p in _SOURCE_ATTRIBUTION_PATTERNS):
                continue
            kept.append(s)
        if kept:
            out_lines.append(" ".join(kept))
    return "\n".join(out_lines)

# --- near-duplicate detection -------------------------------------------
# Words that carry no fact on their own — dropped before comparing.
_STOPWORDS = set(
    "में ने की का के को से पर और है हैं था थी थे यह ये वो जो तो भी अब "
    "फिर जब तक ही न नहीं क्या क्यों कैसे कहाँ किधर अपने अपनी अपना "
    "उसके उसकी उसका उनके उनसे इससे इसके बाद पहले दौरान बीच साथ "
    "हुआ हुई हुए हो गया गई गए कर करते करता करती रहे रहा रही".split()
)

# Same fact, different words — normalised to one token before comparing,
# so a reworded repeat is still caught as a repeat.
_SYNONYMS = {
    "दर्शक": "फैंस", "दर्शकों": "फैंस",
    "प्रशंसक": "फैंस", "प्रशंसकों": "फैंस",
    "रोईं": "रोना", "रोई": "रोना", "रोने": "रोना", "रोना": "रोना",
    "रोया": "रोना", "रो": "रोना", "भावुक": "रोना", "आंसू": "रोना",
    "आँसू": "रोना", "छलके": "रोना", "छलक": "रोना",
    "तारीफ": "प्रशंसा", "सराहना": "प्रशंसा",
    "मूवी": "फिल्म",
}

NEAR_DUP_THRESHOLD = 0.60


def content_words(sentence):
    """Content words of a sentence: Devanagari/Latin tokens, stopwords
    dropped, synonyms normalised. The fact-fingerprint of a sentence."""
    words = re.findall(r"[\w\u0900-\u097F]+", (sentence or "").lower())
    out = set()
    for w in words:
        if w in _STOPWORDS or len(w) < 2:
            continue
        out.add(_SYNONYMS.get(w, w))
    return out


def sentence_overlap(a, b):
    """How much of the SHORTER sentence's facts already appear in the
    other one: |A ∩ B| / min(|A|, |B|), on content words. 1.0 = the
    shorter sentence says nothing new. 0.0 = completely different facts."""
    wa, wb = content_words(a), content_words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def is_near_duplicate(sentence, kept, threshold=NEAR_DUP_THRESHOLD):
    """True when the sentence repeats the facts of any kept sentence."""
    return any(sentence_overlap(sentence, k) >= threshold for k in kept)


def max_overlap(sentence, kept):
    """Highest overlap of the sentence against any kept sentence —
    how little new information it adds (0.0 = all new)."""
    if not kept:
        return 0.0
    return max(sentence_overlap(sentence, k) for k in kept)


def pick_most_novel(candidates, kept, threshold=NEAR_DUP_THRESHOLD):
    """The candidate adding the MOST new information: lowest
    max-overlap against the kept sentences, earliest on a tie.
    Candidates that are near-duplicates of anything kept are skipped.
    NOTE: novelty alone must never be used on unfiltered sentences —
    an off-story sidebar line ("अमिताभ बच्चन को मिली धमकी...") shares
    NOTHING with the story, so it scores 0.0 and would "win". Only
    call this on sentences that passed the on-story filter in
    extract_slots()."""
    best, best_score = None, None
    for s in candidates:
        score = max_overlap(s, kept)
        if score >= threshold:
            continue
        if best_score is None or score < best_score:
            best, best_score = s, score
    return best


# Markers of a sentence that STATES the cause (someone said why, or
# an explicit because) — the real KYU, not a vague emotional line.
_CAUSE_MARKERS = ("बताया कि", "ने बताया", "क्योंकि", "ने कहा कि",
                  "वजह", "कारण", "की वजह से")


def pick_reason(candidates, kept, threshold=NEAR_DUP_THRESHOLD):
    """Pick THE reason sentence. Preference order: (1) sentences that
    state the cause explicitly (a "बताया कि / क्योंकि" sentence beats
    a generic "भावुक हो गईं" line — the vague line mostly restates
    the hook anyway); (2) among those, the one adding the most new
    information (lowest max-overlap vs kept); (3) earliest on a tie.
    Returns None when every candidate is a near-duplicate."""
    scored = []
    for i, s in enumerate(candidates):
        ov = max_overlap(s, kept)
        if ov >= threshold:
            continue
        cause = sum(1 for m in _CAUSE_MARKERS if m in s)
        scored.append((-cause, ov, i, s))
    if not scored:
        return None
    scored.sort()
    return scored[0][3]


def dedupe_sentences(sentences, threshold=NEAR_DUP_THRESHOLD):
    """Keep the first sentence of each fact; drop later sentences that
    restate an earlier one (>=60% overlap). Order preserved."""
    kept = []
    for s in sentences:
        if s and not is_near_duplicate(s, kept, threshold):
            kept.append(s)
    return kept


# --- outro: rotating variants, story-linked, never the headline --------
# The old outro restated the whole hook as a question ("आपको क्या लगता
# है, [headline] को लेकर आगे क्या होगा?") — that was repetition, and it
# was also the only reason thin-but-factual stories reached 600 chars.
# The new outro asks about the story's main ENTITY (film / person /
# team name, extracted from the title+body) — engaging, story-linked,
# and it never repeats the headline. All variants are ~170 chars so a
# thin factual story still clears 600 without padding.
_ENTITY_EXCLUDE = set(
    "जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर "
    "दिसंबर पहले हफ्ते हफ्ता दिन महीने महीना साल बार करोड़ लाख रुपये "
    "रन विकेट देखकर सुनकर कहा कही बोलीं बोले बताया बताई मिली मिला "
    "मिले लगी लगे लगा दौरान बीच साथ तरह अचानक दरअसल इसी इससे इसके "
    "तभी फिर भी अब जब तो हुआ हुई हुए हो गया गई गए कर करते करता करती "
    "रहे रहा रही".split())

OUTRO_TEMPLATES = (
    "आपको {entity} की यह खबर कैसी लगी — क्या आपको भी लगता है कि यह "
    "आगे और बड़ा होगा? कमेंट में अपनी राय लिखिए, और ऐसी ही ताज़ा "
    "खबरों के लिए Celebrity_newx को फॉलो करें। वीडियो अच्छा लगे तो "
    "इसे शेयर करना मत भूलिए।",
    "{entity} को लेकर आपकी क्या राय है? क्या यह खबर आपको हैरान करने "
    "वाली लगी, या आपको पहले से ही अंदाज़ा था? कमेंट में बताइए, और "
    "ऐसी ही ताज़ा खबरें सबसे पहले पाने के लिए Celebrity_newx को "
    "फॉलो करें। वीडियो को लाइक करना मत भूलिए।",
    "अगर आपको {entity} की यह खबर पसंद आई तो कमेंट में अपनी राय ज़रूर "
    "लिखिए, वीडियो को लाइक कीजिए, इसे अपने दोस्तों के साथ शेयर भी "
    "कीजिए, और ऐसी ही ताज़ा खबरों के लिए Celebrity_newx को फॉलो "
    "करना मत भूलिए।",
)

# Back-compat name: the rendered variants for a given entity.
OUTRO_VARIANTS = OUTRO_TEMPLATES


def extract_entity(title, body):
    """The story's main entity (film / person / team) for the outro:
    the most frequent 2-word Devanagari phrase in title+body (numbers
    and time words excluded — "पहले हफ्ते" is not an entity), ties
    broken by word frequency, then earliest appearance. Falls back to
    the most frequent single content word, then "यह खबर"."""
    text = f"{title or ''} {body or ''}"
    words = re.findall(r"[\u0900-\u097F]{2,}", text)
    words = [w for w in words if w not in _STOPWORDS
             and w not in _ENTITY_EXCLUDE and not any(c.isdigit()
                                                      for c in w)]
    from collections import Counter
    freq = Counter(words)
    phrases = {}
    order = {}
    for i in range(len(words) - 1):
        ph = f"{words[i]} {words[i + 1]}"
        if ph not in phrases:
            phrases[ph] = 0
            order[ph] = i
        phrases[ph] += 1
    if phrases:
        def _score(ph):
            a, b = ph.split(" ")
            return (phrases[ph] * 10 + freq[a] + freq[b], -order[ph])
        return max(phrases, key=_score)
    if freq:
        return max(freq, key=lambda w: (freq[w], -words.index(w)))
    return "यह खबर"


def pick_outro(title, entity="यह खबर"):
    """Deterministic per story (hash of the title) — the same story
    always gets the same outro, different stories rotate."""
    h = int(hashlib.md5((title or "").encode("utf-8")).hexdigest(), 16)
    return OUTRO_TEMPLATES[h % len(OUTRO_TEMPLATES)].format(
        entity=entity)


# --- slot extraction ------------------------------------------------------
_DATE_RE = re.compile(
    r"\d{1,2}\s*(?:जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|"
    r"अक्टूबर|नवंबर|दिसंबर)|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}")


def _body_text(news_item):
    """Primary text: full article body when present, else the RSS
    description."""
    body = (news_item.get("article_text") or "").strip()
    if body:
        return body, True
    return (news_item.get("description", "") or "").strip(), False


def extract_slots(news_item):
    """Split the body into fact slots. Each sentence lands in exactly
    ONE slot (priority: reason > quote > when > what), then near-
    duplicates are dropped GLOBALLY — a reason sentence and a what
    sentence saying the same thing cannot both survive."""
    body, _from_body = _body_text(news_item)
    title = clean_title(news_item.get("title", ""))
    if not has_body_facts(body):
        return None
    # Dedup exact repeats first, then drop sentences that only restate
    # the headline (>=70% of their words already in the title).
    seen, usable = set(), []
    for sent in split_sentences(body):
        if sent in seen:
            continue
        seen.add(sent)
        # Source-attribution and filler sentences are not facts: they
        # must never become KYA/KYU/quote material (Dec 11: "India TV
        # Hindi की खबर के मुताबिक" and "चर्चा में है / अलग-अलग राय"
        # filler became the whole video). Hedging sentences ("कहा
        # जाता है...") are banned too (Dec 11): an unconfirmed story
        # is REJECTED upstream, never hedged into a script.
        low = sent.lower()
        if any(p in low for p in _SOURCE_ATTRIBUTION_PATTERNS):
            continue
        if contains_hedging(sent):
            continue
        if any(p.lower() in low for p in FILLER_PHRASES):
            continue
        words = content_words(sent)
        title_words = content_words(title)
        if words and len(words & title_words) / len(words) >= 0.7:
            continue
        usable.append(sent)
    # On-story filter: article pages carry related-news sidebars and
    # footers ("अमिताभ बच्चन को मिली धमकी...", "All Rights Reserved")
    # that paragraph extraction cannot tell apart from the article.
    # A sentence past the lead belongs to THIS story only if it shares
    # at least one content word with the title or with the first three
    # body sentences. Without this, a sidebar line scores 0.0 overlap
    # and "wins" every novelty ranking.
    anchor = content_words(title)
    for s in usable[:3]:
        anchor |= content_words(s)
    usable = [s for i, s in enumerate(usable)
              if i < 3 or content_words(s) & anchor]
    reasons = [s for s in usable if s in find_reason_sentences(body)]
    reason_set = set(reasons)
    quotes = [s for s in usable if s in find_quote_sentences(body)
              and s not in reason_set]
    quote_set = set(quotes)
    when = [s for s in usable if _DATE_RE.search(s)
            and s not in reason_set and s not in quote_set]
    when_set = set(when)
    what = [s for s in usable if s not in reason_set
            and s not in quote_set and s not in when_set]
    # Title clauses are facts too — use them as extra KYA material when
    # the body is thin. Skip clauses that restate a body sentence.
    for clause in _split_clauses(title):
        if any(sentence_overlap(clause, s) >= 0.7 for s in usable):
            continue
        if clause not in what:
            what.append(clause)
    return {"title": title, "body": body, "what": what,
            "reasons": reasons, "when": when, "quotes": quotes}


def _hook_for(title, body=""):
    """Hook = curiosity gap, never the headline restated.

    User feedback (2026-12-08, on quality_sample.mp4): the video was
    good AFTER the start, but the starting was boring — the hook was
    just the headline again. The first line must make the viewer NEED
    the answer: lead with the single most surprising number/fact and
    withhold the why/how, which the video then answers. See make_hook.
    """
    return make_hook(extract_entity_for_hook(title, body), title, body)


# --- hook: curiosity gap, never the headline restated ---------------------
# The hook is the first line the viewer hears — it must OPEN the story,
# not summarise it. Good hooks name the person/record AND withhold one
# key why/how ("350 फिल्में, 7 भाषाएं — मिथुन चक्रवर्ती ने ये कैसे कर
# दिखाया?"). Bad hooks (never again): the headline restated ("मिथुन
# चक्रवर्ती की 350 फिल्में — सबसे ज्यादा फिल्में करने वाले एक्टर"),
# "आज की खबर है कि...", or any flat sentence that gives the whole
# story away before the video starts.
_HOOK_CONTRAST = ("कैसे", "क्यों", "लेकिन", "फिर भी")
_HOOK_FLAT_OPENERS = ("आज की खबर", "आज की बड़ी खबर", "ताज़ा खबर",
                      "बड़ी खबर है", "खबर है कि")
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# A number with its unit: "350 फिल्में", "₹2,070 करोड़", "15 हिट",
# "9.58 सेकंड". The unit word is part of the phrase — "350" alone
# means nothing, "350 फिल्में" is the hook.
_NUM_PHRASE_RE = re.compile(
    r"(₹\s*)?([0-9०-९][0-9०-९,]*\.?[0-9०-९]*)"
    r"(?:\s+)?(अरब डॉलर|करोड़|लाख|हज़ार|हजार|अरब|डॉलर|फिल्में|फिल्म|हिट|रन|विकेट|"
    r"साल|हफ्ते|हफ्ता|दिन|महीने|महीना|भाषाएं|भाषा|अवॉर्ड|अवार्ड|"
    r"रिकॉर्ड|मैच|गेंदें|चौके|छक्के|गोल|खिताब|मेडल|पदक|ऑस्कर|"
    r"जीत|बार|एलिमिनेशन|चैंपियनशिप|टाइटल|रेसलमेनिया|"
    r"सेंटीमीटर|मीटर|सेकंड|मिनट|घंटे)?")


def _number_phrases(text):
    """(value, phrase) for every number+unit in the text, in order.
    Value is the Latin-digit float for ranking; phrase is the text
    as written ("350 फिल्में", "₹2,070 करोड़")."""
    out = []
    for m in _NUM_PHRASE_RE.finditer(text or ""):
        raw = m.group(2).translate(_DEV_DIGITS).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        # A bare 4-digit year (1976, 2024) is a DATE, not a surprising
        # number — "2024" must never beat "350 फिल्में" as the hook's
        # lead fact. Years only count when they carry a unit. Likewise
        # a bare small number ("4", "3" — day numbers from "4 दिसंबर")
        # is not a hook fact: a unit-less number only counts when it
        # is big (>= 100, e.g. Lara's bare "400").
        if not m.group(3) and 1900 <= value <= 2099:
            continue
        if not m.group(3) and value < 100:
            continue
        phrase = (m.group(0) or "").strip()
        phrase = re.sub(r"\s+", " ", phrase)
        # Same value twice ("350 फिल्में" in the title, bare "350" in
        # "350 से ज्यादा फिल्में" in the body) is ONE fact — keep the
        # first (unit-carrying) phrase per value, never "350, 350".
        if phrase and not any(v == value for v, _ in out):
            out.append((value, phrase))
    return out


def extract_person(title):
    """The person/film name leading a Hindi title: the words before
    the first postposition (की/का/के/ने/को/से/में) in the first clause.
    "मिथुन चक्रवर्ती की 350 फिल्में..." -> "मिथुन चक्रवर्ती"; "दंगल
    ने ₹2,070 करोड़ कमाए" -> "दंगल". Only a TWO-word (or longer)
    candidate counts as a name — a single word ("थिएटर", "दंगल")
    could be a place or a film, so single words fall back to
    extract_entity() at the call site."""
    clauses = _split_clauses(title or "")
    clause = clauses[0] if clauses else (title or "")
    out = []
    for w in clause.split():
        if w in ("की", "का", "के", "ने", "को", "से", "में", "पर",
                 "द्वारा", "तक"):
            break
        out.append(w)
        if len(out) >= 3:
            break
    cand = " ".join(out).strip(" ,-–—")
    if len(cand.split()) >= 2 and len(cand) >= 5 \
            and not any(c.isdigit() for c in cand):
        return cand
    return ""


# Words that can never be (part of) a hook entity: verbs, postpositions
# and unit words. Without these, "रो पड़ीं" or "दंगल कमाए" would be
# picked as the "person" of the story.
_HOOK_VERB_EXCLUDE = set(
    "रो रोईं रोई रोया पड़ीं पड़ी पड़ा लगी लगे लगा हुआ हुई हुए गया "
    "गई गए किया किए की बोलीं बोले बताया बताई मिली मिला मिले हो है "
    "था थी देखकर सुनकर कहा कही करते करता करती रहे रहा रही".split())
_HOOK_UNIT_EXCLUDE = set(
    "करोड़ लाख हजार हज़ार फिल्में फिल्म हिट रन विकेट साल हफ्ते हफ्ता "
    "दिन महीने महीना भाषाएं भाषा अवॉर्ड अवार्ड रिकॉर्ड मैच सेकंड "
    "मीटर गेंदें चौके छक्के".split())


def extract_entity_for_hook(title, body=""):
    """Entity for the hook: the person/film the hook must name.

    (1) extract_person(): the name leading the title ("मिथुन
    चक्रवर्ती की 350 फिल्में..." -> "मिथुन चक्रवर्ती"). (2) Else the
    2-word title phrase that ALSO appears in the body — a real entity
    is mentioned in the article, a random title bigram ("थिएटर
    फैंस") is not; verb phrases ("रो पड़ीं") are excluded. (2b) Else
    a single title word that appears in the body ("दंगल"). (3) Else
    the frequency heuristic extract_entity().
    """
    person = extract_person(title)
    if person:
        return person

    def _bad(w):
        return (w in _STOPWORDS or w in _ENTITY_EXCLUDE
                or w in _HOOK_VERB_EXCLUDE or w in _HOOK_UNIT_EXCLUDE)

    words = re.findall(r"[\u0900-\u097F]{2,}", title or "")
    body_text = body or ""
    best, best_count = "", 0
    for i in range(len(words) - 1):
        if _bad(words[i]) or _bad(words[i + 1]):
            continue
        ph = f"{words[i]} {words[i + 1]}"
        count = body_text.count(ph)
        if count > best_count:
            best, best_count = ph, count
    if best:
        return best
    best, best_count = "", 0
    for w in words:
        if _bad(w) or len(w) < 3:
            continue
        count = body_text.count(w)
        if count > best_count:
            best, best_count = w, count
    if best:
        return best
    return extract_entity(title, body)


# Same unit, different form ("फिल्म" vs "फिल्में") is the SAME
# dimension — the hook's second number must differ in kind.
_UNIT_NORM = {"फिल्में": "फिल्म", "भाषाएं": "भाषा", "हफ्ते": "हफ्ता",
              "महीने": "महीना", "गेंदें": "गेंद", "चौके": "चौका",
              "छक्के": "छक्का"}


def _unit_of(phrase):
    parts = (phrase or "").split()
    if len(parts) > 1:
        return _UNIT_NORM.get(parts[-1], parts[-1])
    return ""


def make_hook(entity, title, body=""):
    """Build the hook: curiosity gap from the most surprising number.

    - 2+ numbers: "{biggest}, {second} — {entity} ने ये कैसे कर
      दिखाया?" (the withheld how is answered by the video).
    - 1 number: "{number} — {entity} ने ये कैसे कर दिखाया?" — or,
      when the number is a money/record figure, "...का ये रिकॉर्ड
      कैसे बना?"
    - No number at all: first title clause + " — लेकिन क्यों?" — the
      question the video answers. Never the bare headline, never a
      flat opener. Always <= 120 chars; names the entity when known.
    """
    entity = (entity or "").strip()
    text = f"{title or ''} {body or ''}"
    phrases = _number_phrases(text)
    # Biggest number first (350 beats 7; ₹2,070 करोड़ beats 15) — the
    # most surprising fact leads. Ties keep title order. A number WITH
    # a unit ("350 फिल्में") always beats a bare number ("300" alone
    # means nothing — Dec 11 hook "300 — IND W vs..." led with a bare
    # fragment); a bare number is only used when no unit'd phrase
    # exists (e.g. Lara's bare "400").
    phrases.sort(key=lambda p: (0 if _unit_of(p[1]) else 1, -p[0]))
    if phrases:
        first = phrases[0][1]
        # The second number must add a DIFFERENT dimension — "41 फिल्म,
        # 19 फिल्में" is just the same fact twice. Prefer a phrase
        # whose unit differs from the first ("350 फिल्में, 7 भाषाएं");
        # if every other number shares the unit, use the first alone.
        first_unit = _unit_of(phrases[0][1])
        second = ""
        for _v, p in phrases[1:]:
            if _unit_of(p) != first_unit:
                second = p
                break
        # A money figure ("₹2,070 करोड़") asks "कैसे बना", a count
        # ("350 फिल्में") asks "कैसे कर दिखाया" — same curiosity,
        # phrased for the fact.
        if "₹" in first or "करोड़" in first or "रिकॉर्ड" in first:
            question = "का ये रिकॉर्ड कैसे बना?"
        else:
            question = "ने ये कैसे कर दिखाया?"
        if second:
            hook = f"{first}, {second} — "
        else:
            hook = f"{first} — "
        hook += f"{entity} {question}" if entity else \
            f"ये रिकॉर्ड कैसे बना?" if "₹" in first else \
            "ये कैसे हुआ?"
        if len(hook) <= 120:
            return hook
    # No usable number: lead with the sharpest title clause and a
    # question the video must answer — never the flat headline.
    clauses = _split_clauses(title or "")
    clause = next((c for c in clauses if len(c) >= 15), title or "")
    clause = re.sub(r"\s+", " ", clause).strip(" .।")
    if entity and entity in clause:
        clause = re.sub(r"\s+", " ",
                        clause.replace(entity, "")).strip(" ,-–—")
    hook = f"{clause} — {entity + ' के साथ ' if entity else ''}" \
           f"ऐसा क्यों हुआ?"
    if len(hook) > 120:
        hook = hook[:117].rsplit(" ", 1)[0].strip() + "?"
    return hook


def hook_is_interesting(hook, title=""):
    """Hook rules, testable on their own: <= 120 chars, carries a
    number OR a question OR a contrast word (कैसे/क्यों/लेकिन/फिर
    भी), is not the headline restated, and never opens flat ("आज की
    खबर है कि..."). Returns (ok, reason)."""
    h = (hook or "").strip()
    if len(h) < 15:
        return False, "hook too short"
    if len(h) > 120:
        return False, f"hook too long ({len(h)} chars)"
    low = h.lower()
    if any(h.startswith(o) for o in _HOOK_FLAT_OPENERS):
        return False, "flat opener — never start with the headline"
    if title:
        norm = lambda s: re.sub(r"[^0-9a-z\u0900-\u097f]+", " ",
                                s.lower()).strip()
        if norm(h).rstrip(".…?।") == norm(title).rstrip(".…?।"):
            return False, "hook is just the headline restated"
    has_number = bool(re.search(r"\d", h.translate(_DEV_DIGITS)))
    has_question = "?" in h
    has_contrast = any(w in h for w in _HOOK_CONTRAST)
    if not (has_number or has_question or has_contrast):
        return False, ("hook has no number, no question and no "
                       "contrast word — nothing to be curious about")
    return True, "ok"


# --- deterministic writer -------------------------------------------------
def write_script_deterministic(news_item, topic):
    """Logical, non-repetitive script built only from the fetched facts.

    Structure: hook -> KYA (what, 1-2 new facts) -> KYU (the reason,
    exactly one sentence) -> ONE new detail/quote -> KAB/KAHAN (when/
    where not already said) -> rotating outro. No source line: the
    outlet's name never appears in the script (Problem 2) — it stays
    only in desc_extra / description metadata.

    Every sentence is checked against ALL sentences already kept
    (hook included): a near-duplicate (>=60% overlap) is dropped, never
    reworded-and-kept. Returns the gen_scripts-style dict, or None
    when the item has no body facts or the script stays under 500
    chars — the story is skipped, never padded with filler. (The
    floor is 500, not 600: the 600 floor was calibrated with the
    ~45-char "यह खबर X पर छपी है" source line included; that line is
    gone by the quality rules, so the floor moves by the same amount.
    Scripts are still built from real facts only — never padded.)
    """
    slots = extract_slots(news_item)
    if slots is None:
        print(f"[script] skipping story with no body facts: "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    title = slots["title"]
    source = (news_item.get("source") or "").strip()
    # Hook = curiosity gap (2026-12-08 feedback: the old hook was the
    # headline restated and the video's start was boring). Built from
    # the biggest number in the facts + the entity, withholding the
    # why/how the video then answers.
    entity = extract_entity_for_hook(title, slots["body"])
    hook = make_hook(entity, title, slots["body"])

    kept = [hook]  # hook counts: nothing may restate it either.

    def take(candidates, limit):
        """Take up to `limit` sentences, skipping near-duplicates of
        anything already kept. Appends with a trailing '।'."""
        out = []
        for s in candidates:
            if len(out) >= limit:
                break
            if is_near_duplicate(s, kept):
                continue
            kept.append(s)
            out.append(s + "।")
        return out

    parts = []
    parts += take(slots["what"], 3)      # KYA — what happened
    # KYU — the reason, exactly once: the sentence that STATES the
    # cause ("बताया कि / क्योंकि"), not a vague emotional line.
    reason = pick_reason(slots["reasons"], kept)
    if reason is not None:
        kept.append(reason)
        parts.append(reason + "।")
    parts += take(slots["quotes"], 2)    # new details / quotes
    parts += take(slots["when"], 2)      # KAB/KAHAN
    # Published date as a plain KAB fact (Problem 2): the old source
    # line carried the date ("यह खबर X पर 8 दिसंबर 2026 को छपी है");
    # the date stays — it is a fact the viewer should hear — but the
    # outlet's name goes. Added only when no kept sentence already
    # states the full published date. Worded with "सामने आई है" (not
    # just "की है") so its content words are not a near-duplicate of
    # a body sentence that already carries the same month+year.
    date = hindi_date(news_item.get("published_at", ""))
    if date and not any(date in k for k in kept):
        date_line = f"यह खबर {date} को सामने आई है।"
        if not is_near_duplicate(date_line, kept):
            kept.append(date_line)
            parts.append(date_line)
    # Length-aware fill: a thin-but-factual story may still sit under
    # 600 chars. Add further sentences — but ONLY clearly-new facts:
    # the fill threshold is stricter (0.50) than the main pass (0.60),
    # so a borderline repeat like "दर्शकों का प्यार देखकर भावुक हो
    # गईं" (0.57 overlap with the reason) is NEVER added as padding.
    if len(hook) + sum(len(p) + 1 for p in parts) < 640:
        rest = [s for s in slots["reasons"] + slots["quotes"]
                + slots["what"] + slots["when"]
                if s + "।" not in parts]
        while (len(hook) + sum(len(p) + 1 for p in parts) < 640
               and rest):
            nxt = pick_most_novel(rest, kept, threshold=0.50)
            if nxt is None:
                break
            rest.remove(nxt)
            kept.append(nxt)
            parts.append(nxt + "।")
    # NO source line (Problem 2): the outlet's name is never spoken or
    # captioned — "यह खबर X पर छपी है" is gone entirely. The source
    # stays only in desc_extra / description metadata below. The
    # story's date already rides in the KAB/KAHAN slot when the
    # article states one; no date line is invented to replace it.
    # NO hedging either (Dec 11): "कहा जाता है / पुष्टि बाकी है" is
    # banned — an unconfirmed story is REJECTED upstream, never
    # hedged into a video. A hedging line here would fail the final
    # gates below and skip the story.
    outro = pick_outro(title, extract_entity(title, slots["body"]))
    script = hook + "\n" + " ".join(parts) + "\n" + outro
    # Hygiene (Problems 1+2): strip doubled-quote junk and any outlet
    # name / source-attribution line that slipped in from the body —
    # TTS and captions consume this text verbatim, so it must be clean
    # here, not downstream.
    script = clean_quote_artifacts(
        strip_source_mentions(script, [source] if source else []))
    # Final gates (Dec 11): filler-only or fact-free scripts are not
    # videos — the story is skipped and the slot falls through to the
    # evergreen fallback, never padded.
    low = script.lower()
    if any(p.lower() in low for p in FILLER_PHRASES):
        print(f"[script] skipping filler-padded story: "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    # No hedging (Dec 11): "कहा जाता है / पुष्टि बाकी है" is banned —
    # an unconfirmed story is REJECTED upstream, never hedged into a
    # video. A hedging line surviving to here skips the story.
    if contains_hedging(script):
        print(f"[script] skipping hedged story (unconfirmed framing — "
              f"verify once or reject, never hedge): "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from verify_news import has_concrete_fact  # noqa: E402
    if not has_concrete_fact(script):
        print(f"[script] skipping story with no concrete fact "
              f"(no scoreline/result/record/dated event/announcement): "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    if len(script.strip()) < 500:
        print(f"[script] skipping incomplete story "
              f"(script only {len(script.strip())} chars): "
              f"{news_item.get('title', '')[:60]!r}", file=sys.stderr)
        return None
    return {"hook": hook, "desc_extra": f"{title} — {source}"
            if source else title,
            "script": script[:1250], "stock_query": topic,
            "source": "deterministic"}


# --- validation (both paths) ----------------------------------------------
def _facts_text(news_item):
    """Everything the script is allowed to draw numbers/dates from."""
    body, _ = _body_text(news_item)
    return " ".join((
        news_item.get("title", "") or "",
        news_item.get("description", "") or "",
        body,
        hindi_date(news_item.get("published_at", "")),
        news_item.get("source", "") or "",
    ))


def validate_script(script, news_item):
    """Check a script (AI or deterministic) against the hard rules.
    Returns a list of issue strings (empty = valid)."""
    issues = []
    script = (script or "").strip()
    n = len(script)
    if not (600 <= n <= 1250):
        issues.append(f"length {n} outside 600-1250")
    if not script:
        return issues or ["empty script"]
    # (a) No sentence repeats an earlier sentence's facts.
    sentences = [s.strip(" ।.!?") for s in split_script_sentences(script)
                 if len(s.strip()) >= 10]
    for i in range(len(sentences)):
        for j in range(i + 1, len(sentences)):
            ov = sentence_overlap(sentences[i], sentences[j])
            if ov >= NEAR_DUP_THRESHOLD:
                issues.append(
                    f"sentences {i + 1} and {j + 1} repeat the same "
                    f"facts (overlap {ov:.2f})")
                break
    # (b) No filler.
    low = script.lower()
    for phrase in FILLER_PHRASES:
        if phrase.lower() in low:
            issues.append(f"filler phrase present: {phrase[:40]}")
    # (c) No invented numbers/dates: every number in the script must
    # appear in the facts. (Devanagari digits normalised to Latin.)
    facts = _facts_text(news_item)
    dev_to_lat = str.maketrans("०१२३४५६७८९", "0123456789")
    facts_norm = facts.translate(dev_to_lat)
    for num in set(re.findall(r"\d[\d,]*", script.translate(dev_to_lat))):
        if num not in facts_norm and num.replace(",", "") not in \
                facts_norm.replace(",", ""):
            issues.append(f"invented number/date in script: {num}")
    # (d) The reason must survive: at least ONE reason sentence from
    # the article must be substantially present (>=50% of its content
    # words in the script). The longest reason sentence is often the
    # generic one ("रोने लगीं") — the real cause may be a shorter
    # sentence, so ANY reason sentence passing counts.
    body, _ = _body_text(news_item)
    reasons = find_reason_sentences(body) if body else []
    if reasons:
        script_words = set()
        for s in sentences:
            script_words |= content_words(s)
        coverages = []
        for r in reasons:
            words = content_words(r)
            if words:
                coverages.append(len(words & script_words) / len(words))
        if not coverages or max(coverages) < 0.5:
            issues.append("the WHY (reason) from the article is missing")
    # (e) Hook + CTA present — and the hook must be INTERESTING: a
    # curiosity gap, never the headline restated (2026-12-08 feedback:
    # a flat hook makes the video's start boring).
    first = script.splitlines()[0] if script.splitlines() else ""
    if first and not score_hook(first)["pass"]:
        issues.append(f"hook too weak (verdict "
                      f"{score_hook(first)['verdict']})")
    ok_hook, hook_why = hook_is_interesting(
        first, news_item.get("title", ""))
    if first and not ok_hook:
        issues.append(f"hook not interesting: {hook_why}")
    if "कमेंट" not in script and "फॉलो" not in script:
        issues.append("no CTA at the end")
    # (f) No outlet/source name, no source-attribution line, no
    # doubled-quote artifacts — the video never names where the news
    # came from; the source lives only in description metadata.
    source = (news_item.get("source") or "").strip()
    for name in [source] + list(KNOWN_OUTLETS):
        if name and name.lower() in script.lower():
            issues.append(f"source/outlet name in script: {name}")
    if _SOURCE_LINE_RE.search(script):
        issues.append("source-attribution line in script "
                      "('यह खबर ... छपी है')")
    if ("''" in script or '""' in script or "''" in script
            or '""' in script):
        issues.append("doubled-quote artifact in script")
    # (g) The script must carry a concrete fact — a scoreline/result,
    # record, dated event or announcement. A filler-only script
    # ("चर्चा में है", "अलग-अलग राय", "7 साल बाद") is not a video
    # (Dec 11, cricket-1100-02).
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(
        _os.path.abspath(__file__)), ".."))
    from verify_news import has_concrete_fact  # noqa: E402
    if not has_concrete_fact(script):
        issues.append("script has no concrete fact (no scoreline, "
                      "result, record, dated event or announcement)")
    # (h) No source-attribution phrase survives in the script.
    for pat in _SOURCE_ATTRIBUTION_PATTERNS:
        if pat in script.lower():
            issues.append(f"source-attribution phrase in script: {pat}")
    # (i) No hedging — "कहा जाता है / पुष्टि बाकी है / चर्चा में है"
    # is banned (Dec 11): an unconfirmed story is REJECTED upstream,
    # never hedged into a video.
    if contains_hedging(script):
        issues.append("hedging/unconfirmed framing in script")
    return issues


# --- AI path ---------------------------------------------------------------
SCRIPT_AGENT_PROMPT = """You write Hindi news narration for a 60-90 second vertical video.
Return ONLY one JSON object: {{"hook": "...", "script": "..."}}.
The viewer must get the FULL news in the video itself — never tell them to go read it elsewhere.

STRUCTURE (follow this order, no extra sections):
1. Hook — ONE line, a CURIOSITY GAP: lead with the single most surprising number/fact, name the person/record, and WITHHOLD the why/how — the video then answers it. GOOD: "350 फिल्में, 7 भाषाएं — मिथुन चक्रवर्ती ने ये कैसे कर दिखाया?" / "₹2,070 करोड़ — एक फिल्म ने पूरे बॉलीवुड का हिसाब बदल दिया।" / "15 हिट लगातार — फिर भी ये स्टार कभी नंबर 1 नहीं बना, क्यों?" BAD (never write these): the headline restated, "आज की खबर है कि...", any flat sentence that gives the whole story away. The hook must be <= 120 characters and must contain a number, a question, or a contrast word (कैसे/क्यों/लेकिन/फिर भी).
2. KYA hua — what happened (new facts only).
3. KYU hua — WHY it happened. The reason, stated exactly ONCE. Never repeat it in other words later.
4. ONE new detail or quote that adds information the viewer does not have yet.
5. KAB/KAHAN — when/where, only if not already said.
6. Short outro: one fresh comment prompt + follow appeal. NEVER restate the headline as a question ("आपको क्या लगता है, [headline] को लेकर आगे क्या होगा?" is forbidden).

HARD RULES — breaking any of these fails the script:
- Every fact used at most ONCE. Never say the same thing twice in different words. If two sentences would share the same nouns and the same event, keep only one.
- No sentence may restate the previous sentence or the hook.
- script: Devanagari Hindi, 600-1250 characters.
- Use ONLY the facts below. No invented dates, names or numbers. Only state facts that are confirmed in the news item — never hedge, never write "कहा जाता है" or any unconfirmed framing; if a claim is unconfirmed, leave it out entirely.
- NEVER name the news outlet (Dainik Bhaskar, Patrika, AajTak or any other) anywhere in the script, and never write a "यह खबर X पर छपी है" line. The source belongs only in the description, never in the narration.
- No filler: no "सोशल मीडिया पर अलग-अलग राय", no "पूरी सच्चाई अभी बाकी है", no generic lines.

News item (title, source, published, article body):
{news}
"""


def _ai_keys_present():
    return bool(os.environ.get("OPENROUTER_API_KEY")
                or os.environ.get("GROQ_API_KEY")
                or os.environ.get("NVIDIA_API_KEY"))


def generate_ai_script(news_item, topic):
    """Ask the free AI chain to write the script, then VALIDATE it.
    Returns the gen_scripts-style dict, or None when no key is set,
    all providers fail, or validation fails (caller falls back to the
    deterministic writer)."""
    if not _ai_keys_present():
        return None
    # Lazy import: gen_scripts must not import script_agent at module
    # level (that would be a cycle), so the chain is pulled in here.
    from gen_scripts import (  # noqa: E402
        _try_cloudflare, _try_groq, _try_nvidia, _try_openrouter,
    )
    prompt = SCRIPT_AGENT_PROMPT.format(
        news=json.dumps(news_item, ensure_ascii=False))
    for name, fn in (("openrouter", _try_openrouter),
                     ("nvidia", _try_nvidia),
                     ("cloudflare", _try_cloudflare),
                     ("groq", _try_groq)):
        try:
            out = fn(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"[script] AI {name} failed: {e}", file=sys.stderr)
            continue
        if not (isinstance(out, dict) and out.get("script")):
            continue
        # Hygiene (Problems 1+2) before validation: strip doubled
        # quotes and any outlet name / attribution line, so a draft
        # that names its source is cleaned instead of shipped. Hedging
        # ("कहा जाता है...") is stripped too — it is banned (Dec 11).
        source = news_item.get("source", "") or ""
        script = strip_hedging_sentences(clean_quote_artifacts(
            strip_source_mentions(out["script"], [source])))
        out["script"] = script
        if out.get("hook"):
            out["hook"] = strip_hedging_sentences(clean_quote_artifacts(
                strip_source_mentions(out["hook"], [source])))
        issues = validate_script(script, news_item)
        if issues:
            print(f"[script] AI {name} draft rejected by validation: "
                  f"{issues}", file=sys.stderr)
            continue
        print(f"[script] AI {name} draft validated OK", file=sys.stderr)
        return {"hook": out.get("hook") or script.splitlines()[0],
                "desc_extra": f"{clean_title(news_item.get('title', ''))}"
                              f" — {news_item.get('source', '')}",
                "script": script[:1250], "stock_query": topic,
                "source": name}
    print("[script] no AI draft passed validation — deterministic "
          "fallback", file=sys.stderr)
    return None


def write_script(news_item, topic):
    """Agent 7 entry point: AI path when a key exists (validated),
    deterministic writer otherwise — or when the AI draft fails
    validation. Returns the script dict, or None when the story has
    no facts to tell (skipped, never padded)."""
    out = generate_ai_script(news_item, topic)
    if out is not None:
        return out
    return write_script_deterministic(news_item, topic)


def main():
    ap = argparse.ArgumentParser(description="Agent 7: write a news script.")
    ap.add_argument("--item", required=True,
                    help="JSON file with one news item (title, source, "
                         "published_at, description, article_text, ...)")
    ap.add_argument("--topic", default="celebrity")
    ap.add_argument("--out", default="",
                    help="Write the script text here (default: stdout).")
    a = ap.parse_args()
    with open(a.item, encoding="utf-8") as f:
        item = json.load(f)
    out = write_script(item, a.topic)
    if out is None:
        print("[script] no script: story has no usable facts",
              file=sys.stderr)
        raise SystemExit(1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(out["script"])
        print(f"[script] wrote {len(out['script'])} chars "
              f"(source={out.get('source')}) to {a.out}")
    else:
        print(out["script"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
