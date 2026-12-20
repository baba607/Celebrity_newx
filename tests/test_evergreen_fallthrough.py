#!/usr/bin/env python3
"""Evergreen fallthrough: a quiet news day must never kill the slot.

Runs #22/#23 (Dec 13, 2026): 0 verified stories made gen_scripts.py
exit 1, run.py invoked it with check=True and no try/except, the
CalledProcessError killed the slot, and the evergreen-records
fallback was never reached — no video at all, twice. Anil's rule:
when no verified news video can be made, make an evergreen records
video — never nothing, never filler.

The fix, pinned here:
- gen_scripts.py treats "no news video possible" (0 verified, or
  every item fact-less/rejected) as a clean outcome: it writes an
  explicit empty drafts file and exits 0. The quality gate is
  unchanged — no script from unverified or fact-less news.
- run.py: no news step may kill the slot. fetch_news failure skips
  the news path entirely (news.json would be stale); gen_scripts
  failure means drafts=[] (a stale drafts.json is NEVER loaded).
  Both fall through to the evergreen fallback, loudly logged.
- If the evergreen fallback itself fails, the slot still fails
  honestly with exit 1.
No network, no keys, nothing posted (dry-run + mocked subprocess).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import gen_scripts  # noqa: E402
import run as run_mod  # noqa: E402

EVERGREEN = {"record_id": "lara-400", "script": "रिकॉर्ड। " * 30,
             "hook": "हुक", "category": "cricket", "who": "Brian Lara"}

STALE_DRAFT = {"topic_id": "news-2026-12-12-cricket", "slot": "06:00",
               "script": "कल की खबर। " * 30, "hook": "कल का हुक",
               "bank_topic_id": None}


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


class TestGenScriptsEmptyDrafts(unittest.TestCase):
    def _run_main(self, verified, generate=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = tmp.name
        vpath = os.path.join(d, "verified.json")
        _write_json(vpath, verified)
        npath = os.path.join(d, "news.json")
        _write_json(npath, {"items": []})
        tpath = os.path.join(d, "topics.json")
        _write_json(tpath, {"topics": []})
        opath = os.path.join(d, "output", "drafts.json")
        argv = ["gen_scripts.py", "--news", npath, "--verified",
                vpath, "--topics", tpath, "--out", opath,
                "--slot", "06:00"]
        patches = [mock.patch.object(sys, "argv", argv)]
        if generate is not None:
            patches.append(mock.patch.object(
                gen_scripts, "generate_script", side_effect=generate))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        gen_scripts.main()  # must not raise SystemExit
        with open(opath, encoding="utf-8") as f:
            return json.load(f)

    def test_zero_verified_writes_empty_drafts_and_exits_clean(self):
        # The exact runs #22/#23 situation: verified file exists but
        # nothing in it is usable.
        out = self._run_main(
            {"selected": [],
             "items": [{"title": "अफवाह", "usable": False,
                        "status": "UNVERIFIED"}]})
        self.assertEqual(out, {"slot": "06:00", "drafts": []})

    def test_all_factless_writes_empty_drafts_and_exits_clean(self):
        # Verified story exists but no script can be built from it
        # (fact-less) — still a clean empty outcome, never filler.
        out = self._run_main(
            {"selected": [{"title": "भारत ने मैच जीता",
                           "source": "Example", "topic": "cricket",
                           "status": "VERIFIED",
                           "published_at": "2026-12-13T00:00:00+00:00"}]},
            generate=lambda item, topic: None)
        self.assertEqual(out, {"slot": "06:00", "drafts": []})


class TestRunSlotFallthrough(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)
        os.makedirs("output", exist_ok=True)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def _run_slot(self, returncodes, drafts_file=None):
        """run_slot with mocked subprocess. returncodes maps a
        command substring to its exit code (default 0). fake_run
        honours check=True exactly like real subprocess, so a
        check=True creeping back onto a news step fails the test."""
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            rc = 0
            for needle, code in returncodes.items():
                if any(needle in str(a) for a in cmd):
                    rc = code
            if kw.get("check") and rc != 0:
                raise subprocess.CalledProcessError(rc, cmd)
            return subprocess.CompletedProcess(cmd, rc)

        def fake_load(path, default):
            if path == "topics.json":
                return {"topics": []}
            if path == "state.json":
                return {"posts": []}
            if path == "output/evergreen.json":
                return dict(EVERGREEN)
            if path == "output/drafts.json":
                return drafts_file if drafts_file is not None else default
            return default

        def fake_exists(path):
            return path in ("output/verified_news.json",
                            "output/evergreen.json")

        with mock.patch.object(run_mod, "subprocess") as fake_sub, \
                mock.patch.object(run_mod, "load_json",
                                  side_effect=fake_load), \
                mock.patch.object(run_mod, "retry_vault",
                                  return_value=False), \
                mock.patch.object(run_mod, "post_prebuilt",
                                  return_value=None), \
                mock.patch.object(run_mod, "generate_meta",
                                  return_value={"title": "t",
                                                "hashtags": []}), \
                mock.patch.object(run_mod, "save_json"), \
                mock.patch.object(run_mod, "add_to_vault",
                                  return_value="entry"), \
                mock.patch.object(run_mod, "publish_all",
                                  return_value=({}, [])), \
                mock.patch.object(run_mod, "_photo_credits",
                                  return_value=""), \
                mock.patch.object(run_mod, "_use_remote_vault",
                                  return_value=False), \
                mock.patch("os.path.exists", side_effect=fake_exists):
            fake_sub.run.side_effect = fake_run
            rc = run_mod.run_slot("06:00", True)
        return rc, calls

    def _assert_evergreen_built(self, calls):
        video_calls = [c for c in calls
                       if any("newstyle_video.py" in str(a) for a in c)]
        self.assertEqual(len(video_calls), 1)
        self.assertIn("--script", video_calls[0])
        self.assertIn("output/evergreen_script.txt", video_calls[0])

    def test_gen_scripts_failure_reaches_evergreen_not_death(self):
        # Runs #22/#23: gen_scripts exits 1. A stale drafts.json from
        # an earlier run is sitting there — it must be ignored, the
        # evergreen video must be built, the slot must not die.
        rc, calls = self._run_slot(
            {"gen_scripts.py": 1},
            drafts_file={"slot": "06:00", "drafts": [STALE_DRAFT]})
        self.assertEqual(rc, 0)
        self.assertTrue(any("gen_scripts.py" in str(a)
                            for c in calls for a in c))
        self._assert_evergreen_built(calls)

    def test_fetch_failure_skips_news_and_reaches_evergreen(self):
        # fetch_news exits 1 (no fresh news / feeds down): pipeline
        # and gen_scripts must not run on stale news.json; evergreen
        # is built instead.
        rc, calls = self._run_slot({"fetch_news.py": 1})
        self.assertEqual(rc, 0)
        self.assertFalse(any("gen_scripts.py" in str(a)
                             for c in calls for a in c))
        self.assertFalse(any("agents.pipeline" in str(a)
                             for c in calls for a in c))
        self._assert_evergreen_built(calls)

    def test_zero_drafts_reaches_evergreen(self):
        # The normal quiet-day path after the gen_scripts fix:
        # everything exits 0, drafts is empty, evergreen is built.
        rc, calls = self._run_slot(
            {}, drafts_file={"slot": "06:00", "drafts": []})
        self.assertEqual(rc, 0)
        self._assert_evergreen_built(calls)

    def test_evergreen_failure_still_fails_honestly(self):
        # No news AND evergreen broken: exit 1, never silent success.
        with self.assertRaises(SystemExit):
            self._run_slot({"gen_scripts.py": 1,
                            "evergreen_agent": 1},
                           drafts_file={"slot": "06:00", "drafts": []})


if __name__ == "__main__":
    unittest.main()
