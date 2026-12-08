#!/usr/bin/env python3
"""Agent 5 — Insights / self-learning.

Watches what happened and learns from it:

* Reads state.json posts (each post: topic_id, slot, title, status,
  fingerprint, and — when available — an "engagement" dict with
  views/likes/comments/shares per platform) plus insights.json
  (per-video records: bucket, slot, platforms posted, engagement).
* Computes which buckets / slots / hooks perform best.
* Writes a short learning report (best bucket, best slot, what to
  make more of) into insights.json.
* Adjusts bucket weights in config/topics.yaml — ONLY within bounds
  (min 5, max 20, at most +/-2 per run), NEVER zeroing a bucket.

Honesty rule: if no engagement data exists yet, the report says
"no engagement data yet — weights unchanged" and NO numbers are
invented and NO weights are changed.

Stdlib + PyYAML only. Runnable standalone:
  python3 -m scripts.agents.insights_agent --state state.json \
      --insights output/insights.json --config config/topics.yaml
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

WEIGHT_MIN, WEIGHT_MAX, WEIGHT_STEP = 5, 20, 2


def _load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def _save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _engagement_score(eng):
    """Single score from an engagement dict, or None if no data."""
    if not eng:
        return None
    views = eng.get("views") or 0
    likes = eng.get("likes") or 0
    comments = eng.get("comments") or 0
    shares = eng.get("shares") or 0
    if not (views or likes or comments or shares):
        return None
    return views + likes * 10 + comments * 20 + shares * 15


def _bucket_of(post):
    return (post.get("bucket") or post.get("topic") or
            post.get("topic_id", "").split("-")[0] or "celebrity")


def learn(state_path="state.json", insights_path="output/insights.json",
          config_path="config/topics.yaml"):
    """Run one learning pass. Returns the insights dict written."""
    state = _load_json(state_path, {"posts": []})
    insights = _load_json(insights_path, {"records": [], "report": {}})

    # --- ingest new posts into records (dedupe by fingerprint) --------
    known = {r.get("fingerprint") for r in insights.get("records", [])}
    for post in state.get("posts", []):
        fp = post.get("fingerprint", "")
        if fp and fp in known:
            continue
        status = post.get("status", {}) or {}
        posted = [p for p, v in status.items()
                  if isinstance(v, str) and v and not v.startswith("FAILED")
                  and v != "dry-run"]
        rec = {"topic_id": post.get("topic_id", ""),
               "bucket": _bucket_of(post),
               "slot": post.get("slot", ""),
               "title": post.get("title", ""),
               "platforms_posted": posted,
               "engagement": post.get("engagement") or {},
               "fingerprint": fp,
               "recorded_at": datetime.now(timezone.utc).isoformat()}
        insights.setdefault("records", []).append(rec)
        if fp:
            known.add(fp)

    records = insights.get("records", [])
    with_eng = [(r, _engagement_score(r.get("engagement")))
                for r in records]
    with_eng = [(r, s) for r, s in with_eng if s is not None]

    report = {"generated_at": datetime.now(timezone.utc).isoformat(),
              "videos_tracked": len(records),
              "videos_with_engagement": len(with_eng),
              "best_bucket": None, "best_slot": None,
              "recommendation": "", "weights_changed": False}

    if not with_eng:
        report["recommendation"] = (
            "no engagement data yet — weights unchanged. "
            "Keep making the evergreen + trending mix (docs/content-rules.md); "
            "once views/likes/comments arrive in state.json, weights will "
            "adjust to what actually performs.")
        insights["report"] = report
        _save_json(insights_path, insights)
        print("[insights] no engagement data yet — weights unchanged")
        return insights

    # --- best bucket / slot by average engagement score ----------------
    def _avg(keyfn):
        totals, counts = {}, {}
        for r, s in with_eng:
            k = keyfn(r)
            totals[k] = totals.get(k, 0) + s
            counts[k] = counts.get(k, 0) + 1
        return {k: totals[k] / counts[k] for k in totals}

    bucket_avg = _avg(lambda r: r["bucket"])
    slot_avg = _avg(lambda r: r["slot"])
    best_bucket = max(bucket_avg, key=bucket_avg.get)
    best_slot = max(slot_avg, key=slot_avg.get)
    worst_bucket = min(bucket_avg, key=bucket_avg.get)
    report["best_bucket"] = best_bucket
    report["best_slot"] = best_slot
    report["bucket_avg_score"] = {k: round(v, 1) for k, v in bucket_avg.items()}
    report["slot_avg_score"] = {k: round(v, 1) for k, v in slot_avg.items()}
    report["recommendation"] = (
        f"Make more of '{best_bucket}' (best avg engagement) and favour "
        f"the {best_slot} slot; make less of '{worst_bucket}' — but never "
        f"drop any bucket entirely.")

    # --- adjust weights, bounded, never zeroing ------------------------
    changed = False
    if yaml is not None and os.path.exists(config_path):
        with open(config_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        weights = dict(cfg.get("bucket_weights") or {})
        if best_bucket in weights:
            weights[best_bucket] = min(
                WEIGHT_MAX, weights[best_bucket] + WEIGHT_STEP)
            changed = True
        if worst_bucket in weights and worst_bucket != best_bucket:
            weights[worst_bucket] = max(
                WEIGHT_MIN, weights[worst_bucket] - WEIGHT_STEP)
            changed = True
        if changed:
            cfg["bucket_weights"] = weights
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
            report["weights_changed"] = True
            report["new_bucket_weights"] = weights
    insights["report"] = report
    _save_json(insights_path, insights)
    print(f"[insights] best bucket: {best_bucket}, best slot: {best_slot}, "
          f"weights_changed={report['weights_changed']}")
    return insights


def main():
    ap = argparse.ArgumentParser(description="Agent 5: learn from insights.")
    ap.add_argument("--state", default="state.json")
    ap.add_argument("--insights", default="output/insights.json")
    ap.add_argument("--config", default="config/topics.yaml")
    a = ap.parse_args()
    learn(a.state, a.insights, a.config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
