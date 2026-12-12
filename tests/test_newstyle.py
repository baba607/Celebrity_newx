#!/usr/bin/env python3
"""Tests for the new one-photo daily pipeline (scripts/newstyle_video.py).

Anil, 2026-12-10: ONE photo only per video, full-bleed, slow Ken Burns
zoom/pan, dark gradient so text is always readable, headline on top
(big bold gold) + 6-8 detail lines per page with fades, background
music low, only the news on screen — no credit, no source, no filler.
Wrong photo is worse than no photo: generic queries are never
searched and an irrelevant photo is never used.

Also: run.py's two slot builds must invoke newstyle_video.py, never
the old multi-photo make_video.py (mocked subprocess.run).
No network, no keys.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import run as run_mod  # noqa: E402
from newstyle_video import (  # noqa: E402
    CHARACTER_DIR, GENERIC_QUERIES, SAFE_BOTTOM, build_pages,
    fallback_character, is_generic_query, page_time_ranges,
    photo_is_relevant, render_page, resolve_background,
    split_headline_detail, text_bounds,
)


class TestHeadlineDetailSplit(unittest.TestCase):
    def test_headline_never_duplicated_as_detail(self):
        h, d, n = split_headline_detail(
            ["हुक लाइन।", "दूसरी पंक्ति।"], "हुक लाइन।", True)
        self.assertEqual(h, "हुक लाइन।")
        self.assertEqual(d, ["दूसरी पंक्ति।"])
        self.assertTrue(n)

    def test_empty_headline_becomes_first_sentence(self):
        h, d, n = split_headline_detail(
            ["पहली पंक्ति।", "दूसरी पंक्ति।"], "", True)
        self.assertEqual(h, "पहली पंक्ति।")
        self.assertEqual(d, ["दूसरी पंक्ति।"])
        self.assertTrue(n)

    def test_single_sentence_narrated_once(self):
        h, d, n = split_headline_detail(["अकेली पंक्ति।"], "", True)
        self.assertEqual(h, "अकेली पंक्ति।")
        self.assertEqual(d, ["अकेली पंक्ति।"])
        self.assertFalse(n)

    def test_nothing_to_build_raises(self):
        with self.assertRaises(SystemExit):
            split_headline_detail([], "", True)


class TestPageTimeRanges(unittest.TestCase):
    def test_first_page_visible_from_zero_while_headline_spoken(self):
        # Headline 5s + two detail sentences of 10s each on page 1,
        # one 10s sentence on page 2; video 40s.
        pages = [(["s1", "s2"], ["l1", "l2"]), (["s3"], ["l3"])]
        ranges = page_time_ranges(pages, [5.0, 10.0, 10.0, 10.0],
                                  True, 40.0)
        self.assertEqual(ranges[0][0], 0.0)
        self.assertAlmostEqual(ranges[0][1], 5.0 + 0.3 + 10.0 + 0.3 + 10.0)
        self.assertAlmostEqual(ranges[1][0], 5.0 + 0.3 + 10.0 + 0.3 + 10.0 + 0.3)
        self.assertEqual(ranges[1][1], 40.0)

    def test_unspoken_headline_starts_first_page_at_zero(self):
        pages = [(["s1"], ["l1"]), (["s2"], ["l2"])]
        ranges = page_time_ranges(pages, [10.0, 10.0], False, 25.0)
        self.assertEqual(ranges[0][0], 0.0)
        self.assertAlmostEqual(ranges[1][0], 10.3)
        self.assertEqual(ranges[1][1], 25.0)


class TestPagination(unittest.TestCase):
    def test_pages_hold_at_most_8_lines(self):
        sents = [f"वाक्य संख्या {i} में एक पूरी खबर है जो काफी लंबी है।"
                 for i in range(20)]
        pages = build_pages(sents, "बड़ी खबर")
        self.assertTrue(pages)
        for page_sents, page_lines in pages:
            self.assertLessEqual(len(page_lines), 8)
        # Every detail sentence appears on exactly one page.
        flat = [s for page_sents, _ in pages for s in page_sents]
        self.assertEqual(len(flat), len(sents))

    def test_headline_is_not_a_detail_line(self):
        pages = build_pages(["पहली पंक्ति।", "दूसरी पंक्ति।"],
                            "मेरी हेडलाइन")
        for _, page_lines in pages:
            self.assertNotIn("मेरी हेडलाइन", page_lines)


class TestGenericQueryBlocklist(unittest.TestCase):
    def test_generic_words_are_never_searched(self):
        for q in ("box office", "cricket", "bollywood", "match",
                  "news", "viral", "records", "sports news",
                  "breaking news", "india", "film"):
            self.assertTrue(is_generic_query(q), q)
            self.assertIn(q, GENERIC_QUERIES)

    def test_person_and_film_names_are_searchable(self):
        self.assertFalse(is_generic_query("मिथुन चक्रवर्ती"))
        self.assertFalse(is_generic_query("Rohit Sharma"))
        self.assertFalse(is_generic_query("ईठा"))

    def test_empty_query_is_generic(self):
        self.assertTrue(is_generic_query(""))
        self.assertTrue(is_generic_query("  "))
        self.assertTrue(is_generic_query("ab"))


class TestPhotoRelevance(unittest.TestCase):
    def test_matching_title_token_is_relevant(self):
        photo = {"title": "File:Rohit Sharma at Wankhede 2024.jpg"}
        self.assertTrue(photo_is_relevant(photo, "Rohit Sharma"))

    def test_unrelated_photo_is_rejected(self):
        # Dec 10: a rock band photo stood in for a cricket story.
        photo = {"title": "File:Rock band performing on stage.jpg"}
        self.assertFalse(photo_is_relevant(photo, "Rohit Sharma"))

    def test_literal_box_photo_is_rejected(self):
        # Dec 10: a literal post-office box stood in for "box office".
        photo = {"title": "File:Post office box in Mumbai.jpg"}
        self.assertFalse(photo_is_relevant(photo, "Jawan box office"))


class TestRunSlotUsesNewstyle(unittest.TestCase):
    """run_slot must build with scripts/newstyle_video.py (not the old
    multi-photo make_video.py) on both the news path (--drafts) and
    the evergreen path (--script)."""

    def setUp(self):
        # The evergreen path writes output/evergreen_script.txt —
        # keep that in a temp dir, never in the repo.
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)
        os.makedirs("output", exist_ok=True)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def _run_slot(self, pair_result, evergreen_data=None):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def fake_load(path, default):
            if path == "topics.json":
                return {"topics": [{
                    "id": "t1", "script": "स्क्रिप्ट। " * 30,
                    "hook": "हुक", "topic": "cricket", "slot": "06:00"}]}
            if path == "state.json":
                return {"posts": []}
            if path == "output/evergreen.json":
                return evergreen_data or {}
            return default

        def fake_exists(path):
            return path == "output/evergreen.json" and evergreen_data is not None

        with mock.patch.object(run_mod, "subprocess") as fake_sub, \
                mock.patch.object(run_mod, "load_json",
                                  side_effect=fake_load), \
                mock.patch.object(run_mod, "retry_vault",
                                  return_value=False), \
                mock.patch.object(run_mod, "post_prebuilt",
                                  return_value=None), \
                mock.patch.object(run_mod, "pick_paired_topic_draft",
                                  return_value=pair_result), \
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

    def test_news_path_uses_newstyle_video(self):
        topic = {"id": "t1", "script": "स्क्रिप्ट। " * 30,
                 "hook": "हुक", "topic": "cricket"}
        draft = {"topic_id": "news-2026-12-11-cricket", "slot": "06:00",
                 "script": "स्क्रिप्ट। " * 30, "hook": "हुक",
                 "bank_topic_id": "t1"}
        rc, calls = self._run_slot((topic, draft))
        self.assertEqual(rc, 0)
        video_calls = [c for c in calls
                       if any("newstyle_video.py" in str(a) for a in c)]
        self.assertEqual(len(video_calls), 1)
        # The builder gets ONLY the paired draft (run #16: drafts[0]
        # was a different story than the topic) and must verify the
        # pairing itself.
        self.assertIn("--drafts", video_calls[0])
        self.assertIn("output/selected_draft.json", video_calls[0])
        self.assertIn("--expect-topic-id", video_calls[0])
        self.assertIn("t1", video_calls[0])
        self.assertNotIn("output/drafts.json", video_calls[0])
        self.assertFalse(any("make_video.py" in str(a)
                             for c in calls for a in c))

    def test_evergreen_path_uses_newstyle_video(self):
        ev = {"record_id": "lara-400", "script": "रिकॉर्ड। " * 30,
              "hook": "हुक", "category": "cricket",
              "who": "Brian Lara"}
        rc, calls = self._run_slot((None, None), evergreen_data=ev)
        self.assertEqual(rc, 0)
        video_calls = [c for c in calls
                       if any("newstyle_video.py" in str(a) for a in c)]
        self.assertEqual(len(video_calls), 1)
        self.assertIn("--script", video_calls[0])
        self.assertIn("output/evergreen_script.txt", video_calls[0])
        self.assertFalse(any("make_video.py" in str(a)
                             for c in calls for a in c))


class TestTopAlignedLayout(unittest.TestCase):
    # Dec 11: detail sat in the lower-middle, left a big empty gap
    # and ran under the platform UI. Text must be TOP-aligned:
    # headline at top, detail immediately below, nothing below
    # y=1440 (bottom ~25% is covered by YouTube/IG UI).

    def test_one_line_page_stays_in_top_safe_zone(self):
        page = render_page(["भारत ने मैच जीता।"],
                           "121 रन — रोहित शर्मा ने ये कैसे कर दिखाया?")
        bounds = text_bounds(page)
        self.assertIsNotNone(bounds)
        self.assertLess(bounds[1], 300)  # starts near the top
        self.assertLessEqual(bounds[3], SAFE_BOTTOM)

    def test_eight_line_page_stays_in_top_safe_zone(self):
        lines = [f"भारत ने मैच जीता, पंक्ति {i}।" for i in range(1, 9)]
        page = render_page(lines, "391 रन, 30 लाख — आईपीएल ऑक्शन ने "
                                  "ये कैसे कर दिखाया?")
        bounds = text_bounds(page)
        self.assertIsNotNone(bounds)
        self.assertLessEqual(bounds[3], SAFE_BOTTOM)

    def test_short_story_leaves_bottom_empty(self):
        page = render_page(["भारत ने मैच जीता।"],
                           "121 रन — रोहित शर्मा ने ये कैसे कर दिखाया?")
        bounds = text_bounds(page)
        # One detail line ends well above the covered zone — the
        # bottom stays empty (photo showing) instead of centring.
        self.assertLess(bounds[3], 1000)


class TestCharacterFallback(unittest.TestCase):
    # Dec 11: a build with no photo must use an AI character image,
    # not a blank dark background.

    def test_fallback_character_returns_existing_file(self):
        path = fallback_character("06:00")
        self.assertIsNotNone(path)
        self.assertTrue(os.path.exists(path), path)
        self.assertTrue(path.startswith(CHARACTER_DIR))

    def test_fallback_is_deterministic_per_slot(self):
        self.assertEqual(fallback_character("06:00"),
                         fallback_character("06:00"))

    def test_no_photo_uses_character_not_blank(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("newstyle_video.resolve_photo",
                            return_value=(None, "")):
                path, credit, source = resolve_background(
                    "कुछ भी", d, slot="06:00")
        self.assertEqual(source, "character")
        self.assertTrue(os.path.exists(path), path)
        self.assertIn("characters", path)

    def test_no_character_falls_back_to_dark(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("newstyle_video.CHARACTER_DIR",
                            os.path.join(d, "empty")), \
                 mock.patch("newstyle_video.resolve_photo",
                            return_value=(None, "")):
                path, credit, source = resolve_background(
                    "कुछ भी", d, slot="06:00")
            # Assertions stay inside the TemporaryDirectory block:
            # the dark background is rendered into it.
            self.assertEqual(source, "dark")
            self.assertTrue(os.path.exists(path), path)


if __name__ == "__main__":
    unittest.main()
