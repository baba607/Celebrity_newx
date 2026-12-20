#!/usr/bin/env python3
"""Regression tests for the Dec 14, 2026 fresh-sample defects.

The dry-run evergreen video (P. Jairaj 70-year career) proved the
fallthrough works but shipped six defects:
1. Headline rendered only "70 साल — पी." — sentence splitting cut at
   the period in "पी. जयराज" (TTS/detail lines too).
2. A Bollywood story got a cartoon cricket boy in a stadium —
   character fallback ignored the story category.
3. Evergreen script stated the same 70-year/1929/Guinness fact three
   times, follow-CTA before the final sentence, grammar slips.
4. Description pasted the full script twice, second copy truncated
   mid-word.
5. Title carried a lowercase generic "bollywood |" prefix.
6. A stale Dec 10 post_now.json marker made a dry-run copy the old
   Ronaldo video as if fresh.
No network, no keys, nothing posted.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "agents"))
sys.path.insert(0, ROOT)

import run as run_mod  # noqa: E402
from article_body import (  # noqa: E402
    split_script_sentences, split_sentences)
from gen_meta import (  # noqa: E402
    dedupe_description, deterministic_meta, strip_generic_title_prefix,
    validate_meta)
from make_video import sentences as tts_sentences  # noqa: E402
from newstyle_video import (  # noqa: E402
    character_category, fallback_character, resolve_background)
from scripts.agents.evergreen_agent import build_script, load_bank  # noqa: E402
from script_agent import sentence_overlap  # noqa: E402
from word_captions import _sentences as caption_sentences  # noqa: E402

JAIRAJ_SCRIPT = (
    "70 साल — पी. जयराज ने ये कैसे कर दिखाया? "
    "पी. जयराज ने 70 साल तक लगातार एक्टिंग की। "
    "डॉ. शर्मा ने श्री. वर्मा से बात की।")


class TestAbbreviationSplitting(unittest.TestCase):
    def test_headline_keeps_full_name(self):
        sents = split_script_sentences(JAIRAJ_SCRIPT)
        self.assertEqual(sents[0], "70 साल — पी. जयराज ने ये कैसे कर दिखाया?")
        self.assertNotIn("70 साल — पी.", sents)

    def test_tts_and_caption_splitters_agree(self):
        for splitter in (tts_sentences, caption_sentences):
            sents = splitter(JAIRAJ_SCRIPT)
            self.assertIn("पी. जयराज", sents[0])
            self.assertTrue(sents[0].endswith("दिखाया?"))

    def test_latin_initial_and_decimal(self):
        sents = split_script_sentences(
            "P. Jairaj acted for 70 years. Bolt ran 9.58 seconds. "
            "That is fast.")
        self.assertEqual(sents[0], "P. Jairaj acted for 70 years.")
        self.assertEqual(sents[1], "Bolt ran 9.58 seconds.")

    def test_real_sentence_end_still_splits(self):
        sents = split_script_sentences("यह सच है. अगली खबर आई।")
        self.assertEqual(sents, ["यह सच है.", "अगली खबर आई।"])

    def test_body_splitter_keeps_abbreviation(self):
        sents = split_sentences(
            "पी. जयराज ने 1929 में डेब्यू किया था और 70 साल तक फिल्मों "
            "में काम किया था। ललिता पवार के साथ वे रिकॉर्ड में दर्ज हैं।")
        self.assertTrue(sents[0].startswith("पी. जयराज"))


class TestCategoryCharacter(unittest.TestCase):
    def test_bollywood_never_gets_cricket_boy(self):
        for slot in ("06:00", "11:00", "15:00"):
            path = fallback_character(slot, category="bollywood")
            self.assertIsNotNone(path)
            self.assertNotIn("cricket", os.path.basename(path))

    def test_cricket_gets_cricket_character(self):
        path = fallback_character("15:00", category="cricket")
        self.assertIn("cricket", os.path.basename(path))

    def test_other_sport_never_cricket_or_lehenga(self):
        for cat in ("football", "hockey", "olympic", "wwe"):
            path = fallback_character("15:00", category=cat)
            self.assertNotIn("cricket", os.path.basename(path))
            self.assertNotIn("lehenga", os.path.basename(path))

    def test_category_inferred_from_script(self):
        self.assertEqual(character_category(
            "", "पी. जयराज ने फिल्मों में काम किया"), "film")
        self.assertEqual(character_category(
            "", "क्रिकेट में 100 शतक बने"), "cricket")
        path = fallback_character(
            "15:00", script="बॉलीवुड फिल्म का रिकॉर्ड टूटा")
        self.assertNotIn("cricket", os.path.basename(path))

    def test_resolve_background_threads_category(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("newstyle_video.resolve_photo",
                            return_value=(None, "")):
                path, _credit, source = resolve_background(
                    "पी. जयराज", d, slot="15:00", category="bollywood",
                    script=JAIRAJ_SCRIPT)
        self.assertEqual(source, "character")
        self.assertNotIn("cricket", os.path.basename(path))


class TestEvergreenScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bank = {r["id"]: r for r in load_bank(
            os.path.join(ROOT, "data", "records.json"))}

    def test_jairaj_fact_stated_once_cta_last(self):
        script = build_script(self.bank["jairaj-70-year-career"])
        # The explanation restated `what` twice — both repeats dropped.
        self.assertEqual(script.count("1929 में डेब्यू"), 1)
        self.assertEqual(script.count("गिनीज वर्ल्ड रिकॉर्ड"), 1)
        self.assertTrue(script.rstrip().endswith("फॉलो करें।"))
        self.assertNotIn("किया है।", script)  # grammar slip gone
        self.assertNotIn("1929-1999 को", script)
        self.assertTrue(600 <= len(script) <= 1250)

    def test_no_body_near_duplicates_in_bank(self):
        # Hook (sentence 0) is derived from the fact by design; body
        # sentences after it must not restate each other. List-format
        # records read a numbered list, so their fragments are exempt.
        for rec in self.bank.values():
            if rec.get("format") == "list":
                continue
            sents = split_script_sentences(build_script(rec))[1:]
            for i in range(len(sents)):
                for j in range(i + 1, len(sents)):
                    self.assertLess(
                        sentence_overlap(sents[i], sents[j]), 0.60,
                        f"{rec['id']}: {sents[i][:50]} || {sents[j][:50]}")

    def test_world_record_gets_no_sports_filler(self):
        # Dec 14 v2 (Burj Khalifa) padding called a building a sports
        # record ("खेलों के इतिहास", "खिलाड़ी") — category-matched
        # filler only.
        script = build_script(self.bank["burj-khalifa-tallest"])
        self.assertNotIn("खेलों के इतिहास", script)
        self.assertNotIn("खिलाड़ी", script)

    def test_cta_is_last_sentence_for_whole_bank(self):
        for rec in self.bank.values():
            script = build_script(rec)
            self.assertTrue(script.rstrip().endswith("फॉलो करें।"),
                            rec["id"])


class TestDescriptionAndTitle(unittest.TestCase):
    def test_description_script_once_never_truncated(self):
        script = JAIRAJ_SCRIPT + " यह रिकॉर्ड आज भी खास है।" * 5
        meta = deterministic_meta(
            script, hook="70 साल — पी. जयराज ने ये कैसे कर दिखाया?",
            topic="bollywood")
        self.assertEqual(meta["description"].count("पी. जयराज ने 70 साल"), 1)
        self.assertNotIn("…", meta["description"])

    def test_dedupe_description_drops_truncated_repeat(self):
        full = "पी. जयराज ने 70 साल तक फिल्मों में काम किया था।" * 4
        text = f"{full}\n\n{full[:80]}…\n\nफॉलो करें @celebrity_newx"
        out = dedupe_description(text)
        self.assertEqual(out.count("पी. जयराज"), 4)
        self.assertIn("फॉलो करें", out)

    def test_no_generic_title_prefix(self):
        meta = deterministic_meta(
            JAIRAJ_SCRIPT,
            hook="70 साल — पी. जयराज ने ये कैसे कर दिखाया?",
            topic="bollywood")
        self.assertEqual(
            meta["title"],
            "70 साल — पी. जयराज ने ये कैसे कर दिखाया? | Celebrity_newx")
        self.assertEqual(
            strip_generic_title_prefix(
                "bollywood | 70 साल का रिकॉर्ड | Celebrity_newx"),
            "70 साल का रिकॉर्ड | Celebrity_newx")
        validated = validate_meta(
            {"title": "cricket | 213 रन का रिकॉर्ड | Celebrity_newx",
             "hashtags": []}, JAIRAJ_SCRIPT)
        self.assertFalse(validated["title"].lower().startswith("cricket"))


class TestTitleAndWhenWherePolish(unittest.TestCase):
    def test_long_hook_title_not_dangling(self):
        hook = ("मेस्सी के 8 बैलन डी'ओर — लियोनेल मेस्सी (अर्जेंटीना) "
                "के साथ ऐसा क्यों हुआ?")
        meta = deterministic_meta("मेस्सी का रिकॉर्ड है। " * 10,
                                  hook=hook, topic="football")
        self.assertIn("हुआ?", meta["title"])
        self.assertLessEqual(len(meta["title"]), 90)

    def test_when_phrase_in_where_not_garbled(self):
        bank = {r["id"]: r for r in load_bank(
            os.path.join(ROOT, "data", "records.json"))}
        script = build_script(bank["messi-8-ballon"])
        self.assertNotIn("2023 में बना था", script)
        self.assertIn("2009-2023 के दौरान बना था — 2009 से 2012 तक",
                      script)


class TestStalePostNowMarker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)
        os.makedirs("output", exist_ok=True)
        with open("output/newstyle_sample.mp4", "wb") as f:
            f.write(b"fake-video-bytes")

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def _write_marker(self, spec):
        with open("output/post_now.json", "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False)

    def _spec(self, **extra):
        spec = {"video": "output/newstyle_sample.mp4",
                "topic_id": "ronaldo-900-newstyle", "slot": "15:00",
                "script": "test", "meta": {"title": "t"}}
        spec.update(extra)
        return spec

    def test_stale_dated_marker_ignored_not_copied(self):
        self._write_marker(self._spec(date="2026-12-10"))
        self.assertIsNone(run_mod.post_prebuilt(
            {"posts": []}, "15:00", True))
        self.assertFalse(os.path.exists("output/video_1500.mp4"))
        self.assertFalse(os.path.exists("output/meta.json"))

    def test_stale_undated_marker_ignored(self):
        self._write_marker(self._spec())
        old = time.time() - 4 * 86400
        os.utime("output/post_now.json", (old, old))
        self.assertIsNone(run_mod.post_prebuilt(
            {"posts": []}, "15:00", True))
        self.assertFalse(os.path.exists("output/video_1500.mp4"))

    def test_todays_marker_still_posts(self):
        self._write_marker(self._spec(
            date=run_mod._today_ist().isoformat()))
        self.assertEqual(run_mod.post_prebuilt(
            {"posts": []}, "15:00", True), 0)
        self.assertTrue(os.path.exists("output/video_1500.mp4"))


if __name__ == "__main__":
    unittest.main()
