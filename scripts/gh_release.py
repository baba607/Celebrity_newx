#!/usr/bin/env python3
"""Temporary / permanent GitHub Release hosting (Rahasya §9).

- Vault: permanent release tag `vault` in the same repo.
- Instagram: temporary release holding the video at a public URL;
  publish the Reel, then DELETE the release immediately.
Uses the GitHub REST API with GITHUB_TOKEN (Actions) or GH_TOKEN.
No real token is ever stored in a file — it comes from the environment.
"""
import json
import os
import urllib.request

API = "https://api.github.com"


def _req(method, url, token, data=None, headers=None):
    h = {"Authorization": f"Bearer {token}",
         "Accept": "application/vnd.github+json",
         "User-Agent": "CelebrityNewx/1.0"}
    if headers:
        h.update(headers)
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp) if resp.length else {}


def repo_slug():
    return os.environ.get("GITHUB_REPOSITORY", "baba607/Celebrity_newx")


def token():
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""


def get_or_create_release(tag, name, token_):
    slug = repo_slug()
    try:
        return _req("GET", f"{API}/repos/{slug}/releases/tags/{tag}", token_)
    except Exception:  # noqa: BLE001 - release does not exist yet
        return _req("POST", f"{API}/repos/{slug}/releases", token_, {
            "tag_name": tag, "name": name, "draft": False, "prerelease": True})


def upload_asset(release, file_path, token_):
    import mimetypes
    name = os.path.basename(file_path)
    upload_url = release["upload_url"].split("{")[0]
    url = f"{upload_url}?name={name}"
    mime = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    with open(file_path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"Bearer {token_}",
        "Content-Type": mime, "User-Agent": "CelebrityNewx/1.0"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.load(resp)


def delete_release(release_id, token_):
    slug = repo_slug()
    _req("DELETE", f"{API}/repos/{slug}/releases/{release_id}", token_)


def delete_asset(asset_id, token_):
    slug = repo_slug()
    _req("DELETE", f"{API}/repos/{slug}/releases/assets/{asset_id}", token_)


def temporary_public_url(video_path, tag="ig-temp"):
    """Upload video to a temporary release; returns (url, release_id)."""
    tok = token()
    if not tok:
        raise RuntimeError("GITHUB_TOKEN not set — cannot host video for Instagram")
    rel = get_or_create_release(tag, "Temporary Instagram video", tok)
    asset = upload_asset(rel, video_path, tok)
    return asset["browser_download_url"], rel["id"]
