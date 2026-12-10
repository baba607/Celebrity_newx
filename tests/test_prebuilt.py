#!/usr/bin/env python3
"""Tests for the prebuilt-video path (output/post_now.json).

A ready-made video (e.g. an approved sample) must post exactly as-is
through the same automatic publishers, and never post twice — the
marker file stays in the repo after the run (the workflow only commits
state.json/topics.json), so the state.json topic_id check is the guard.
No network, no keys.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import run as run_mod  # noqa: E402


def _marker(tmp, video="output/newstyle_sample.mp4",
            topic_id="ronaldo-900-newstyle"):
    os.makedirs(os.path.join(tmp, "output"), exist_ok=True)
    with open(os.path.join(tmp, "output", "newstyle_sample.mp4"),
              "wb") as f:
        f.write(b"fake-video-bytes")
    spec = {"video": video, "topic_id": topic_id, "slot": "15:00",
            "script": "test script",
            "meta": {"title": "900 — टेस्ट वीडियो | Celebrity_newx",
                     "description": "test description",
                     "caption": "test caption",
                     "tags": ["test"]}}
    with open(os.path.join(tmp, "output", "post_now.json"), "w",
              encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
    return spec


class TestPostPrebuilt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def test_no_marker_returns_none(self):
        self.assertIsNone(run_mod.post_prebuilt({"posts": []}, "15:00",
                                                True))

    def test_missing_video_returns_1(self):
        os.makedirs("output", exist_ok=True)
        with open("output/post_now.json", "w", encoding="utf-8") as f:
            json.dump({"video": "output/nope.mp4",
                       "topic_id": "x", "meta": {}}, f)
        self.assertEqual(run_mod.post_prebuilt({"posts": []}, "15:00",
                                               False), 1)

    def test_already_posted_skips_without_publishing(self):
        _marker(self.tmp.name)
        state = {"posts": [{"topic_id": "ronaldo-900-newstyle",
                            "slot": "15:00",
                            "status": {"youtube": "yt1",
                                       "facebook": "fb1",
                                       "instagram": "ig1"},
                            "failed_required": []}]}
        with mock.patch.dict(run_mod.PUBLISHERS,
                             {"youtube": mock.Mock(
                                 side_effect=AssertionError("must not post")),
                              "facebook": mock.Mock(
                                  side_effect=AssertionError("must not post")),
                              "instagram": mock.Mock(
                                  side_effect=AssertionError("must not post"))},
                             clear=False):
            self.assertEqual(run_mod.post_prebuilt(state, "15:00",
                                                   False), 0)

    def test_dry_run_records_nothing(self):
        _marker(self.tmp.name)
        state = {"posts": []}
        with mock.patch.dict(run_mod.PUBLISHERS,
                             {"youtube": mock.Mock(
                                 side_effect=AssertionError("must not post")),
                              "facebook": mock.Mock(
                                  side_effect=AssertionError("must not post")),
                              "instagram": mock.Mock(
                                  side_effect=AssertionError("must not post"))},
                             clear=False):
            self.assertEqual(run_mod.post_prebuilt(state, "15:00",
                                                   True), 0)
        self.assertEqual(state["posts"], [])

    def test_live_publishes_all_three_and_records_once(self):
        _marker(self.tmp.name)
        state = {"posts": []}
        fakes = {"youtube": mock.Mock(return_value="yt1"),
                 "facebook": mock.Mock(return_value="fb1"),
                 "instagram": mock.Mock(return_value="ig1"),
                 "threads": mock.Mock(
                     return_value="optional FAILED: not set"),
                 "telegram": mock.Mock(
                     return_value="optional FAILED: not set")}
        with mock.patch.dict(run_mod.PUBLISHERS, fakes, clear=True), \
                mock.patch.object(run_mod, "post_first_comments",
                                  return_value={}) as comments:
            self.assertEqual(run_mod.post_prebuilt(state, "15:00",
                                                   False), 0)
        self.assertEqual(len(state["posts"]), 1)
        entry = state["posts"][0]
        self.assertEqual(entry["topic_id"], "ronaldo-900-newstyle")
        self.assertEqual(entry["status"]["youtube"], "yt1")
        self.assertEqual(entry["status"]["facebook"], "fb1")
        self.assertEqual(entry["status"]["instagram"], "ig1")
        self.assertEqual(entry["failed_required"], [])
        comments.assert_called_once()
        # Marker removed locally; slot-named copy exists for artifacts.
        self.assertFalse(os.path.exists("output/post_now.json"))
        self.assertTrue(os.path.exists("output/video_1500.mp4"))
        self.assertTrue(os.path.exists("output/meta.json"))

    def test_partial_failure_retries_only_missing(self):
        _marker(self.tmp.name)
        state = {"posts": [{"topic_id": "ronaldo-900-newstyle",
                            "slot": "15:00",
                            "status": {"youtube": "yt1",
                                       "facebook": "FAILED: boom",
                                       "instagram": "ig1"},
                            "failed_required": ["facebook"]}]}
        calls = []
        fakes = {"youtube": mock.Mock(
                     side_effect=AssertionError("already posted")),
                 "facebook": mock.Mock(return_value="fb2"),
                 "instagram": mock.Mock(
                     side_effect=AssertionError("already posted")),
                 "threads": mock.Mock(
                     return_value="optional FAILED: not set"),
                 "telegram": mock.Mock(
                     return_value="optional FAILED: not set")}
        with mock.patch.dict(run_mod.PUBLISHERS, fakes, clear=True), \
                mock.patch.object(run_mod, "post_first_comments",
                                  return_value={}):
            self.assertEqual(run_mod.post_prebuilt(state, "15:00",
                                                   False), 0)
        entry = state["posts"][-1]
        self.assertEqual(entry["status"]["youtube"], "yt1")
        self.assertEqual(entry["status"]["facebook"], "fb2")
        self.assertEqual(entry["status"]["instagram"], "ig1")
        self.assertEqual(entry["failed_required"], [])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
