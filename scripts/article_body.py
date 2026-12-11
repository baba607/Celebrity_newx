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
)

# Related-article sidebar leads glued onto a sentence ("MORE: Are
# Smriti Mandhana and Harmanpreet Kaur at odds") — off-story link
# headings, never body text.
_SIDEBAR_LEAD_RE = re.compile(
    r"^\s*(more|read more|also read|read also|related)\s*:", re.I)


def _is_junk_sentence(sentence):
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
    out = []
    protected = text.replace("...", "\u0001")
    for part in re.split(r"[।.!?]+\s*", protected):
        s = re.sub(r"\s+", " ", part.replace("\u0001", "..."))
        s = s.strip(" .।, '\"‘’“”")
        if len(s) < 15 or s in out:
            continue
        s = _strip_junk_prefix(s)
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
