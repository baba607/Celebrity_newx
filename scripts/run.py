#!/usr/bin/env python3
"""Orchestrator (Rahasya §9), adapted for Celebrity_newx news slots.

Flow per run:
  1. Vault-first retry — retry vault entries missing on any platform.
  2. Pick next ready topic (script != null, never posted twice).
  3. Fetch latest news -> gen_scripts -> make_video -> gen_meta.
  4. Vault the finished video, then publish YT / FB / IG (required).
     Threads + Telegram are optional extras — their failure never fails.
  5. Record in state.json; commit state back (workflow does the commit).
Failure honesty: any YT/FB/IG failure = exit 1 and recorded in state.json.
Never report success from a green run alone.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_meta import generate_meta  # noqa: E402
from vault import (add_to_vault, pending_entries, mark_published,  # noqa: E402
                   remove_entry, is_complete, fingerprints, get_video,  # noqa: E402
                   record_failed_attempt, MAX_ATTEMPTS)  # noqa: E402
import publish_yt, publish_fb, publish_ig, publish_tg, publish_threads  # noqa: E402
from post_comment import post_first_comments  # noqa: E402

REQUIRED = ("youtube", "facebook", "instagram")
PUBLISHERS = {"youtube": publish_yt.publish, "facebook": publish_fb.publish,
              "instagram": publish_ig.publish,
              "threads": publish_threads.publish, "telegram": publish_tg.publish}


def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _use_remote_vault(dry_run):
    """Release-backed vault for live runs; local vault otherwise.

    The offline unit-test gate runs with GITHUB_TOKEN set, so the token
    alone must NOT switch the vault remote — VAULT_REMOTE=0 forces
    local (tests use it), dry-run never touches the release, and a
    live run without a token falls back to the local vault with a
    loud warning.
    """
    if dry_run:
        return False
    if os.environ.get("VAULT_REMOTE") == "0":
        return False
    if os.environ.get("VAULT_REMOTE") == "1":
        return True
    if os.environ.get("GITHUB_TOKEN"):
        return True
    print("[run] WARNING: GITHUB_TOKEN not set — using the local vault "
          "(output/vault/); the release vault will not see this video",
          file=sys.stderr)
    return False


def script_fingerprint(script):
    return hashlib.sha256(script.encode("utf-8")).hexdigest()[:16]


def pick_paired_topic_draft(bank, state, drafts, slot, remote=None):
    """Pair ONE draft with its topic — the draft is the single source
    of truth, never the bank order.

    Run #16 (Dec 11): the title/meta came from the first unposted
    bank topic (Rohit Sharma ODI future) while the video was built
    from drafts[0] (Shikhar Mohan / IPL auction) — three stories in
    one video. The bank and the drafts file have independent
    orderings: when the bank's slot topics were already filled by an
    earlier gen_scripts run, fresh drafts never entered the bank, so
    pick_topic (first unposted bank topic) and drafts[0] (freshest
    draft) diverged, with no identity check anywhere.

    This pairs by identity instead: a draft's bank_topic_id (stamped
    by gen_scripts when it fills a bank entry) or its script
    fingerprint. A draft with no bank entry (bank full) synthesises
    its topic FROM the draft, so meta/record always match the video.
    Drafts already posted (by fingerprint) are skipped. Returns
    (topic, draft) or (None, None) when nothing is usable — the
    caller falls through to the evergreen fallback, never builds a
    mismatched video.
    """
    posted = {p.get("fingerprint") for p in state.get("posts", [])}
    try:
        # Same script under another id, already in the vault (pending,
        # done or quarantined) — never post it twice.
        posted |= fingerprints(remote=remote)
    except Exception as e:  # noqa: BLE001
        print(f"[run] WARNING: vault fingerprint check failed: {e}",
              file=sys.stderr)
    by_id = {t.get("id"): t for t in bank.get("topics", [])}
    by_fp = {script_fingerprint(t["script"]): t
             for t in bank.get("topics", []) if t.get("script")}
    for d in drafts or []:
        if d.get("slot") and d.get("slot") != slot:
            continue
        script = d.get("script") or ""
        if not script:
            continue
        if script_fingerprint(script) in posted:
            continue
        topic = None
        if d.get("bank_topic_id") and d["bank_topic_id"] in by_id:
            topic = by_id[d["bank_topic_id"]]
        elif script_fingerprint(script) in by_fp:
            topic = by_fp[script_fingerprint(script)]
        if topic is None:
            # No bank entry for this draft (bank full / filled by an
            # older run): the draft IS the story — synthesise the
            # topic from it so title/description/record match the
            # video exactly.
            topic = {"id": d.get("topic_id") or f"news-{slot}",
                     "script": script,
                     "hook": d.get("hook", ""),
                     "topic": d.get("stock_query") or d.get("topic")
                              or "celebrity"}
        if topic.get("script") and topic["script"] != script:
            # The stamped bank entry holds a DIFFERENT script than
            # this draft — never pair them; try the next draft.
            print(f"[run] ERROR: topic {topic.get('id')} script does "
                  "not match its draft — skipping, never building a "
                  "mismatched video", file=sys.stderr)
            continue
        topic = dict(topic, script=script,
                     hook=d.get("hook", topic.get("hook", "")))
        return topic, d
    return None, None


def _photo_credits(workdir="output/work"):
    """Photo credit line make_video.py saved (description only).

    "" when no Commons photo was used — the caller must not invent
    credits. Never raises."""
    try:
        with open(os.path.join(workdir, "photo_credits.txt"),
                  encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def publish_all(video, meta, dry_run):
    """Returns (results dict, failed_required list)."""
    results, failed = {}, []
    for platform in ("youtube", "facebook", "instagram"):
        try:
            results[platform] = PUBLISHERS[platform](video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"FAILED: {e}"
            failed.append(platform)
            print(f"[run] {platform} FAILED: {e}", file=sys.stderr)
    for platform in ("threads", "telegram"):
        try:
            results[platform] = PUBLISHERS[platform](video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"optional FAILED: {e}"
            print(f"[run] {platform} (optional) failed: {e}", file=sys.stderr)
    return results, failed


def record(state, topic, slot, meta, results, failed):
    state.setdefault("posts", []).append({
        "topic_id": topic.get("id"), "slot": slot,
        "title": meta.get("title", ""), "status": results,
        "fingerprint": script_fingerprint(topic.get("script", "")),
        "failed_required": failed})
    save_json("state.json", state)


_AUTH_FAILURE_MARKERS = (
    "invalid_grant", "token has been expired or revoked",
    "oauthexception", "error validating access token",
    "session has been invalidated", "invalid access token",
    "access token has expired", "token expired",
    "fb_page_access_token not set", "yt_refresh_token not set",
)


def _auth_only_failure(results, failed):
    """True when every failed platform failed on auth (dead/expired
    token), not on the video itself. Dead tokens are an operator
    problem: they must not burn a vault entry's MAX_ATTEMPTS and
    quarantine a good video before the token is repaired
    (2026-12-20: YT invalid_grant + FB 190/460 on all platforms)."""
    if not failed:
        return False
    for platform in failed:
        msg = str(results.get(platform, "")).lower()
        if not any(marker in msg for marker in _AUTH_FAILURE_MARKERS):
            return False
    return True


def _record_attempt_unless_auth(entry, results, failed, remote=None):
    """Count a failed run toward quarantine unless auth caused it.
    Returns True only when the entry was quarantined."""
    if _auth_only_failure(results, failed):
        print(f"[run] auth-only failure for {entry.get('topic_id')} — "
              "attempt NOT counted; repair the token and the vault "
              "retry will post this video", file=sys.stderr)
        return False
    return record_failed_attempt(entry, remote=remote)


def publish_missing(entry, dry_run, video_path=None):
    """Publish ONLY the required platforms not yet marked published in
    the vault entry's status — never re-post to a platform that already
    confirmed. Returns (results, failed_required) for attempted platforms
    only. Dry-run attempts nothing and returns dry-run markers.
    `video_path` overrides entry["video"] (vault retry downloads the
    release asset to output/vault/ first)."""
    status = entry.get("status", {}) or {}
    missing = [p for p in REQUIRED if not status.get(p)]
    if dry_run:
        return ({p: "dry-run" for p in missing}, [])
    results, failed = {}, []
    video = video_path or entry["video"]
    for platform in missing:
        try:
            results[platform] = PUBLISHERS[platform](
                video, entry["meta"], dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"FAILED: {e}"
            failed.append(platform)
            print(f"[run] {platform} FAILED: {e}", file=sys.stderr)
    return results, failed


def retry_vault(state, dry_run, remote=None):
    """Retry vault entries first. Returns True if a vault video was published.

    Only the platforms still missing for that entry are (re)published —
    a YouTube/Facebook post that already succeeded is never posted again.
    In remote mode the vault video asset is downloaded from the `vault`
    release to output/vault/ before publishing. After MAX_ATTEMPTS
    failed runs the entry is quarantined and stops blocking new builds.
    Dry-run never consumes a vault entry: nothing is removed or recorded
    as posted, so the same entry is retried for real later.
    """
    if remote is None:
        remote = _use_remote_vault(dry_run)
    for entry in pending_entries(remote=remote):
        print(f"[run] retrying vault entry {entry['topic_id']} slot {entry['slot']}")
        if dry_run:
            print(f"[run] dry-run: vault entry {entry['topic_id']} kept, "
                  "nothing recorded as posted")
            return False
        video_path = os.path.join(
            "output", "vault",
            f"{entry['topic_id']}_{entry['slot'].replace(':', '')}.mp4")
        os.makedirs("output/vault", exist_ok=True)
        try:
            get_video(entry, video_path, remote=remote)
        except Exception as e:  # noqa: BLE001
            print(f"[run] vault video for {entry['topic_id']} "
                  f"unavailable: {e}", file=sys.stderr)
            return False
        entry["video"] = video_path
        results, failed = publish_missing(entry, dry_run,
                                          video_path=video_path)
        updated_status = dict(entry.get("status", {}) or {})
        for platform, val in results.items():
            if isinstance(val, str) and val not in ("dry-run",) and not val.startswith("FAILED"):
                mark_published(entry, platform, remote=remote)
                updated_status[platform] = True
        if not failed and all(updated_status.get(p) for p in REQUIRED):
            remove_entry(entry, remote=remote)
            print(f"[run] vault entry {entry['topic_id']} complete — removed from vault")
        elif failed:
            if _record_attempt_unless_auth(entry, results, failed, remote=remote):
                print(f"[run] QUARANTINED vault entry {entry['topic_id']} "
                      f"after {MAX_ATTEMPTS} failed attempts — video kept, "
                      "no longer blocking new builds")
        record(state, {"id": entry["topic_id"], "script": ""}, entry["slot"],
               entry["meta"], results, failed)
        if failed:
            return False
        return True
    return False


def _prebuilt_already_posted(state, topic_id):
    """True if topic_id already posted to all required platforms."""
    for entry in state.get("posts", []):
        if entry.get("topic_id") != topic_id:
            continue
        status = entry.get("status") or {}
        ok = True
        for p in REQUIRED:
            v = status.get(p)
            if not isinstance(v, str) or v in ("", "dry-run") \
                    or v.startswith("FAILED"):
                ok = False
                break
        if ok:
            return True
    return False


def _prebuilt_prior_results(state, topic_id):
    """Already-posted {platform: id} for topic_id, from the latest entry."""
    prior = {}
    for entry in state.get("posts", []):
        if entry.get("topic_id") != topic_id:
            continue
        for p, v in (entry.get("status") or {}).items():
            if isinstance(v, str) and v not in ("", "dry-run") \
                    and not v.startswith("FAILED"):
                prior[p] = v
    return prior


def _today_ist():
    """Today's date in Asia/Kolkata (the channel's timezone), so a
    marker stamped late-evening IST is not judged by UTC's date."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Asia/Kolkata")).date()
    except Exception:  # noqa: BLE001 - tzdata missing: local date
        return datetime.date.today()


def post_now_is_fresh(spec, marker, today=None):
    """True only when the post_now marker is from TODAY (Dec 14: a
    stale Dec 10 Ronaldo marker was copied as if it were the fresh
    sample). The spec's own date/created_at stamp decides when
    present — file mtime is meaningless after a fresh CI checkout —
    otherwise the marker file's mtime (IST) must be today. A stale
    or future-dated marker is refused, never posted as new."""
    today = today or _today_ist()
    stamp = (spec or {}).get("date") or (spec or {}).get("created_at") \
        or (spec or {}).get("created") or ""
    if stamp:
        try:
            return datetime.date.fromisoformat(str(stamp)[:10]) == today
        except ValueError:
            return False
    try:
        from zoneinfo import ZoneInfo
        mtime = datetime.datetime.fromtimestamp(
            os.path.getmtime(marker), ZoneInfo("Asia/Kolkata")).date()
    except Exception:  # noqa: BLE001
        try:
            mtime = datetime.date.fromtimestamp(os.path.getmtime(marker))
        except OSError:
            return False
    return mtime == today


def post_prebuilt(state, slot, dry_run):
    """Post a ready-made video from output/post_now.json, if present.

    Returns None when there is no marker (caller continues with the
    normal news pipeline), 0 when the prebuilt video was posted (or was
    already posted — never post twice), 1 when posting failed.

    The marker file stays in the repo after the run (the workflow only
    commits state.json/topics.json back), so the state.json topic_id
    check is what prevents a second post — never rely on the marker
    disappearing. A partial failure re-publishes ONLY the platforms
    still missing for this topic_id.
    """
    marker = "output/post_now.json"
    if not os.path.exists(marker):
        return None
    spec = load_json(marker, {})
    if not post_now_is_fresh(spec, marker):
        # Stale marker (Dec 14): IGNORE it and build fresh — a prebuilt
        # from an earlier day must never be presented/posted as new.
        # The marker file is left in place for a human to inspect.
        print(f"[run] WARNING: post_now marker is not from today "
              f"({spec.get('date') or spec.get('created_at') or 'undated, old file'})"
              f" — ignoring stale prebuilt "
              f"{spec.get('topic_id', '?')!r}, building fresh",
              file=sys.stderr)
        return None
    video = spec.get("video", "")
    topic_id = spec.get("topic_id", "prebuilt")
    meta = spec.get("meta") or {}
    if not video or not os.path.exists(video):
        print(f"[run] post_now marker present but video missing: {video!r}",
              file=sys.stderr)
        return 1
    if _prebuilt_already_posted(state, topic_id):
        print(f"[run] prebuilt {topic_id} already posted — skipping, "
              "never post twice")
        try:
            os.remove(marker)
        except OSError:
            pass
        return 0
    # Slot-named copy so the workflow artifact step finds a video.
    slot_video = f"output/video_{slot.replace(':', '')}.mp4"
    if os.path.abspath(video) != os.path.abspath(slot_video):
        shutil.copyfile(video, slot_video)
        video = slot_video
    save_json("output/meta.json", meta)
    topic = {"id": topic_id, "script": spec.get("script", topic_id)}
    prior = _prebuilt_prior_results(state, topic_id)
    missing = [p for p in REQUIRED if p not in prior]
    if dry_run:
        print(f"[run] DRY-RUN OK prebuilt {topic_id} "
              f"(would post to {missing}): {prior}")
        return 0
    results, failed = {}, []
    for platform in missing:
        try:
            results[platform] = PUBLISHERS[platform](video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"FAILED: {e}"
            failed.append(platform)
            print(f"[run] {platform} FAILED: {e}", file=sys.stderr)
    for platform in ("threads", "telegram"):
        try:
            results[platform] = PUBLISHERS[platform](video, meta, dry_run)
        except Exception as e:  # noqa: BLE001
            results[platform] = f"optional FAILED: {e}"
            print(f"[run] {platform} (optional) failed: {e}",
                  file=sys.stderr)
    merged = dict(prior)
    merged.update(results)
    record(state, topic, slot, meta, merged, failed)
    if not failed:
        ids = {p: v for p, v in merged.items()
               if p in REQUIRED and isinstance(v, str)
               and not v.startswith("FAILED")}
        post_first_comments(ids)
        try:
            os.remove(marker)
        except OSError:
            pass
        print(f"[run] OK prebuilt {topic_id}: {merged}")
        return 0
    print(f"[run] FAILED required platforms: {failed} — recorded "
          "in state.json", file=sys.stderr)
    return 1


def run_slot(slot, dry_run):
    bank = load_json("topics.json", {"topics": []})
    state = load_json("state.json", {"posts": []})
    remote = _use_remote_vault(dry_run)
    if retry_vault(state, dry_run, remote=remote):
        return 0

    # Ready-made video requested (output/post_now.json)? Post exactly
    # that file — no rebuild — and never post it twice (state check).
    prebuilt = post_prebuilt(state, slot, dry_run)
    if prebuilt is not None:
        return prebuilt

    # Fresh news -> agent pipeline (trend -> research -> verify + SEO)
    # -> scripts for this slot. NO news step may kill the slot: any
    # failure (fetch down, 0 verified stories, gen_scripts error)
    # falls through to the evergreen-records fallback below, loudly
    # logged — never a dead slot, never filler. Runs #22/#23
    # (Dec 13): gen_scripts exited 1 on 0 verified stories and
    # check=True killed the slot before evergreen was reached; no
    # video at all. Anil's rule: evergreen instead of nothing.
    topic, draft = None, None
    fetch = subprocess.run([sys.executable, "scripts/fetch_news.py",
                            "--config", "config/topics.yaml",
                            "--out", "output/news.json",
                            "--run", slot])
    if fetch.returncode != 0:
        # news.json would be stale or missing — never build today's
        # video from it. Skip the news path entirely.
        print(f"[run] WARNING: fetch_news.py failed (exit "
              f"{fetch.returncode}) — skipping news, evergreen "
              "fallback for this slot", file=sys.stderr)
    else:
        # The agent pipeline NEVER blocks the slot: if it fails,
        # fall back to the old verify_news.py path.
        pipeline = subprocess.run(
            [sys.executable, "-m", "scripts.agents.pipeline",
             "--news", "output/news.json",
             "--out", "output/pipeline.json",
             "--verified-out", "output/verified_news.json",
             "--config", "config/topics.yaml"])
        if pipeline.returncode == 0 and os.path.exists(
                "output/verified_news.json"):
            print("[run] agent pipeline OK — trend/research/verify+SEO "
                  "done, skipping standalone verify_news.py")
            verify = None
        else:
            print("[run] WARNING: agent pipeline failed — falling back "
                  "to verify_news.py", file=sys.stderr)
            verify = subprocess.run(
                [sys.executable, "scripts/verify_news.py",
                 "--news", "output/news.json",
                 "--out", "output/verified_news.json",
                 "--report-json", "output/report.json",
                 "--report-md", "output/report.md",
                 "--config", "config/topics.yaml"])
        if verify is not None and verify.returncode != 0:
            # Verification failed (not "no usable story"): fall back
            # to raw news so one broken step does not kill the slot.
            print("[run] WARNING: verify_news.py failed — falling back "
                  "to raw news.json for this slot", file=sys.stderr)
        gen = subprocess.run([sys.executable, "scripts/gen_scripts.py",
                              "--news", "output/news.json",
                              "--verified", "output/verified_news.json",
                              "--topics", "topics.json",
                              "--out", "output/drafts.json",
                              "--slot", slot])
        if gen.returncode != 0:
            # Treat drafts as empty — NEVER load a stale drafts.json
            # left by an earlier run.
            print(f"[run] WARNING: gen_scripts.py failed (exit "
                  f"{gen.returncode}) — no news drafts, evergreen "
                  "fallback for this slot", file=sys.stderr)
            drafts = []
        else:
            drafts = load_json("output/drafts.json",
                               {"drafts": []}).get("drafts", [])
        bank = load_json("topics.json", {"topics": []})
        topic, draft = pick_paired_topic_draft(bank, state, drafts,
                                               slot, remote=remote)
    if not topic:
        # No news video possible for this slot — fall back to an
        # EVERGREEN records video (Agent 6) instead of failing the
        # slot or padding filler. Never blocks on its own failure:
        # if the evergreen agent also fails, exit 1 honestly.
        print(f"[run] no news video possible — evergreen record video",
              file=sys.stderr)
        ev = subprocess.run([sys.executable, "-m",
                             "scripts.agents.evergreen_agent",
                             "--state", "state.json",
                             "--out", "output/evergreen.json",
                             "--history", "output/evergreen_history.json"])
        if ev.returncode != 0 or not os.path.exists("output/evergreen.json"):
            print("ERROR: no ready script for slot "
                  f"{slot} and evergreen fallback failed — run "
                  "script-drafts first; never post filler",
                  file=sys.stderr)
            raise SystemExit(1)
        ev_data = load_json("output/evergreen.json", {})
        print(f"[run] no news video possible — evergreen record video: "
              f"{ev_data.get('record_id')}")
        with open("output/evergreen_script.txt", "w",
                  encoding="utf-8") as f:
            f.write(ev_data["script"])
        topic = {"id": ev_data["record_id"],
                 "script": ev_data["script"],
                 "hook": ev_data.get("hook", ""),
                 "topic": ev_data.get("category", "records"),
                 "evergreen": True}
        video = f"output/video_{slot.replace(':', '')}.mp4"
        subprocess.run([sys.executable, "scripts/newstyle_video.py", "--script",
                        "output/evergreen_script.txt", "--topic",
                        topic["topic"], "--image-query",
                        ev_data.get("who", ""), "--slot", slot, "--out",
                        video],
                       check=True)
        meta = generate_meta(topic["script"], topic.get("hook", ""),
                             topic.get("topic", topic.get("id", "")), slot,
                             photo_credits=_photo_credits())
        save_json("output/meta.json", meta)
        entry = add_to_vault(video, topic["id"], slot, meta,
                             fingerprint=script_fingerprint(
                                 topic.get("script", "")),
                             remote=remote)
        results, failed = publish_all(video, meta, dry_run)
        if dry_run:
            print(f"[run] DRY-RUN OK slot {slot} evergreen "
                  f"{topic['id']}: {results} (vault entry kept, nothing "
                  "recorded as posted)")
            return 0
        for platform, val in results.items():
            if isinstance(val, str) and val != "dry-run" and not str(val).startswith("FAILED"):
                mark_published(entry, platform, remote=remote)
        if not failed:
            remove_entry(entry, remote=remote)
            ids = {p: v for p, v in results.items()
                   if isinstance(v, str) and v != "dry-run" and not v.startswith("FAILED")}
            post_first_comments(ids)
        record(state, topic, slot, meta, results, failed)
        try:
            subprocess.run([sys.executable, "-m",
                            "scripts.agents.insights_agent",
                            "--state", "state.json",
                            "--insights", "output/insights.json",
                            "--config", "config/topics.yaml"],
                           check=False)
        except Exception as e:  # noqa: BLE001
            print(f"[run] WARNING: insights agent failed: {e}",
                  file=sys.stderr)
        if failed:
            _record_attempt_unless_auth(entry, results, failed, remote=remote)
            print(f"[run] FAILED required platforms: {failed} — recorded "
                  "in state.json", file=sys.stderr)
            return 1
        print(f"[run] OK slot {slot} evergreen {topic['id']}: {results}")
        return 0

    video = f"output/video_{slot.replace(':', '')}.mp4"
    # The builder gets ONLY the paired draft — never the whole drafts
    # file (drafts[0] is not necessarily this topic's draft; run #16).
    # --expect-topic-id makes the builder verify the pairing itself;
    # a mismatch fails the build, never ships.
    save_json("output/selected_draft.json",
              {"slot": slot, "drafts": [draft]})
    subprocess.run([sys.executable, "scripts/newstyle_video.py", "--drafts",
                    "output/selected_draft.json", "--slot", slot,
                    "--out", video, "--expect-topic-id", topic["id"]],
                   check=True)
    meta = generate_meta(topic["script"], topic.get("hook", ""),
                         topic.get("topic", topic.get("id", "")), slot,
                         photo_credits=_photo_credits())
    save_json("output/meta.json", meta)

    entry = add_to_vault(video, topic["id"], slot, meta,
                         fingerprint=script_fingerprint(topic.get("script", "")),
                         remote=remote)
    results, failed = publish_all(video, meta, dry_run)
    if dry_run:
        # Dry-run must not consume the topic: keep the vault entry and
        # record nothing as posted, so a live run can publish it later.
        print(f"[run] DRY-RUN OK slot {slot} topic {topic['id']}: {results} "
              "(vault entry kept, nothing recorded as posted)")
        return 0
    for platform, val in results.items():
        if isinstance(val, str) and val != "dry-run" and not str(val).startswith("FAILED"):
            mark_published(entry, platform, remote=remote)
    if not failed:
        remove_entry(entry, remote=remote)
        ids = {p: v for p, v in results.items()
               if isinstance(v, str) and v != "dry-run" and not v.startswith("FAILED")}
        post_first_comments(ids)
    record(state, topic, slot, meta, results, failed)
    # Agent 5 — insights/self-learning: never blocks the slot.
    try:
        subprocess.run([sys.executable, "-m", "scripts.agents.insights_agent",
                        "--state", "state.json",
                        "--insights", "output/insights.json",
                        "--config", "config/topics.yaml"],
                       check=False)
    except Exception as e:  # noqa: BLE001
        print(f"[run] WARNING: insights agent failed: {e}", file=sys.stderr)
    if failed:
        _record_attempt_unless_auth(entry, results, failed, remote=remote)
        print(f"[run] FAILED required platforms: {failed} — recorded in state.json",
              file=sys.stderr)
        return 1
    print(f"[run] OK slot {slot} topic {topic['id']}: {results}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", default="06:00")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.exit(run_slot(a.slot, a.dry_run))


if __name__ == "__main__":
    main()
