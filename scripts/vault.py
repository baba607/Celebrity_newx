#!/usr/bin/env python3
"""Pending-video vault — GitHub-Release-backed (Rahasya §9 approach).

Storage: one permanent GitHub Release (tag `vault`) in this repo.
Assets: one <topic_id>_<slot>.mp4 per pending video + vault.json manifest.
The video is uploaded to the release BEFORE publishing starts, and the
manifest is saved after EVERY platform, so a built video is never lost
and a crashed run never loses track of what is already posted.

Local fallback: on a dev machine, in tests, and for dry-runs the vault
is output/vault/ + vault.json on disk — the release is never touched.
Remote mode is on only when explicitly requested (VAULT_REMOTE=1, an
explicit remote=True argument, or run.py's live-run decision). The
offline unit-test gate runs with GITHUB_TOKEN set, so the token alone
must NEVER switch the vault remote — the gate stays offline by
construction.

Manifest shape:
{
  "entries": [ {"topic_id", "slot", "video", "video_asset", "meta",
                "fingerprint", "attempts",
                "status": {"youtube": bool, "facebook": bool,
                           "instagram": bool},
                "optional": {"threads": bool, "telegram": bool}} ],
  "done": {topic_id: {"fingerprint": ..., "at": iso}},
  "quarantined": [ {entry..., "quarantined_at": iso, "reason": ...} ]
}

Rules (copied from Rahasya, which learned them the hard way):
- remove_entry() deletes the asset + manifest entry ONLY when all
  required platforms confirm.
- After MAX_ATTEMPTS failed runs an entry is quarantined: its video
  stays stored, but it stops blocking new builds (a permanently broken
  upload once froze a sister channel for ~2 months — never again).
- Fingerprint dedup: sha of the script text is stored on the entry and
  in "done"; the same script is never posted twice (see
  has_fingerprint / fingerprints).

Env names (Celebrity): GITHUB_TOKEN (not GH_TOKEN),
FB_PAGE_ACCESS_TOKEN (not FB_PAGE_TOKEN).
"""
import hashlib
import json
import os
import shutil
import time
from datetime import datetime, timezone

import requests

import gh_release

API = "https://api.github.com"
VAULT_TAG = "vault"
MANIFEST_NAME = "vault.json"
REQUIRED = ("youtube", "facebook", "instagram")
MAX_ATTEMPTS = 3  # failed runs before a pending video is quarantined

# GitHub occasionally answers a perfectly good request with a transient
# 502/503. 5xx and network errors are retried with backoff; 4xx is a
# real error and raises immediately.
RETRY_DELAYS = (3, 8, 20)


def is_remote(remote=None):
    """True when the release-backed vault is in use. An explicit
    argument wins; otherwise only VAULT_REMOTE=1 opts in — the default
    is the local disk vault, so tests and dry-runs never touch the API."""
    if remote is not None:
        return bool(remote)
    return os.environ.get("VAULT_REMOTE") == "1"


def _token():
    tok = os.environ.get("GITHUB_TOKEN") or ""
    if not tok:
        raise RuntimeError(
            "GITHUB_TOKEN not set — cannot use the release vault")
    return tok


def _auth_headers():
    return {"Authorization": f"Bearer {_token()}",
            "Accept": "application/vnd.github+json"}


def _status_of(exc):
    resp = getattr(exc, "response", None)
    if resp is not None:
        return getattr(resp, "status_code", None)
    return getattr(exc, "code", None)  # urllib HTTPError


def _is_transient(exc):
    status = _status_of(exc)
    return status is None or status >= 500


def _release():
    return gh_release.get_or_create_release(
        VAULT_TAG, "Pending Video Vault", _token())


def _assets(release_id):
    r = requests.get(
        f"{API}/repos/{gh_release.repo_slug()}/releases/{release_id}/assets",
        headers=_auth_headers(), timeout=60)
    r.raise_for_status()
    return r.json()


def _download_asset(asset_id):
    r = requests.get(
        f"{API}/repos/{gh_release.repo_slug()}/releases/assets/{asset_id}",
        headers={**_auth_headers(), "Accept": "application/octet-stream"},
        timeout=900)
    r.raise_for_status()
    return r.content


def _upload_asset(release, name, data, ctype):
    """POST one asset to the release, retrying transient 5xx/network
    errors. `data` is bytes, not a stream — an upload retry must be
    able to resend the whole file, a consumed stream cannot."""
    url = release["upload_url"].split("{")[0]
    last = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            up = requests.post(
                url, headers={**_auth_headers(), "Content-Type": ctype},
                params={"name": name}, data=data, timeout=900)
            if up.status_code >= 500:
                raise requests.HTTPError(
                    f"{up.status_code} Server Error for asset upload {name}",
                    response=up)
            up.raise_for_status()
            return up.json()
        except (requests.HTTPError, requests.RequestException) as e:
            if not _is_transient(e):
                raise
            last = e
            if attempt < len(RETRY_DELAYS):
                print(f"vault upload {name}: transient error ({e}) — "
                      f"retry {attempt + 1} in {RETRY_DELAYS[attempt]}s")
                time.sleep(RETRY_DELAYS[attempt])
    raise last


def _empty_manifest():
    return {"entries": [], "done": {}, "quarantined": []}


def _normalize(manifest):
    manifest.setdefault("entries", [])
    manifest.setdefault("done", {})
    manifest.setdefault("quarantined", [])
    return manifest


def vault_dir(base="output/vault"):
    os.makedirs(base, exist_ok=True)
    return base


def manifest_path(base="output/vault"):
    return os.path.join(vault_dir(base), MANIFEST_NAME)


def load_manifest(base="output/vault", remote=None):
    if is_remote(remote):
        rel = _release()
        for a in _assets(rel["id"]):
            if a["name"] == MANIFEST_NAME:
                return _normalize(
                    json.loads(_download_asset(a["id"]).decode("utf-8")))
        return _empty_manifest()
    p = manifest_path(base)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return _normalize(json.load(f))
    return _empty_manifest()


def save_manifest(manifest, base="output/vault", remote=None):
    if is_remote(remote):
        data = json.dumps(manifest, ensure_ascii=False,
                          indent=2).encode("utf-8")
        last = None
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                rel = _release()
                for a in _assets(rel["id"]):
                    if a["name"] == MANIFEST_NAME:
                        gh_release.delete_asset(a["id"], _token())
                _upload_asset(rel, MANIFEST_NAME, data, "application/json")
                return
            except Exception as e:  # noqa: BLE001 - retry only transient
                if not _is_transient(e):
                    raise
                last = e
                if attempt < len(RETRY_DELAYS):
                    print(f"vault save_manifest: transient error ({e}) — "
                          f"retry {attempt + 1} in {RETRY_DELAYS[attempt]}s")
                    time.sleep(RETRY_DELAYS[attempt])
        raise last
    with open(manifest_path(base), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def _video_filename(topic_id, slot):
    return f"{topic_id}_{slot.replace(':', '')}.mp4"


def fingerprint_of(script):
    """sha of the script text — the same script is never posted twice."""
    return hashlib.sha256((script or "").encode("utf-8")).hexdigest()[:16]


def add_to_vault(video_path, topic_id, slot, meta, base="output/vault",
                 remote=None, fingerprint=None):
    """Store the finished video in the vault BEFORE publishing.
    Remote: upload the video asset to the `vault` release and save the
    manifest there. Local: copy the video into output/vault/ and save
    vault.json on disk. Returns the entry dict."""
    fname = _video_filename(topic_id, slot)
    fp = fingerprint or (meta or {}).get("fingerprint")
    entry = {"topic_id": topic_id, "slot": slot,
             "video": os.path.join(base, fname),
             "video_asset": None,
             "meta": meta, "fingerprint": fp, "attempts": 0,
             "status": {"youtube": False, "facebook": False,
                        "instagram": False},
             "optional": {"threads": False, "telegram": False}}
    if is_remote(remote):
        rel = _release()
        for a in _assets(rel["id"]):
            if a["name"] == fname:
                gh_release.delete_asset(a["id"], _token())
        with open(video_path, "rb") as f:
            data = f.read()
        asset = _upload_asset(rel, fname, data, "video/mp4")
        entry["video_asset"] = asset["id"]
    else:
        d = vault_dir(base)
        shutil.copyfile(video_path, os.path.join(d, fname))
    manifest = load_manifest(base, remote=remote)
    manifest["entries"] = [e for e in manifest["entries"]
                           if e.get("topic_id") != topic_id]
    manifest["entries"].append(entry)
    save_manifest(manifest, base, remote=remote)
    return entry


def pending_entries(base="output/vault", remote=None):
    """Vault entries missing on any REQUIRED platform (YT/FB/IG).
    Quarantined entries live separately and never block new builds."""
    manifest = load_manifest(base, remote=remote)
    return [e for e in manifest["entries"]
            if not all(e.get("status", {}).get(p) for p in REQUIRED)]


def mark_published(entry, platform, base="output/vault", remote=None):
    """Mark one platform done AND SAVE the manifest immediately — the
    save after every platform is what makes retries duplicate-safe."""
    manifest = load_manifest(base, remote=remote)
    for e in manifest["entries"]:
        if e.get("topic_id") == entry.get("topic_id"):
            e.setdefault("status", {})[platform] = True
            entry.setdefault("status", {})[platform] = True
    save_manifest(manifest, base, remote=remote)


def is_complete(entry):
    return all(entry.get("status", {}).get(p) for p in REQUIRED)


def remove_entry(entry, base="output/vault", remote=None):
    """Delete the vault copy once ALL required platforms confirm.
    Refuses (returns False) while any required platform is still
    pending — the video must stay in the vault until it is fully out.
    The entry's fingerprint is recorded under "done" so the script is
    never posted twice, even if state.json is lost."""
    if not is_complete(entry):
        missing = [p for p in REQUIRED
                   if not entry.get("status", {}).get(p)]
        print(f"[vault] NOT removing {entry.get('topic_id')}: still "
              f"missing {missing}")
        return False
    manifest = load_manifest(base, remote=remote)
    manifest["entries"] = [e for e in manifest["entries"]
                           if e.get("topic_id") != entry.get("topic_id")]
    manifest.setdefault("done", {})[entry["topic_id"]] = {
        "fingerprint": entry.get("fingerprint"),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_manifest(manifest, base, remote=remote)
    if is_remote(remote) and entry.get("video_asset"):
        try:
            gh_release.delete_asset(entry["video_asset"], _token())
        except Exception as e:  # noqa: BLE001
            print(f"[vault] WARNING: release asset not deleted: {e}")
    video = entry.get("video", "")
    if video and os.path.exists(video):
        os.remove(video)
    return True


def record_failed_attempt(entry, base="output/vault", remote=None):
    """One more failed run for this entry. Returns True if the entry
    was quarantined (attempts reached MAX_ATTEMPTS) — its video stays
    stored, but it stops blocking new builds."""
    manifest = load_manifest(base, remote=remote)
    for e in manifest["entries"]:
        if e.get("topic_id") == entry.get("topic_id"):
            e["attempts"] = e.get("attempts", 0) + 1
            entry["attempts"] = e["attempts"]
            if e["attempts"] >= MAX_ATTEMPTS:
                e["quarantined_at"] = datetime.now(
                    timezone.utc).isoformat(timespec="seconds")
                e["quarantine_reason"] = (
                    f"still incomplete after {e['attempts']} failed runs")
                manifest.setdefault("quarantined", []).append(e)
                manifest["entries"] = [
                    x for x in manifest["entries"]
                    if x.get("topic_id") != entry.get("topic_id")]
                save_manifest(manifest, base, remote=remote)
                print(f"[vault] QUARANTINED {entry.get('topic_id')}: "
                      "video kept in the vault, no longer blocking "
                      "new builds. Manual review needed.")
                return True
            save_manifest(manifest, base, remote=remote)
            return False
    return False


def get_video(entry, dest_path, base="output/vault", remote=None):
    """Fetch the vault video to dest_path: download the release asset
    in remote mode, copy the local file otherwise. Returns dest_path."""
    if is_remote(remote):
        asset_id = entry.get("video_asset")
        if not asset_id:
            raise RuntimeError(
                f"vault entry {entry.get('topic_id')} has no release "
                "asset id")
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(_download_asset(asset_id))
        return dest_path
    src = entry.get("video", "")
    if not src or not os.path.exists(src):
        raise RuntimeError(
            f"vault video missing: {src or entry.get('topic_id')}")
    if os.path.abspath(src) != os.path.abspath(dest_path):
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        shutil.copyfile(src, dest_path)
    return dest_path


def fingerprints(base="output/vault", remote=None):
    """Every script fingerprint the vault knows: pending + done +
    quarantined. The same script is never posted twice."""
    manifest = load_manifest(base, remote=remote)
    fps = {e.get("fingerprint") for e in manifest.get("entries", [])}
    fps |= {v.get("fingerprint") for v in manifest.get("done", {}).values()}
    fps |= {e.get("fingerprint") for e in manifest.get("quarantined", [])}
    return {f for f in fps if f}


def has_fingerprint(fp, base="output/vault", remote=None):
    return fp in fingerprints(base, remote=remote)
