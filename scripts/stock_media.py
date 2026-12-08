#!/usr/bin/env python3
"""Visual fetching — Rahasya §8 priority, adapted for news.

Priority: (1) Wikimedia Commons real photos via image_query —
free licences only (CC-BY / CC-BY-SA / public domain, enforced by
scripts/fetch_photos.py; non-free images are rejected, never used),
(2) AI images — Agnes AI first (agnes-image-2.1-flash), then Pollinations,
(3) stock atmosphere clips from Pixabay, then Pexels, cropped to 1080x1920.
Every step is optional: no key / no network / no usable result -> the
caller falls back to generated slides. Never raise for a missing visual.
The AI fallback uses a generic scene prompt (no person's name, no
likeness); a random stock photo is never passed off as the celebrity.
"""
import json
import os
import re
import urllib.parse
import urllib.request

# Real photos come from scripts/fetch_photos.py: Wikimedia Commons,
# free licences only (CC-BY / CC-BY-SA / public domain), newest first.
# Never Instagram/Facebook — those images are copyrighted and
# downloading them violates platform terms.
try:
    from fetch_photos import get_photos, ai_scene_prompt, photo_credit_line
except ImportError:  # pragma: no cover - same dir on sys.path in practice
    get_photos = None
    ai_scene_prompt = lambda topic: (  # noqa: E731
        "cinematic movie background, dramatic lighting, no people, "
        "no faces, no text, vertical 9:16")
    photo_credit_line = lambda photos: ""  # noqa: E731

AGNES_URL = "https://apihub.agnes-ai.com/v1/images/generations"
POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
PIXABAY_URL = "https://pixabay.com/api/videos/"
PEXELS_URL = "https://api.pexels.com/videos/search"


def _get_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _download(url, dest, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "CelebrityNewx/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
        f.write(resp.read())
    return dest


def wikimedia_photos(image_query, dest_dir, limit=4):
    """Real photos from Wikimedia Commons — free licences ONLY.

    Delegates to fetch_photos.get_photos(): CC-BY / CC-BY-SA / public
    domain, newest first, with photographer + licence credit. Returns
    list of local paths. [] when Commons has nothing usable — the
    caller must NOT substitute a random stock photo as the celebrity.
    """
    if not image_query or get_photos is None:
        return []
    photos = get_photos(image_query, n=limit)
    out = []
    for p in photos:
        dest = os.path.join(
            dest_dir, "wiki_" + re.sub(r"[^A-Za-z0-9_-]", "_",
                                        p.get("title", "photo"))[:60] + ".jpg")
        try:
            out.append(_download(p["url"], dest))
        except Exception as e:  # noqa: BLE001
            print(f"[media] Wikimedia download failed: {e}")
    return out


def _wikimedia_with_meta(image_query, dest_dir, limit=4):
    """Commons photos as (local_paths, metadata_dicts). The metadata
    (title/author/licence) is needed to dedupe top-up photos and to
    build the description credit line. Returns ([], []) on failure."""
    if not image_query or get_photos is None:
        return [], []
    photos = get_photos(image_query, n=limit)
    out, metas = [], []
    for p in photos:
        dest = os.path.join(
            dest_dir, "wiki_" + re.sub(r"[^A-Za-z0-9_-]", "_",
                                        p.get("title", "photo"))[:60] + ".jpg")
        try:
            out.append(_download(p["url"], dest))
            metas.append(p)
        except Exception as e:  # noqa: BLE001
            print(f"[media] Wikimedia download failed: {e}")
    return out, metas


def wikimedia_photos_with_credits(image_query, dest_dir, limit=4):
    """Like wikimedia_photos, plus the description-only credit line.

    Returns (paths, credit_line). The credit goes in the video
    DESCRIPTION only, never on screen.
    """
    out, metas = _wikimedia_with_meta(image_query, dest_dir, limit)
    return out, photo_credit_line(metas)


def agnes_image(prompt, dest, model="agnes-image-2.1-flash"):
    """Agnes AI image generation (first AI choice). Returns path or ''."""
    key = os.environ.get("AGNES_API_KEY")
    if not key:
        return ""
    try:
        import requests
        r = requests.post(AGNES_URL, json={
            "model": model, "prompt": prompt, "size": "1024x1792",
        }, headers={"Authorization": f"Bearer {key}"}, timeout=90)
        r.raise_for_status()
        data = r.json()
        url = (data.get("data") or [{}])[0].get("url")
        if not url:
            return ""
        return _download(url, dest)
    except Exception as e:  # noqa: BLE001
        print(f"[media] Agnes AI failed: {e}")
        return ""


def pollinations_image(prompt, dest):
    """Pollinations fallback (no key needed). Returns path or ''."""
    try:
        url = POLLINATIONS_URL.format(prompt=urllib.parse.quote(prompt))
        return _download(url, dest)
    except Exception as e:  # noqa: BLE001
        print(f"[media] Pollinations failed: {e}")
        return ""


def stock_clips(stock_query, dest_dir, limit=2):
    """Stock atmosphere clips, Pixabay first then Pexels. Returns paths."""
    out = []
    pixabay_key = os.environ.get("PIXABAY_API_KEY")
    if pixabay_key and stock_query:
        try:
            url = (PIXABAY_URL + "?" + urllib.parse.urlencode({
                "key": pixabay_key, "q": stock_query, "per_page": limit,
                "video_type": "film", "safesearch": "true"}))
            data = _get_json(url)
            for hit in data.get("hits", [])[:limit]:
                videos = hit.get("videos", {})
                best = videos.get("large") or videos.get("medium") or {}
                if best.get("url"):
                    out.append(_download(best["url"],
                                         os.path.join(dest_dir, f"pixabay_{hit['id']}.mp4")))
        except Exception as e:  # noqa: BLE001
            print(f"[media] Pixabay failed: {e}")
    if not out:
        pexels_key = os.environ.get("PEXELS_API_KEY")
        if pexels_key and stock_query:
            try:
                data = _get_json(PEXELS_URL + "?" + urllib.parse.urlencode(
                    {"query": stock_query, "per_page": limit, "orientation": "portrait"}),
                    headers={"Authorization": pexels_key})
                for v in data.get("videos", [])[:limit]:
                    files = v.get("video_files") or []
                    portrait = [f for f in files if f.get("height", 0) > f.get("width", 0)]
                    best = (portrait or files)[0] if (portrait or files) else {}
                    if best.get("link"):
                        out.append(_download(best["link"], os.path.join(
                            dest_dir, f"pexels_{v['id']}.mp4")))
            except Exception as e:  # noqa: BLE001
                print(f"[media] Pexels failed: {e}")
    return out


def _ai_scene(topic, dest_dir):
    """One AI scene/background image (no face/likeness). '' on failure."""
    prompt = ai_scene_prompt(topic.get("image_query")
                             or topic.get("title", ""))
    dest = os.path.join(dest_dir, "ai_1.jpg")
    return agnes_image(prompt, dest) or pollinations_image(prompt, dest)


def _top_up_photos(photos, credit_photos, image_query, dest_dir, limit,
                   extra_queries, photo_queries=None):
    """Top up a thin photo list from related entities, in order:
    (a) extra_queries — films / co-stars / directors / awards named in
    the script or passed by the caller; (b) the Commons CATEGORY for
    the person (event photos the text search misses). Never
    Instagram/Facebook, never a random stock photo as the celebrity.
    Returns (paths, credit_photo_dicts, photo_queries). photo_queries
    is a parallel list: None for photos of the PERSON (main query /
    category), else the related-entity query that fetched the photo —
    so the caller can show a film/award photo only on the sentence
    that mentions it, never on an unrelated sentence (2026-12-08:
    Commons results for 'Disco Dancer' were generic disco-dancer
    images that round-robin put on the Dadasaheb Phalke award
    sentence). When photo_queries is passed in it is extended in
    place, aligned with photos."""
    if photo_queries is None:
        photo_queries = [None] * len(photos)
    seen = {p.get("title", "") for p in credit_photos}
    for q in (extra_queries or []):
        if len(photos) >= limit:
            break
        if not q or not q.strip():
            continue
        more, metas = _wikimedia_with_meta(
            q.strip(), dest_dir, limit - len(photos))
        for path, meta in zip(more, metas):
            if meta.get("title", "") in seen:
                continue
            seen.add(meta.get("title", ""))
            photos.append(path)
            credit_photos.append(meta)
            photo_queries.append(q.strip())
    if len(photos) < limit:
        # (b) Category search for the main person.
        try:
            from fetch_photos import get_photos_from_category
            cat = get_photos_from_category(image_query,
                                           n=limit - len(photos))
        except Exception:  # noqa: BLE001
            cat = []
        for p in cat:
            if len(photos) >= limit:
                break
            if p.get("title", "") in seen:
                continue
            dest = os.path.join(
                dest_dir, "wiki_" + re.sub(r"[^A-Za-z0-9_-]", "_",
                                            p.get("title", "photo"))[:60]
                + ".jpg")
            try:
                photos.append(_download(p["url"], dest))
                seen.add(p.get("title", ""))
                credit_photos.append(p)
                # Category photos are of the PERSON — usable anywhere.
                photo_queries.append(None)
            except Exception as e:  # noqa: BLE001
                print(f"[media] Wikimedia download failed: {e}")
    return photos, credit_photos, photo_queries


def fetch_visuals(topic, dest_dir, limit=6, extra_queries=None):
    """Full priority chain. Returns (photos, clips) local paths.

    Photos: Wikimedia Commons real photos of the person (up to 4),
    topped up from related entities (film / co-star / director /
    award) and the Commons category, to a total of `limit` (default
    6) — the video must never show one photo for 60 seconds when
    more exist. AI fallback uses a generic SCENE prompt
    (ai_scene_prompt) — never the celebrity's name, so no AI
    face/likeness is ever generated. A random stock photo is never
    used as the celebrity: when Commons has no real photo, the video
    gets a cinematic background, not a stranger's picture.
    """
    os.makedirs(dest_dir, exist_ok=True)
    photos, credit_photos = _wikimedia_with_meta(
        topic.get("image_query", ""), dest_dir, limit=min(4, limit))
    photos, credit_photos, _queries = _top_up_photos(
        photos, credit_photos, topic.get("image_query", ""), dest_dir,
        limit, extra_queries)
    if len(photos) < 2:
        ai = _ai_scene(topic, dest_dir)
        if ai:
            photos.append(ai)
    clips = stock_clips(topic.get("stock_query", ""), dest_dir, limit=2)
    return photos, clips


def fetch_visuals_with_credits(topic, dest_dir, limit=6,
                               extra_queries=None):
    """Like fetch_visuals, plus the description-only photo credit line.

    Returns (photos, clips, credit_line, photo_queries). Integration
    point for make_video.py: append `credit_line` to the video
    description (gen_meta / publish caption) when non-empty. Credits
    never go on screen. photo_queries is parallel to photos: None
    for photos of the person, else the related-entity query that
    fetched the photo (see _top_up_photos).
    """
    os.makedirs(dest_dir, exist_ok=True)
    photos, credit_photos = _wikimedia_with_meta(
        topic.get("image_query", ""), dest_dir, limit=min(4, limit))
    photo_queries = [None] * len(photos)
    photos, credit_photos, photo_queries = _top_up_photos(
        photos, credit_photos, topic.get("image_query", ""), dest_dir,
        limit, extra_queries, photo_queries)
    if len(photos) < 2:
        ai = _ai_scene(topic, dest_dir)
        if ai:
            photos.append(ai)
            photo_queries.append(None)
    clips = stock_clips(topic.get("stock_query", ""), dest_dir, limit=2)
    return photos, clips, photo_credit_line(credit_photos), photo_queries
