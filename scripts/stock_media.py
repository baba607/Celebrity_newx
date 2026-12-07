#!/usr/bin/env python3
"""Visual fetching — Rahasya §8 priority, adapted for news.

Priority: (1) Wikimedia Commons real photos via image_query,
(2) AI images — Agnes AI first (agnes-image-2.1-flash), then Pollinations,
(3) stock atmosphere clips from Pixabay, then Pexels, cropped to 1080x1920.
Every step is optional: no key / no network / no usable result -> the
caller falls back to generated slides. Never raise for a missing visual.
"""
import json
import os
import urllib.parse
import urllib.request

WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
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
    """Real photos from Wikimedia Commons. Returns list of local paths."""
    if not image_query:
        return []
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": image_query, "gsrnamespace": 6, "gsrlimit": str(limit),
        "prop": "imageinfo", "iiprop": "url|size|extmetadata",
        "iiurlwidth": "1080",
    }
    try:
        data = _get_json(WIKIMEDIA_API + "?" + urllib.parse.urlencode(params),
                         headers={"User-Agent": "CelebrityNewx/1.0"})
    except Exception as e:  # noqa: BLE001 - visuals must never block the build
        print(f"[media] Wikimedia failed for {image_query!r}: {e}")
        return []
    out = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if not url or not info.get("width"):
            continue
        dest = os.path.join(dest_dir, f"wiki_{page.get('pageid')}.jpg")
        try:
            out.append(_download(url, dest))
        except Exception as e:  # noqa: BLE001
            print(f"[media] Wikimedia download failed: {e}")
    return out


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


def fetch_visuals(topic, dest_dir, limit=4):
    """Full priority chain. Returns (photos, clips) local paths."""
    os.makedirs(dest_dir, exist_ok=True)
    photos = wikimedia_photos(topic.get("image_query", ""), dest_dir, limit=limit)
    if len(photos) < 2:
        prompt = topic.get("image_query") or topic.get("title", "")
        dest = os.path.join(dest_dir, "ai_1.jpg")
        ai = agnes_image(prompt, dest) or pollinations_image(prompt, dest)
        if ai:
            photos.append(ai)
    clips = stock_clips(topic.get("stock_query", ""), dest_dir, limit=2)
    return photos, clips
