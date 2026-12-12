#!/usr/bin/env python3
"""Story pairing: the video's script, hook, title and description must
all belong to ONE story.

Run #16 (Dec 11, 2026): the title/meta came from topic
bollywood-1500-03 (Rohit Sharma ODI future) while the video was built
from drafts[0] — the Shikhar Mohan / IPL auction draft. Three stories
in one video. Root cause: run.py picked the topic from the bank
(first unposted topic) independently of the draft used to build the
video (drafts[0]); when the bank's slot topics were already filled by
an earlier gen_scripts run, the fresh drafts never entered the bank
and the two orderings diverged. There was no identity check anywhere.

The fix: the draft is the single source of truth. run.py pairs a
draft with its bank topic (by bank_topic_id stamped at fill time, or
by script fingerprint) and synthesises the topic from the draft when
no bank entry exists. A mismatch fails the build — never ships.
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

import gen_scripts  # noqa: E402
import run as run_mod  # noqa: E402

ROHIT_SCRIPT = ("सब कुछ है'- वनडे के फ्यूचर पर रोहित शर्मा ने दिया दिल "
                "जीतने वाला बयान। रोहित ने दिया करारा जवाब, बताई तीनों "
                "फॉर्मेट की असली अहमियत।")
ROHIT_HOOK = ("सब कुछ है'- वनडे के फ्यूचर पर रोहित शर्मा ने दिया दिल "
              "जीतने वाला बयान")

SHIKHAR_SCRIPT = ("391 रन, 30 लाख — आईपीएल ऑक्शन ने ये कैसे कर दिखाया? "
                  "झारखंड के शिखर मोहन ने घरेलू क्रिकेट में कमाल का "
                  "खेल दिखाया है। 7 टी20 मैचों में वह शतक भी ठोक चुके "
                  "हैं। उनका स्ट्राइक रेट 153 का है।")
SHIKHAR_HOOK = "391 रन, 30 लाख — आईपीएल ऑक्शन ने ये कैसे कर दिखाया?"


def _run16_bank():
    """Bank as it stood for run #16: both 15:00 topics filled and
    unposted; the Rohit topic is FIRST in bank order."""
    return {"topics": [
        {"id": "bollywood-1500-03", "slot": "15:00",
         "script": ROHIT_SCRIPT, "hook": ROHIT_HOOK,
         "topic": "bollywood"},
        {"id": "hollywood-1500-05", "slot": "15:00",
         "script": SHIKHAR_SCRIPT, "hook": SHIKHAR_HOOK,
         "topic": "hollywood"},
    ]}


def _run16_drafts():
    """Drafts as gen_scripts wrote them for run #16: the fresh
    Shikhar draft is FIRST (drafts[0] is what the video builder
    used)."""
    return [
        {"topic_id": "news-2026-12-11-hollywood", "slot": "15:00",
         "script": SHIKHAR_SCRIPT, "hook": SHIKHAR_HOOK,
         "stock_query": "hollywood", "bank_topic_id": "hollywood-1500-05"},
        {"topic_id": "news-2026-12-11-bollywood", "slot": "15:00",
         "script": ROHIT_SCRIPT, "hook": ROHIT_HOOK,
         "stock_query": "bollywood", "bank_topic_id": "bollywood-1500-03"},
    ]


class TestRun16MismatchReproduced(unittest.TestCase):
    """The OLD pairing (first unposted bank topic + drafts[0])
    produces the run #16 mismatch: Rohit title with a Shikhar video.
    This test documents the bug mechanism — it passes as a regression
    record of what went wrong. The old pick_topic API itself is gone;
    the pairing must now go through pick_paired_topic_draft."""

    def test_old_pairing_mismatches(self):
        bank = _run16_bank()
        state = {"posts": []}
        # Old logic, inlined: first unposted bank topic in bank order.
        topic = next(
            t for t in bank["topics"]
            if t.get("slot") == "15:00" and t.get("script"))
        draft = _run16_drafts()[0]
        self.assertEqual(topic["id"], "bollywood-1500-03")
        self.assertNotEqual(topic["script"], draft["script"],
                            "old pairing: topic and draft are different "
                            "stories (run #16)")

    def test_old_pick_topic_api_is_gone(self):
        self.assertFalse(hasattr(run_mod, "pick_topic"),
                         "pick_topic (first-unposted-bank-topic) must "
                         "not exist anymore — pairing goes through "
                         "pick_paired_topic_draft")


class TestPairedTopicDraft(unittest.TestCase):
    """The NEW pairing never mismatches: the returned topic and draft
    are always the same story."""

    def test_run16_case_pairs_shikhar_with_shikhar(self):
        bank = _run16_bank()
        state = {"posts": []}
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, _run16_drafts(), "15:00")
        self.assertIsNotNone(topic)
        self.assertIsNotNone(draft)
        self.assertEqual(topic["id"], "hollywood-1500-05")
        self.assertEqual(topic["script"], draft["script"])
        self.assertEqual(topic["script"], SHIKHAR_SCRIPT)
        self.assertEqual(topic["hook"], SHIKHAR_HOOK)

    def test_first_draft_is_used_when_bank_matches(self):
        bank = _run16_bank()
        state = {"posts": []}
        drafts = list(reversed(_run16_drafts()))
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, drafts, "15:00")
        self.assertEqual(topic["id"], "bollywood-1500-03")
        self.assertEqual(draft["script"], ROHIT_SCRIPT)

    def test_already_posted_draft_is_skipped(self):
        bank = _run16_bank()
        state = {"posts": [{
            "topic_id": "hollywood-1500-05", "slot": "15:00",
            "fingerprint": run_mod.script_fingerprint(SHIKHAR_SCRIPT)}]}
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, _run16_drafts(), "15:00")
        self.assertEqual(topic["id"], "bollywood-1500-03")
        self.assertEqual(draft["script"], ROHIT_SCRIPT)

    def test_draft_without_bank_entry_synthesises_topic(self):
        # Bank full (all slot topics filled by an older run): the
        # fresh draft has no bank entry — the topic is synthesised
        # FROM the draft, so meta/record still match the video.
        bank = {"topics": [
            {"id": "celebrity-1500-01", "slot": "15:00",
             "script": "पुरानी स्क्रिप्ट। " * 20, "hook": "पुरानी हुक",
             "topic": "celebrity"},
        ]}
        state = {"posts": []}
        drafts = [{"topic_id": "news-2026-12-11-hollywood", "slot": "15:00",
                   "script": SHIKHAR_SCRIPT, "hook": SHIKHAR_HOOK,
                   "stock_query": "hollywood", "bank_topic_id": None}]
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, drafts, "15:00")
        self.assertIsNotNone(topic)
        self.assertEqual(topic["script"], SHIKHAR_SCRIPT)
        self.assertEqual(topic["hook"], SHIKHAR_HOOK)
        self.assertEqual(topic["topic"], "hollywood")

    def test_no_usable_draft_returns_none(self):
        bank = _run16_bank()
        state = {"posts": [
            {"fingerprint": run_mod.script_fingerprint(ROHIT_SCRIPT)},
            {"fingerprint": run_mod.script_fingerprint(SHIKHAR_SCRIPT)},
        ]}
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, _run16_drafts(), "15:00")
        self.assertIsNone(topic)
        self.assertIsNone(draft)

    def test_other_slot_drafts_ignored(self):
        bank = _run16_bank()
        state = {"posts": []}
        drafts = [{"topic_id": "news-2026-12-11-cricket", "slot": "06:00",
                   "script": SHIKHAR_SCRIPT, "hook": SHIKHAR_HOOK,
                   "stock_query": "cricket"}]
        topic, draft = run_mod.pick_paired_topic_draft(
            bank, state, drafts, "15:00")
        self.assertIsNone(topic)
        self.assertIsNone(draft)


class TestSelectDraftGuard(unittest.TestCase):
    """newstyle_video --expect-topic-id verifies the pairing itself:
    a draft file that holds no draft for the expected topic fails the
    build instead of building the wrong story."""

    def test_select_draft_by_expected_topic_id(self):
        from newstyle_video import select_draft
        import json
        import tempfile
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False,
                encoding="utf-8") as f:
            json.dump({"slot": "15:00", "drafts": _run16_drafts()}, f)
            path = f.name
        d = select_draft(path, "hollywood-1500-05")
        self.assertEqual(d["script"], SHIKHAR_SCRIPT)
        d = select_draft(path, "bollywood-1500-03")
        self.assertEqual(d["script"], ROHIT_SCRIPT)

    def test_select_draft_mismatch_fails(self):
        from newstyle_video import select_draft
        import json
        import tempfile
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False,
                encoding="utf-8") as f:
            json.dump({"slot": "15:00",
                       "drafts": [_run16_drafts()[0]]}, f)
            path = f.name
        # Only the Shikhar draft is in the file; the expected topic
        # is Rohit — the build must fail, never use the wrong draft.
        with self.assertRaises(SystemExit):
            select_draft(path, "bollywood-1500-03")

    def test_select_draft_without_expectation_takes_first(self):
        from newstyle_video import select_draft
        import json
        import tempfile
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False,
                encoding="utf-8") as f:
            json.dump({"slot": "15:00", "drafts": _run16_drafts()}, f)
            path = f.name
        self.assertEqual(select_draft(path)["script"], SHIKHAR_SCRIPT)


class TestGenScriptsStampsBankTopicId(unittest.TestCase):
    # The pairing fix only works if gen_scripts stamps the bank topic
    # id it filled onto the draft (run #16: no identity existed).

    def test_draft_stamped_with_filled_bank_topic_id(self):
        with tempfile.TemporaryDirectory() as d:
            verified = {
                "selected": [{
                    "title": "भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया",
                    "source": "Times of India",
                    "url": "https://example.com/a",
                    "topic": "cricket",
                    "status": "VERIFIED",
                    "published_at": "2026-12-11T00:00:00+00:00",
                }]
            }
            vpath = os.path.join(d, "verified.json")
            with open(vpath, "w", encoding="utf-8") as f:
                json.dump(verified, f, ensure_ascii=False)
            bank = {"topics": [
                {"id": "cricket-1500-02", "slot": "15:00",
                 "script": None},
                {"id": "bollywood-1500-03", "slot": "15:00",
                 "script": "already filled by an earlier run"},
            ]}
            tpath = os.path.join(d, "topics.json")
            with open(tpath, "w", encoding="utf-8") as f:
                json.dump(bank, f, ensure_ascii=False)
            npath = os.path.join(d, "news.json")
            with open(npath, "w", encoding="utf-8") as f:
                json.dump({"items": []}, f, ensure_ascii=False)
            opath = os.path.join(d, "drafts.json")
            fake = {"script": ("भारत ने मैच जीता। रोहित शर्मा ने 121 "
                               "रन बनाए। कमेंट में बताइए। " * 10),
                    "hook": "121 रन — रोहित शर्मा ने ये कैसे कर दिखाया?",
                    "desc_extra": "रोहित शर्मा ने 121 रन बनाए।",
                    "stock_query": "Rohit Sharma"}
            argv = ["gen_scripts.py", "--news", npath, "--verified",
                    vpath, "--topics", tpath, "--out", opath,
                    "--slot", "15:00"]
            with mock.patch.object(sys, "argv", argv), \
                 mock.patch.object(gen_scripts, "generate_script",
                                   return_value=dict(fake)):
                gen_scripts.main()
            with open(opath, encoding="utf-8") as f:
                drafts = json.load(f)["drafts"]
            self.assertEqual(len(drafts), 1)
            # The draft filled the FIRST empty 15:00 bank topic.
            self.assertEqual(drafts[0]["bank_topic_id"],
                             "cricket-1500-02")
            with open(tpath, encoding="utf-8") as f:
                bank_after = json.load(f)
            filled = [t for t in bank_after["topics"]
                      if t["id"] == "cricket-1500-02"][0]
            self.assertEqual(filled["script"], fake["script"])


if __name__ == "__main__":
    unittest.main()
