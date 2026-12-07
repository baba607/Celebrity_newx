#!/usr/bin/env python3
"""Pending-video vault (Rahasya §9).

Before publishing, the finished video is saved to the vault — a permanent
GitHub Release (tag `vault`) in the same repo, with a manifest recording
per-platform status. Every run FIRST retries vault entries missing on any
platform; only then does it build a new video. When all platforms confirm,
the vault copy is deleted and the post is recorded in state.json forever.
Locally the vault is output/vault/ + vault.json; in Actions the release
is the vault (see gh_release.py).
"""
import json
import os
import shutil

VAULT_TAG = "vault"


def vault_dir(base="output/vault"):
    os.makedirs(base, exist_ok=True)
    return base


def manifest_path(base="output/vault"):
    return os.path.join(vault_dir(base), "vault.json")


def load_manifest(base="output/vault"):
    p = manifest_path(base)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"entries": []}


def save_manifest(manifest, base="output/vault"):
    with open(manifest_path(base), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def add_to_vault(video_path, topic_id, slot, meta, base="output/vault"):
    """Copy the finished video into the vault. Returns the entry dict."""
    d = vault_dir(base)
    dest = os.path.join(d, f"{topic_id}_{slot.replace(':', '')}.mp4")
    shutil.copyfile(video_path, dest)
    manifest = load_manifest(base)
    entry = {"topic_id": topic_id, "slot": slot, "video": dest,
             "meta": meta, "status": {"youtube": False, "facebook": False,
                                      "instagram": False},
             "optional": {"threads": False, "telegram": False}}
    manifest["entries"] = [e for e in manifest["entries"]
                           if e.get("topic_id") != topic_id]
    manifest["entries"].append(entry)
    save_manifest(manifest, base)
    return entry


def pending_entries(base="output/vault"):
    """Vault entries missing on any REQUIRED platform (YT/FB/IG)."""
    manifest = load_manifest(base)
    return [e for e in manifest["entries"]
            if not all(e.get("status", {}).values())]


def mark_published(entry, platform, base="output/vault"):
    manifest = load_manifest(base)
    for e in manifest["entries"]:
        if e.get("topic_id") == entry.get("topic_id"):
            e.setdefault("status", {})[platform] = True
    save_manifest(manifest, base)


def remove_entry(entry, base="output/vault"):
    """Delete the vault copy once all required platforms confirm."""
    manifest = load_manifest(base)
    manifest["entries"] = [e for e in manifest["entries"]
                           if e.get("topic_id") != entry.get("topic_id")]
    save_manifest(manifest, base)
    video = entry.get("video", "")
    if video and os.path.exists(video):
        os.remove(video)


def is_complete(entry):
    return bool(entry.get("status")) and all(entry["status"].values())
