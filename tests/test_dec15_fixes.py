#!/usr/bin/env python3
"""Dec 15 fixes for the flaws admitted in the Dec 14 sample:
1. Hashtag regex was double-escaped, stripping every Hindi hashtag
   (only "#indian" + brand shipped); generic category is not a tag.
2. Evergreen script said the hook number three times (87.58).
3. Filler claimed every record is "almost impossible to break".
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)

from gen_meta import deterministic_meta  # noqa: E402
from scripts.agents.evergreen_agent import build_script, load_bank  # noqa: E402


class TestDec15Fixes(unittest.TestCase):
    def setUp(self):
        self.rec = [r for r in load_bank() if r["id"] == "neeraj-gold"][0]
        self.script = build_script(self.rec)

    def test_hook_number_at_most_twice(self):
        self.assertLessEqual(self.script.count("87.58"), 2)

    def test_no_unbreakable_claim(self):
        for rec in load_bank():
            self.assertNotIn("तोड़ना लगभग नामुमकिन", build_script(rec))

    def test_no_banned_hedge_in_any_record(self):
        for rec in load_bank():
            script = build_script(rec)
            for phrase in ("कहा जाता है", "पुष्टि बाकी", "चर्चा में है"):
                self.assertNotIn(phrase, script, rec["id"])

    def test_hindi_hashtags_and_no_generic_category(self):
        meta = deterministic_meta(self.script, "87.58 मीटर — नीरज चोपड़ा",
                                  "indian")
        self.assertNotIn("#indian", meta["hashtags"])
        self.assertNotIn("indian", meta["tags"])
        self.assertIn("#नीरजचोपड़ा", meta["hashtags"])
        self.assertGreaterEqual(len(meta["hashtags"]), 4)
        self.assertIn("#CelebrityNewx", meta["hashtags"])


if __name__ == "__main__":
    unittest.main()
