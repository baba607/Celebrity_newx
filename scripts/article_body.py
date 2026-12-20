#!/usr/bin/env python3
"""Fetch the FULL article body behind a news item — not just the headline.

Why this module exists: Google News RSS descriptions are mostly the
title repeated, so scripts built from RSS alone can only say WHAT the
headline says — never WHY it happened. Viewers must get the full news
in the video itself, never be sent elsewhere to find out.

How a story's body is found, in order:
  1. The item's own URL (works for direct publisher links, e.g. BBC
     Hindi backup feeds). Google News CBMi links (news.google.com)
     can NOT be resolved server-side — they serve a JS app page with
     no publisher URL inside — so they are skipped fast, not fetched.
  2. The other sources carrying the same story (verify_news dedup
     groups already collect them as `evidence_urls`).
  3. Bing News RSS search for the headline — its result links embed
     the direct publisher URL in the `url=` query parameter, which
     we extract and fetch. Free, no key.

Any fetch failure (paywall, 403, timeout, JS-only page) returns "" —
the caller must then SKIP the story, never pad a video from a bare
headline. Stdlib only.
"""
import html
import re
import urllib.parse
import urllib.request

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# Sentences matching these are navigation / ads / boilerplate, never
# article body — dropped even when they survive paragraph extraction.
_BOILERPLATE = (
    "ई-पेपर", "इंस्टॉल ऐप", "install app", "get app", "sign in",
    "log in", "subscribe now", "सब्सक्राइब करें", "follow us",
    "होम", "e-paper", "advertisement", "विज्ञापन",
)

# Words that mark a sentence as explaining WHY something happened.
REASON_MARKERS = (
    "क्योंकि", "इसलिए", "इसीलिए", "वजह", "कारण", "के चलते",
    "की वजह से", "सुनकर", "देखकर", "के बाद", "इसी वजह",
)

# Words that mark a sentence as someone saying / doing something.
QUOTE_MARKERS = (
    "ने कहा", "बोलीं", "बोले", "ने बताया", "कहा कि", "के मुताबिक",
    "ने कहा कि", "बताया कि",
)

# Hedging / unconfirmed framing — BANNED from every script, title and
# description (Anil, Dec 11 — supersedes the old balanced DEVELOPING
# framing). Verify once; if a story checks out, state it directly as
# fact; if it cannot be verified, REJECT the story — never hedge it
# into a video with "कहा जाता है..." or any of these.
HEDGE_PHRASES = (
    "कहा जाता है",
    "पुष्टि अभी बाकी", "पुष्टि बाकी",
    "पूरी पुष्टि अभी", "पूरी पुष्टि बाकी",
    "चर्चा में है", "चर्चा में चल रही",
    "अटकलें", "अटकल",
    "अपुष्ट",
    "पक्की खबर नहीं",
    "पूरी सच्चाई अभी सामने आनी बाकी",
)


# --- abbreviation-aware sentence splitting (Dec 14) -------------------
# "पी. जयराज" / "P. Jairaj" / "डॉ. शर्मा": the period after an initial
# or title abbreviation is NOT a sentence end. The naive splitter cut
# the Dec 14 evergreen headline to "70 साल — पी." and fed TTS/detail
# lines the same fragments. Abbreviation periods (and decimal points
# like 9.58) are protected before splitting and restored after.
_ABBREV_DOT = "\u0003"
_DEV_ABBREVS = {"डॉ", "श्री", "प्रो", "पं", "कु", "मो", "मु", "सौ",
                "चौ", "स्व", "पू", "मा"}
# Single-base-letter words that END Hindi sentences — never protect.
_DEV_SENTENCE_ENDERS = {"है", "हैं", "था", "थी", "थे", "हो", "न", "ना",
                        "तो", "भी", "ही", "या", "वे", "ये", "वो", "जो"}
_LATIN_ABBREVS = {"mr", "mrs", "ms", "dr", "st", "sr", "jr", "prof",
                  "vs", "etc", "eg", "ie", "no", "fig", "approx"}
# Devanagari combining marks (matras, virama, nukta, anusvara...) —
# a token with ONE base letter ("पी" = प + ी) is an initial.
_DEV_COMBINING = set(range(0x0900, 0x0904)) | set(range(0x093A, 0x094E)) \
    | {0x094D, 0x0951, 0x0952, 0x0953, 0x0954, 0x0962, 0x0963, 0x0902,
       0x0903, 0x093C}


def _is_abbrev_token(token):
    if not token:
        return False
    if token.isascii():
        return len(token) == 1 or token.lower() in _LATIN_ABBREVS
    if token in _DEV_ABBREVS:
        return True
    if token in _DEV_SENTENCE_ENDERS:
        return False
    base = [c for c in token if ord(c) not in _DEV_COMBINING]
    return len(base) == 1


def protect_abbreviations(text):
    """Replace abbreviation/decimal periods with a placeholder so a
    sentence splitter cannot cut there. Restore with
    restore_abbreviations()."""
    text = re.sub(r"(\d)\.(\d)", r"\1" + _ABBREV_DOT + r"\2", text or "")

    def _sub(m):
        token = m.group(1)
        return token + _ABBREV_DOT if _is_abbrev_token(token) else m.group(0)
    return re.sub(r"([A-Za-z\u0900-\u097F]+)\.(?=\s|$)", _sub, text)


def restore_abbreviations(text):
    return (text or "").replace(_ABBREV_DOT, ".")


def split_script_sentences(text):
    """Split a script into sentences, keeping terminal punctuation.
    Abbreviation-aware: "70 साल — पी. जयराज ने ये कैसे कर दिखाया? अगली
    पंक्ति।" is TWO sentences, never "70 साल — पी." + fragment. This is
    THE splitter for headlines, detail lines and TTS sentences."""
    protected = protect_abbreviations((text or "").strip())
    parts = [restore_abbreviations(s).strip()
             for s in re.split(r"(?<=[।.!?])\s+", protected)]
    return [s for s in parts if s]


def contains_hedging(text):
    """True when the text carries any unconfirmed framing."""
    low = (text or "").lower()
    return any(p.lower() in low for p in HEDGE_PHRASES)


def strip_hedging_sentences(text):
    """Drop every sentence carrying unconfirmed framing. Line
    structure is preserved (one sentence per line is kept as-is)."""
    out = []
    for line in (text or "").splitlines():
        sents = split_script_sentences(line)
        kept = [s for s in sents if not contains_hedging(s)]
        if kept:
            out.append(" ".join(kept))
    return "\n".join(out)


def is_google_news_url(url):
    """Google News CBMi links cannot be resolved to the publisher
    article server-side — the token is opaque and the page is a JS
    app. Never waste a fetch on one."""
    return "news.google.com" in (url or "")


def _clean_text(raw):
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_boilerplate(sentence):
    low = sentence.lower()
    if len(sentence) < 15:
        return True
    return any(b.lower() in low for b in _BOILERPLATE)


def extract_body_text(html_str):
    """Article body from raw HTML. Paragraphs first (real article
    text lives in <p> tags); falls back to all visible text. Returns
    clean plain text, boilerplate dropped."""
    if not html_str:
        return ""
    raw = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ",
                 html_str, flags=re.S | re.I)
    paras = re.findall(r"<p[^>]*>(.*?)</p>", raw, flags=re.S | re.I)
    chunks = []
    for p in paras:
        t = _clean_text(p)
        if len(t) >= 40 and not _is_boilerplate(t):
            chunks.append(t)
    if chunks:
        return " ".join(chunks)
    # No usable <p> text (JS-rendered page, AMP, etc.): whole page.
    text = _clean_text(re.sub(
        r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html_str,
        flags=re.S | re.I))
    return text


def fetch_article(url, timeout=15, max_chars=3000):
    """Fetch one article body. "" on ANY failure — paywall, 403,
    timeout, Google News link, non-HTML, or too little body text."""
    if not url or is_google_news_url(url):
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            if "text/html" not in ctype and "text/plain" not in ctype:
                return ""
            raw = resp.read(400000).decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 - any fetch failure -> no body
        return ""
    text = extract_body_text(raw)
    if len(text) < 200:
        return ""
    return text[:max_chars]


def fetch_first(urls, timeout=15, max_chars=3000):
    """Try each URL in order; return (text, url_used) for the first
    one that yields a real body, else ("", "")."""
    for url in urls or []:
        if not url:
            continue
        text = fetch_article(url, timeout=timeout, max_chars=max_chars)
        if text:
            return text, url
    return "", ""


def bing_search_urls(query, limit=3, timeout=15):
    """Direct publisher URLs for a headline via Bing News RSS (free,
    no key). Bing result links embed the publisher URL in the `url=`
    query parameter — extract it. Returns a list of direct URLs.

    Bing's RSS is sometimes malformed XML, so items are parsed with
    regex, not an XML parser."""
    if not query:
        return []
    q = urllib.parse.quote(query.strip()[:160])
    url = f"https://www.bing.com/news/search?q={q}&format=rss"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
        raw = urllib.request.urlopen(req, timeout=timeout).read().decode(
            "utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 - search down -> no second source
        return []
    out = []
    for item in re.findall(r"<item>(.*?)</item>", raw, flags=re.S):
        m = re.search(r"<link>(.*?)</link>", item, re.S)
        if not m:
            continue
        link = html.unescape(m.group(1)).strip()
        parsed = urllib.parse.urlparse(link)
        qs = urllib.parse.parse_qs(parsed.query)
        direct = (qs.get("url") or [None])[0]
        if direct:
            direct = urllib.parse.unquote(direct)
            if direct.startswith("http") and direct not in out:
                out.append(direct)
        if len(out) >= limit:
            break
    return out


def _query_variants(title):
    """Search-query variants for a (possibly RSS-truncated) headline.

    RSS truncates long titles mid-word ("...पर भ..."), and the dangling
    fragment poisons the search — Bing returns zero URLs for it.
    So try shorter, cleaner variants in order until one yields URLs:
      (a) full title (trailing " - Source" stripped),
      (b) the part before the first ":" / "—" / ";" (the main clause),
      (c) the first 8 words.
    Verified live: (b)/(c) "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा
    कपूर" finds the Patrika article; the full truncated title finds
    nothing. Cutting at "..." alone does NOT work — the "भ" fragment
    survives — so it is deliberately not a variant."""
    base = re.sub(r"\s+[-–—]\s+[^-–—]{2,40}$", "",
                  (title or "").strip())
    variants = []
    for v in (base,
              re.split(r"[:—;]", base, maxsplit=1)[0].strip(),
              " ".join(base.split()[:8])):
        if v and v not in variants:
            variants.append(v)
    return variants


def resolve_body(item, timeout=15, max_chars=3000, bing_fallback=True):
    """Find the full story for one news item. Tries, in order:
    the item's own URL, the other sources carrying the same story
    (`evidence_urls` from verify_news dedup), then a Bing News search
    for the headline. Returns a dict with article_text ("" when no
    source yielded a body), article_url, article_fetched, tried."""
    urls = []
    for key in ("url",):
        if item.get(key):
            urls.append(item[key])
    for u in item.get("evidence_urls") or []:
        if u and u not in urls:
            urls.append(u)
    text, used = fetch_first(urls, timeout=timeout, max_chars=max_chars)
    tried = list(urls)
    if not text and bing_fallback:
        for query in _query_variants(item.get("title") or ""):
            for u in bing_search_urls(query, limit=3, timeout=timeout):
                tried.append(u)
                text = fetch_article(u, timeout=timeout, max_chars=max_chars)
                if text:
                    used = u
                    break
            if text:
                break
    return {"article_text": text, "article_url": used,
            "article_fetched": bool(text), "tried_urls": tried}


# Sentence-level junk: photo credits, related-article link headings,
# "read also" pointers, English SEO slugs that leak into <p> text, and
# site navigation / engagement prompts (Dec 11: the IND W preview
# article's "Add as Preferred Source", "Head to the comments section"
# and "MORE:" sidebar lines were read aloud as news).
_JUNK_PATTERNS = (
    "फोटो सोर्स", "photo source", "photo credit", "image credit",
    "review:", "ये भी पढ़ें", "यह भी पढ़ें", "read also",
    "also read", "इंस्टॉल ऐप", "get app",
    "preferred source", "as a preferred source", "clicking here",
    "click here", "head to the comments", "share your opinion",
    "share your views", "on our socials", "visit facebook",
    "visit instagram", "visit x (twitter)", "visit our socials",
    "originally appeared on", "gmt on", "on all four days",
    "give us your views", "share your views on our",
    "live coverage will be available", "tv and streaming options",
    "turn on notifications", "stay up to date",
    "enable notifications", "allow notifications",
    "download our app", "install our app",
    "sign up for our newsletter", "subscribe to our newsletter",
)

# Related-article sidebar leads glued onto a sentence ("MORE: Are
# Smriti Mandhana and Harmanpreet Kaur at odds") — off-story link
# headings, never body text.
_SIDEBAR_LEAD_RE = re.compile(
    r"^\s*(more|read more|also read|read also|related)\s*:", re.I)


# Scraped website code, never prose: JS/CSS fragments that leaked
# into run #16's description ("window। page_counter = 1; // infinte
# scroll arti…") and into an earlier script
# ("ArticleDetail_btn__kyzpi{padding:5px 25px 0;display:inline-flex..."
# ). A sentence carrying any of these is dropped, whatever language
# it is in — code markers never appear in real news prose.
_CODE_MARKERS = (
    "=", "//", "{", "}", "page_counter", "window।", "function(",
    "infinte", "btn__", "padding:", "display:", "border-radius",
    "text-transform", "align-items", "min-height", "color:#",
    "background:", "font-size", "scroll arti",
)


def is_code_fragment(sentence):
    """True when the sentence is scraped website code, not prose."""
    low = (sentence or "").lower()
    return any(m in low for m in _CODE_MARKERS)


def _cut_code_leak_at_ellipsis(text):
    """Cut a scraped JS/CSS leak at the ellipsis that truncates it.

    Dec 11: a real sentence is glued after the truncated leak
    ("page_counter = 1; // infinte scroll arti… भारत ने मैच जीता।").
    Without the cut, the whole unit is dropped as code and the real
    sentence is lost with it; with it, the leak is dropped and the
    real sentence survives.
    """
    return re.sub(r"(?:=|//|\{|page_counter|window|btn__|padding:)"
                  r"[^।.!?\n…]*?(?:…|\.\.\.)\s+", "। ", text or "")


def strip_code_fragments(text):
    """Drop every sentence carrying a code marker.

    A real sentence glued after a truncated leak survives (the leak
    is cut at its ellipsis first); a scraped JS word glued to the
    end of a real sentence ("...असलियत window।") is stripped and
    the sentence kept.
    """
    out = []
    for line in (text or "").splitlines():
        line = _cut_code_leak_at_ellipsis(line)
        sents = split_script_sentences(line)
        kept = []
        for s in sents:
            s = re.sub(r"\s+window$", "", s, flags=re.IGNORECASE)
            if not is_code_fragment(s):
                kept.append(s)
        if kept:
            out.append(" ".join(kept))
    return "\n".join(out)


def _is_junk_sentence(sentence):
    if is_code_fragment(sentence):
        return True
    low = sentence.lower()
    if any(p in low for p in _JUNK_PATTERNS):
        return True
    if _SIDEBAR_LEAD_RE.search(sentence.strip()):
        return True
    # Mixed junk: a sentence with SOME Devanagari but mostly Latin
    # letters is an English slug/nav line with Hindi words in it, not
    # body text. Pure-English sentences (0 Devanagari, e.g. an English
    # source article) are kept — they are real body text.
    letters = [c for c in sentence if c.isalpha()]
    dev = sum(1 for c in letters if "\u0900" <= c <= "\u097f")
    if letters and 0 < dev and dev / len(letters) < 0.4:
        return True
    # Dangling truncated quote: an opening quote with no close
    # ("एक्ट्रेस ने कहा, 'मैं बहुत ज्यादा...") is a cut-off fragment,
    # not a sentence.
    if sentence.count("'") % 2 == 1:
        return True
    if sentence.rstrip().endswith("..."):
        return True
    return False


def _strip_junk_prefix(sentence):
    """A related-article heading is often glued to a real sentence
    ("Eetha Movie Review: ... एक्ट्रेस ने कहा, 'मैं बहुत ज्यादा...'
    तभी एक दर्शक ने बताया..."). Cut the heading off and keep the
    real sentence after it instead of dropping the whole thing."""
    low = sentence.lower()
    for marker in ("review:", "ये भी पढ़ें", "यह भी पढ़ें",
                   "read also", "also read"):
        i = low.find(marker)
        if i >= 0:
            rest = sentence[i + len(marker):].strip(" :—-–")
            return rest if len(rest) >= 40 else ""
    return sentence


def split_sentences(text):
    """Split Hindi/English body text into sentences (>= 15 chars).

    "..." (ellipsis) never splits a sentence — it is part of a quote
    ("मैं बहुत ज्यादा..." stays one sentence) — EXCEPT when a
    discourse marker follows it ("... तभी ..."): that is a truncated
    quote glued to the next sentence, so the boundary IS split and
    the dangling quote fragment is dropped as junk. Junk sentences
    (photo credits, English slugs) are dropped; a junk heading glued
    to a real sentence is cut off and the real sentence kept."""
    text = (text or "")
    # "...' तभी ..." — the closing quote sits between the ellipsis
    # and the marker, so allow it in the pattern. No \b after the
    # marker: Python \b never fires after a Devanagari matra
    # (a combining mark is not \w), so it would silently never match.
    # Both "..." and the single-char ellipsis "…" are handled.
    text = re.sub(r"(?:\.\.\.|…)['’”\"]?\s+(तभी|इसके बाद|इसी दौरान|"
                  r"फिर|इस बीच|इसी बीच|इसके अलावा)",
                  r"। \1", text)
    # Dec 11: scraped JS/CSS leak truncated by an ellipsis with a real
    # sentence glued after it — cut at the ellipsis (shared helper).
    text = _cut_code_leak_at_ellipsis(text)
    out = []
    protected = protect_abbreviations(text.replace("...", "\u0001"))
    for part in re.split(r"[।.!?]+\s*", protected):
        s = re.sub(r"\s+", " ",
                   restore_abbreviations(part.replace("\u0001", "...")))
        s = s.strip(" .।, '\"‘’“”")
        if len(s) < 15 or s in out:
            continue
        s = _strip_junk_prefix(s)
        # Dec 11: scraped JS word glued to the end of a real sentence
        # ("...असलियत window।") — strip the word, keep the sentence.
        s = re.sub(r"\s+window$", "", s, flags=re.IGNORECASE)
        if len(s) >= 15 and s not in out and not _is_junk_sentence(s):
            out.append(s)
    return out


def find_reason_sentences(text):
    """Sentences explaining WHY — they carry a reason marker."""
    return [s for s in split_sentences(text)
            if any(m in s for m in REASON_MARKERS)]


def find_quote_sentences(text):
    """Sentences where someone says / does something."""
    return [s for s in split_sentences(text)
            if any(m in s for m in QUOTE_MARKERS)]


def has_body_facts(text):
    """True only when the body can support a complete video: at least
    2 sentences AND at least one of — a number/date, a reason marker,
    or a quote marker. A bare headline or one thin line fails."""
    sentences = split_sentences(text)
    if len(sentences) < 2:
        return False
    joined = " ".join(sentences)
    if re.search(r"\d", joined):
        return True
    return (any(m in joined for m in REASON_MARKERS)
            or any(m in joined for m in QUOTE_MARKERS))
