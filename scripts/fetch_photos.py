#!/usr/bin/env python3
"""Real celebrity photos from Wikimedia Commons — free licences only.

Why Commons and never Instagram/Facebook: photos on those platforms
are copyrighted and downloading them violates platform terms; this
channel already lost one Instagram account to risky methods. Commons
photos are freely licensed (CC-BY / CC-BY-SA / public domain) and
legal to reuse with credit.

Interface for make_video.py / stock_media.py (clean, no internals):

    from fetch_photos import get_photos
    photos = get_photos("Shraddha Kapoor", n=4)
    # -> [{"url": ..., "license": "CC BY 3.0", "author": "Bollywood Hungama",
    #      "title": "File:...", "width": 1080, "height": 1350,
    #      "timestamp": "2020-01-24T07:27:12Z"}, ...]

Rules:
* Only CC-BY, CC-BY-SA, CC0 and public-domain images are returned.
  Anything else (CC-BY-NC, CC-BY-ND, GFDL-only, "copyrighted",
  fair use, missing licence) is REJECTED.
* Only real photos: .jpg/.jpeg/.png, original at least 500 px wide,
  and titles containing "signature" (autographs, not photos) are skipped.
* Results are sorted newest-first, so recent event/appearance photos
  win over decade-old ones.
* Credit (photographer + licence) is returned with every photo and
  belongs in the video DESCRIPTION only — never burned on screen.
* When Commons has nothing usable, get_photos() returns [] and the
  caller must fall back to an AI-generated SCENE/background image
  (see ai_scene_prompt) — never a random stock photo passed off as
  the celebrity, and never an AI image of the celebrity's face.

Stdlib only. No network failure ever raises — [] on any error.
"""
import html
import re
import urllib.parse
import urllib.request
import json

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "CelebrityNewx/1.0 (https://github.com/baba607/Celebrity_newx)"

# Licence short-names (from Commons extmetadata LicenseShortName),
# normalised: lowercase, version numbers and spaces stripped.
# Accepted: CC-BY, CC-BY-SA, CC0, public domain. Everything else is out.
# Prefixes are compared hyphen/space-free ("cc by-sa" -> "ccbysa").
_ACCEPTED_LICENSE_PREFIXES = ("ccbysa", "ccby", "cc0")
_ACCEPTED_LICENSE_SUBSTRINGS = ("public domain",)


def _norm_license(raw):
    """Normalise a Commons LicenseShortName for comparison."""
    s = (raw or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def is_free_license(license_name):
    """True only for CC-BY / CC-BY-SA / CC0 / public domain.

    "CC BY-NC 4.0", "CC BY-ND", "GFDL", "Copyrighted" and fair-use
    strings all return False. A missing/empty licence is NOT free.
    """
    lic = _norm_license(license_name)
    if not lic:
        return False
    # Reject non-commercial / no-derivatives first: "cc by-nc" starts
    # with "cc by" but is not free for our use.
    if "nc" in lic.split() or "-nc" in lic or "nd" in lic.split() \
            or "-nd" in lic or "copyright" in lic \
            or "fair use" in lic or "all rights reserved" in lic:
        return False
    if any(sub in lic for sub in _ACCEPTED_LICENSE_SUBSTRINGS):
        return True
    # Compare with spaces AND hyphens removed: "CC BY-SA 3.0" -> "ccbysa30".
    compact = lic.replace(" ", "").replace("-", "")
    return any(compact.startswith(p) for p in _ACCEPTED_LICENSE_PREFIXES)


def _strip_html(raw):
    """extmetadata Artist is HTML ("<a href=...>Name</a>") — plain text."""
    text = re.sub(r"<[^>]+>", "", raw or "")
    return html.unescape(text).strip() or "Unknown"


_PHOTO_EXTS = (".jpg", ".jpeg", ".png")
# Minimum ORIGINAL width in px. Commons upscales small files to the
# requested thumbnail width (thumbwidth is always 1080), so the
# original width is the only honest quality signal. 500 keeps usable
# event photos (520/585 px Bollywood Hungama shots) and drops tiny
# 250-330 px ones that would look bad upscaled to a 1080-wide video.
_MIN_WIDTH = 500


def _is_photo(page, info):
    """Real photo, not a signature/logo/svg/diagram.

    The title carries the real extension (thumb URLs can carry query
    params, so their suffix is unreliable). Width is judged on the
    ORIGINAL file, because Commons upscales thumbnails.
    """
    title = (page.get("title") or "").lower()
    if "signature" in title:
        return False
    if not title.endswith(_PHOTO_EXTS):
        return False
    if (info.get("width") or 0) < _MIN_WIDTH:
        return False
    return True


def _get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def get_photos(query, n=4, fetch_limit=10):
    """Free-licence Commons photos for `query`, newest first.

    Returns a list of dicts: url (1080 px thumbnail), license
    (short name, e.g. "CC BY 3.0"), author (plain-text photographer
    credit), title, width, height, timestamp. [] when nothing usable
    is found or the API fails. Never raises.
    """
    if not query or not query.strip():
        return []
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": query.strip(), "gsrnamespace": 6,
        "gsrlimit": str(max(fetch_limit, n)),
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|timestamp",
        "iiurlwidth": "1080",
    }
    try:
        data = _get_json(COMMONS_API + "?" + urllib.parse.urlencode(params))
    except Exception as e:  # noqa: BLE001 - photos must never block a build
        print(f"[photos] Commons search failed for {query!r}: {e}")
        return []
    found = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        if not _is_photo(page, info):
            continue
        ext = info.get("extmetadata") or {}
        license_name = (ext.get("LicenseShortName") or {}).get("value", "")
        if not is_free_license(license_name):
            continue
        url = info.get("thumburl") or info.get("url")
        if not url:
            continue
        found.append({
            "url": url,
            "license": license_name.strip(),
            "author": _strip_html((ext.get("Artist") or {}).get("value", "")),
            "title": page.get("title", ""),
            "width": info.get("width"),
            "height": info.get("height"),
            "timestamp": info.get("timestamp", ""),
        })
    # Newest first: prefer recent event/appearance photos.
    found.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return _diversify(found)[:n]


def _diversify(photos):
    """Interleave photos by photographer so the first N are not all
    from one shoot: two CreativoCamaal portraits of Mithun from the
    same event look like ONE photo in the video. Round-robin by
    author, newest-first within each author — the video then visibly
    changes photo instead of showing near-identical frames."""
    by_author = {}
    order = []
    for p in photos:
        a = (p.get("author") or "Unknown").strip().lower()
        if a not in by_author:
            by_author[a] = []
            order.append(a)
        by_author[a].append(p)
    out = []
    idx = 0
    remaining = True
    while remaining:
        remaining = False
        for a in order:
            lst = by_author[a]
            if idx < len(lst):
                out.append(lst[idx])
                remaining = True
        idx += 1
    return out


def get_photos_from_category(category, n=4):
    """Free-licence photos from a Commons CATEGORY (not just title
    search): "Category:Mithun Chakraborty" holds event photos the
    text search misses. Same licence/photo rules as get_photos.
    Returns [] on any failure. Never raises."""
    if not category or not category.strip():
        return []
    title = category.strip()
    if not title.lower().startswith("category:"):
        title = "Category:" + title
    params = {
        "action": "query", "format": "json",
        "generator": "categorymembers", "gcmtitle": title,
        "gcmtype": "file", "gcmlimit": "20",
        "prop": "imageinfo", "iiprop": "url|size|extmetadata|timestamp",
        "iiurlwidth": "1080",
    }
    try:
        data = _get_json(COMMONS_API + "?" + urllib.parse.urlencode(params))
    except Exception as e:  # noqa: BLE001 - photos must never block a build
        print(f"[photos] Commons category failed for {title!r}: {e}")
        return []
    found = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        if not _is_photo(page, info):
            continue
        ext = info.get("extmetadata") or {}
        license_name = (ext.get("LicenseShortName") or {}).get("value", "")
        if not is_free_license(license_name):
            continue
        url = info.get("thumburl") or info.get("url")
        if not url:
            continue
        found.append({
            "url": url,
            "license": license_name.strip(),
            "author": _strip_html((ext.get("Artist") or {}).get("value", "")),
            "title": page.get("title", ""),
            "width": info.get("width"),
            "height": info.get("height"),
            "timestamp": info.get("timestamp", ""),
        })
    found.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return _diversify(found)[:n]


# --- related-entity queries -------------------------------------------------
# Word-based captures only: the name is 1-3 Devanagari/Latin words
# immediately before "(YYYY)" / "से डेब्यू" / "अवॉर्ड". A character
# class spanning \u0900-\u097F would swallow the danda "।" and glue
# the previous sentence onto the name ("डेब्यू किया था। डिस्को
# डांसर") — words separated by whitespace only cannot cross it.
_FILM_YEAR_RE = re.compile(
    r"((?:[\u0900-\u0963\u0966-\u097FA-Za-z]{2,}\s+){0,2}[\u0900-\u0963\u0966-\u097FA-Za-z]{2,})"
    r"\s*\(\d{4}\)")
_DEBUT_RE = re.compile(
    r"((?:[\u0900-\u0963\u0966-\u097FA-Za-z]{2,}\s+){0,2}[\u0900-\u0963\u0966-\u097FA-Za-z]{2,})"
    r"\s+से डेब्यू")
_AWARD_RE = re.compile(
    r"((?:[\u0900-\u0963\u0966-\u097FA-Za-z]{2,}\s+)?[\u0900-\u0963\u0966-\u097FA-Za-z]{2,})"
    r"\s+(?:अवॉर्ड|अवार्ड|Award)")
_QUOTED_RE = re.compile(r"'([^']{2,40})'")
# Leading words that are not part of a name — stripped after capture.
_RELATED_STRIP_RE = re.compile(
    r"^(ने|में|से|को|का|की|और|द्वारा|उन्हें|उसे|उनके|इस|उस|यह|ये|वह)\s+")


def related_queries_from_text(text):
    """Related-entity search queries from a script/record text, in
    priority order: quoted film names, films named with a year,
    debut film, awards. Deduped, max 6. These are SEARCH queries for
    Commons — the caller still enforces free licences."""
    out = []
    for m in _QUOTED_RE.finditer(text or ""):
        q = m.group(1).strip()
        if q and q not in out:
            out.append(q)
    for rx in (_FILM_YEAR_RE, _DEBUT_RE, _AWARD_RE):
        for m in rx.finditer(text or ""):
            q = re.sub(r"\s+", " ", m.group(1)).strip(" ,-–—")
            # Drop leading verbs/articles glued to the name.
            q = _RELATED_STRIP_RE.sub("", q)
            if len(q) >= 3 and q not in out:
                out.append(q)
    return out[:6]


def photo_credit_line(photos):
    """One description-only credit line for the photos used.

    Goes in the video DESCRIPTION (YouTube/FB/IG caption), never on
    screen. Returns "" when there are no photos to credit.
    """
    bits = []
    for p in photos or []:
        author = p.get("author") or "Unknown"
        lic = p.get("license") or "free licence"
        bits.append(f"{author} ({lic}, Wikimedia Commons)")
    if not bits:
        return ""
    return "Photos: " + "; ".join(bits) + "."


def ai_scene_prompt(topic):
    """Generic scene/background prompt for the AI-image fallback.

    Deliberately contains NO person's name and NO likeness request:
    when Commons has no real photo, the video gets a cinematic
    background (stage lights, theatre, stadium, red carpet) — never
    an AI face pretending to be the celebrity, and never a random
    stock photo passed off as them.
    """
    topic = (topic or "").lower()
    if "cricket" in topic or "मैच" in topic or "क्रिकेट" in topic:
        scene = "cricket stadium under floodlights at night"
    elif "wwe" in topic:
        scene = "wrestling arena with dramatic spotlights and crowd"
    else:
        scene = "Bollywood cinema red carpet with golden stage lights"
    return (f"{scene}, cinematic movie background, dramatic lighting, "
            "no people, no faces, no text, vertical 9:16")
