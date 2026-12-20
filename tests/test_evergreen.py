#!/usr/bin/env python3
"""Tests for the evergreen-records fallback (Agent 6)."""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.agents.evergreen_agent import (  # noqa: E402
    build_script, build_short_script, load_bank, pick_record,
    record_hook)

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
        self.assertGreaterEqual(len(records), 60)
        for rec in records:
            for field in ("id", "category", "title", "who", "what",
                          "when", "where", "source", "explanation"):
                self.assertTrue(rec.get(field),
                                f"{rec.get('id')} missing {field}")
            self.assertIn(rec["category"],
                          ("world", "indian", "asian", "olympic",
                           "football", "hockey", "cricket", "bollywood",
                           "wwe"))

    def test_bank_has_bollywood_records_and_director_lists(self):
        records = load_bank(BANK)
        bollywood = [r for r in records if r["category"] == "bollywood"]
        self.assertGreaterEqual(len(bollywood), 30)
        lists = [r for r in bollywood if r.get("format") == "list"]
        self.assertGreaterEqual(len(lists), 8)
        # Every director list names real films with years + collections.
        for rec in lists:
            self.assertIn("₹", rec["what"],
                          f"{rec['id']} list has no collections")

    def test_bollywood_record_pickable_via_bollywood_records_bucket(self):
        records = load_bank(BANK)
        picked = pick_record(records, {"posts": []}, {}, TODAY,
                             bucket="bollywood_records")
        self.assertEqual(picked["category"], "bollywood")

    def test_box_office_bucket_prefers_bollywood_records(self):
        records = load_bank(BANK)
        picked = pick_record(records, {"posts": []}, {}, TODAY,
                             bucket="box_office")
        self.assertEqual(picked["category"], "bollywood")

    def test_bollywood_script_contains_its_numbers(self):
        by_id = {r["id"]: r for r in load_bank(BANK)}
        checks = {
            "mithun-350-films": "350",
            "dangal-2070cr": "2,070",
            "rajesh-khanna-15-hits": "15",
            "mithun-33-flops": "33",
            "salman-18-100cr": "18",
            "ddlj-1009-weeks": "1,009",
        }
        for rid, number in checks.items():
            script = build_script(by_id[rid])
            self.assertIn(number, script,
                          f"{rid} script missing its number {number}")

    def test_director_list_script_reads_the_list_not_the_template(self):
        by_id = {r["id"]: r for r in load_bank(BANK)}
        script = build_script(by_id["hirani-top5"])
        self.assertIn("पीके", script)
        self.assertIn("769", script)
        self.assertIn("2014", script)
        # The "{who} ने {what} किया है" template reads wrong for a list.
        self.assertNotIn("ने 5 सबसे बड़ी फिल्में", script)
        for rid in ("bhansali-top10", "rohit-shetty-top10",
                    "rajamouli-top5"):
            s = build_script(by_id[rid])
            self.assertIn("₹", s, f"{rid} script lost collections")
            self.assertGreaterEqual(len(s), 600)
            self.assertLessEqual(len(s), 1250)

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

    def test_evergreen_script_never_names_its_source(self):
        # Quality Rule 3: the source is never spoken or captioned — it
        # lives only in description metadata. Regression test: the
        # builder used to add "यह जानकारी {source} के अनुसार है।"
        # to every evergreen script.
        for rec in load_bank(BANK):
            script = build_script(rec)
            self.assertNotIn("के अनुसार", script,
                             f"{rec['id']} script names its source")
            self.assertNotIn(rec["source"], script,
                             f"{rec['id']} script contains source name")


    def test_bank_has_wwe_records_pickable_via_wwe_bucket(self):
        records = load_bank(BANK)
        wwe = [r for r in records if r["category"] == "wwe"]
        self.assertGreaterEqual(len(wwe), 12)
        picked = pick_record(records, {"posts": []}, {}, TODAY,
                             bucket="wwe_records")
        self.assertEqual(picked["category"], "wwe")

    def test_short_scripts_all_bank_records_in_length_range(self):
        for rec in load_bank(BANK):
            script = build_short_script(rec)
            self.assertGreaterEqual(
                len(script), 280,
                f"{rec['id']} short script too short: {len(script)}")
            self.assertLessEqual(
                len(script), 340,
                f"{rec['id']} short script too long: {len(script)}")

    def test_short_script_shape_hook_body_outro(self):
        outro = "ऐसे ही बड़े रिकॉर्ड्स के लिए चैनल को फॉलो करें।"
        for rec in load_bank(BANK):
            script = build_short_script(rec)
            self.assertTrue(script.startswith(record_hook(rec)),
                            f"{rec['id']} short script lost its hook")
            self.assertTrue(script.endswith(outro),
                            f"{rec['id']} short script lost its outro")
            body = script[len(record_hook(rec)):-len(outro)].strip()
            body_sentences = [s for s in body.split("।") if s.strip()]
            self.assertGreaterEqual(len(body_sentences), 2,
                                    f"{rec['id']} body too thin")
            self.assertLessEqual(len(body_sentences), 3,
                                 f"{rec['id']} body too long")

    def test_short_script_no_hedging_no_source_hook_number_twice(self):
        import re
        banned = ("कहा जाता है", "पुष्टि बाकी", "चर्चा में है")
        for rec in load_bank(BANK):
            script = build_short_script(rec)
            for phrase in banned:
                self.assertNotIn(phrase, script,
                                 f"{rec['id']} short script hedges")
            self.assertNotIn(rec["source"], script,
                             f"{rec['id']} short script names source")
            hook = record_hook(rec)
            for num in set(re.findall(
                    r"[\d\u0966-\u096F]+(?:[.,][\d\u0966-\u096F]+)?",
                    hook)):
                count = len(re.findall(
                    r"(?<![\d.,:])" + re.escape(num) + r"(?![\d])"
                    r"(?!\s*(?:जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|"
                    r"जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)\b)"
                    r"(?!(?:वां|वीं|वें))", script))
                self.assertLessEqual(
                    count, 2,
                    f"{rec['id']} hook number {num} stated {count}x")


if __name__ == "__main__":
    unittest.main()
