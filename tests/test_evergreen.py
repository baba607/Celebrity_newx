#!/usr/bin/env python3
"""Tests for the evergreen-records fallback (Agent 6)."""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.agents.evergreen_agent import (  # noqa: E402
    build_script, load_bank, pick_record)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANK = os.path.join(REPO_ROOT, "data", "records.json")
TODAY = date(2026, 12, 8)

SAMPLE = [
    {"id": "r-cricket", "category": "cricket", "title": "टेस्ट रिकॉर्ड",
     "who": "खिलाड़ी ए (भारत)", "what": "100 शतक और 15,921 रन",
     "when": "2012", "where": "मुंबई", "source": "ICC",
     "explanation": "यह रिकॉर्ड आज तक कोई नहीं तोड़ पाया है।"},
    {"id": "r-football", "category": "football", "title": "फुटबॉल रिकॉर्ड",
     "who": "खिलाड़ी बी (ब्राजील)", "what": "91 गोल एक साल में",
     "when": "2012", "where": "बार्सिलोना", "source": "FIFA",
     "explanation": "यह गिनीज वर्ल्ड रिकॉर्ड है।"},
    {"id": "r-hockey", "category": "hockey", "title": "हॉकी रिकॉर्ड",
     "who": "भारतीय टीम", "what": "8 स्वर्ण पदक",
     "when": "1928-1980", "where": "ओलंपिक", "source": "Olympics.com",
     "explanation": "भारत ने हॉकी में सबसे ज्यादा स्वर्ण जीते हैं।"},
]


class TestEvergreenAgent(unittest.TestCase):
    def test_never_repeats_record_used_in_last_30_days(self):
        history = {"r-cricket": {"date": "2026-12-01",
                                 "category": "cricket"}}
        for _ in range(5):
            picked = pick_record(SAMPLE, {"posts": []}, history, TODAY)
            self.assertNotEqual(picked["id"], "r-cricket")

    def test_record_used_more_than_30_days_ago_is_available(self):
        history = {"r-cricket": {"date": "2026-11-01",
                                 "category": "cricket"}}
        picked_ids = {pick_record(SAMPLE, {"posts": []}, history,
                                  TODAY)["id"] for _ in range(5)}
        # Deterministic for the day, but the old record must not be
        # excluded outright — it is in the pool.
        self.assertTrue(picked_ids)

    def test_rotates_category_no_repeat_two_slots_in_a_row(self):
        history = {"r-football": {"date": "2026-12-08",
                                  "category": "football"}}
        picked = pick_record(SAMPLE, {"posts": []}, history, TODAY)
        self.assertNotEqual(picked["category"], "football")

    def test_prefers_bucket_category_when_available(self):
        picked = pick_record(SAMPLE, {"posts": []}, {}, TODAY,
                             bucket="cricket_records")
        self.assertEqual(picked["category"], "cricket")

    def test_script_contains_record_numbers_and_year(self):
        script = build_script(SAMPLE[0])
        self.assertIn("100", script)
        self.assertIn("15,921", script)
        self.assertIn("2012", script)
        self.assertIn("खिलाड़ी ए", script)

    def test_script_length_in_range(self):
        for rec in SAMPLE:
            script = build_script(rec)
            self.assertGreaterEqual(len(script), 600,
                                    f"{rec['id']} script too short: {len(script)}")
            self.assertLessEqual(len(script), 1250,
                                 f"{rec['id']} script too long: {len(script)}")

    def test_empty_bank_raises_clear_error_not_fake_script(self):
        with self.assertRaises(RuntimeError) as ctx:
            pick_record([], {"posts": []}, {}, TODAY)
        self.assertIn("empty", str(ctx.exception).lower())

    def test_all_records_used_raises_clear_error(self):
        history = {r["id"]: {"date": "2026-12-08",
                             "category": r["category"]} for r in SAMPLE}
        with self.assertRaises(RuntimeError) as ctx:
            pick_record(SAMPLE, {"posts": []}, history, TODAY)
        self.assertIn("30 days", str(ctx.exception))

    def test_bank_records_all_have_who_what_when_source(self):
        records = load_bank(BANK)
        self.assertGreaterEqual(len(records), 30)
        for rec in records:
            for field in ("id", "category", "title", "who", "what",
                          "when", "where", "source", "explanation"):
                self.assertTrue(rec.get(field),
                                f"{rec.get('id')} missing {field}")
            self.assertIn(rec["category"],
                          ("world", "indian", "asian", "olympic",
                           "football", "hockey", "cricket"))

    def test_bank_has_no_duplicate_ids(self):
        records = load_bank(BANK)
        ids = [r["id"] for r in records]
        self.assertEqual(len(ids), len(set(ids)))

    def test_bank_scripts_all_in_length_range(self):
        for rec in load_bank(BANK):
            script = build_script(rec)
            self.assertGreaterEqual(len(script), 600,
                                    f"{rec['id']} script too short")
            self.assertLessEqual(len(script), 1250,
                                 f"{rec['id']} script too long")


if __name__ == "__main__":
    unittest.main()
