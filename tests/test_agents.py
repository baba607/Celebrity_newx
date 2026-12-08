#!/usr/bin/env python3
"""Tests for the 5-agent content pipeline (scripts/agents/).

Offline only: synthetic items, no network (article fetch is mocked
by using fetch=False or a bad URL). Run:
  python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.trend_agent import rank_items, detect_bucket  # noqa: E402
from agents.research_agent import extract_facts, enrich, fetch_article  # noqa: E402
from agents.verify_agent import build_seo, verify_and_seo  # noqa: E402
from agents.insights_agent import learn  # noqa: E402
from agents.pipeline import run_pipeline  # noqa: E402

NOW = datetime.now(timezone.utc)


def _item(title, hours_ago=1, source="NDTV", topic="cricket",
          description=""):
    return {"title": title, "description": description, "source": source,
            "url": "https://example.com/x", "topic": topic, "origin": "indian",
            "published_at": (NOW - timedelta(hours=hours_ago)).isoformat()}


class TestTrendAgent(unittest.TestCase):
    def test_fresher_item_ranks_first(self):
        old = _item("भारत ने मैच जीता, 250 रन बनाए", hours_ago=20)
        fresh = _item("भारत ने मैच जीता, 250 रन बनाए", hours_ago=1)
        ranked = rank_items([old, fresh], limit=2)
        self.assertEqual(ranked[0]["published_at"], fresh["published_at"])
        self.assertGreater(ranked[0]["trend_score"], ranked[1]["trend_score"])

    def test_bucket_detection(self):
        bucket, _ = detect_bucket(_item("फिल्म का बॉक्स ऑफिस कलेक्शन 500 करोड़"))
        self.assertEqual(bucket, "box_office")
        bucket, _ = detect_bucket(_item("WWE में जॉन सीना की वापसी"))
        self.assertIn(bucket, ("wwe_return", "wwe_records"))
        bucket, _ = detect_bucket(_item("विराट कोहली ने रिकॉर्ड तोड़ा, सबसे तेज शतक"))
        self.assertEqual(bucket, "cricket_records")


class TestResearchAgent(unittest.TestCase):
    def test_keeps_real_facts_and_never_invents(self):
        item = _item("भारत ने 350 रन बनाए, बुमराह ने 5 विकेट लिए",
                     description="फिल्म ने 500 करोड़ कमाए")
        enriched = enrich(item, fetch=False)
        self.assertIn(350, enriched["facts"]["runs"])
        self.assertIn(5, enriched["facts"]["wickets"])
        self.assertIn(500, enriched["facts"]["collections_crore"])
        self.assertFalse(enriched["article_fetched"])
        # No invented championship count.
        self.assertEqual(enriched["facts"]["championships"], [])

    def test_article_fetch_failure_is_safe(self):
        self.assertEqual(fetch_article("https://invalid.example.invalid/x"), "")
        self.assertEqual(fetch_article(""), "")


class TestVerifyAgent(unittest.TestCase):
    def test_rejects_sensitive_unverified(self):
        item = _item("बॉलीवुड एक्टर की मौत की खबर, सोशल मीडिया पर अफवाह",
                     source="Social Media", hours_ago=1)
        verified, selected, _ = verify_and_seo([item], limit=3)
        self.assertEqual(verified[0]["status"], "REJECTED")
        self.assertEqual(selected, [])

    def test_seo_differs_between_two_stories(self):
        a = _item("शाहरुख खान की फिल्म 500 करोड़ कलेक्शन",
                  source="NDTV", topic="bollywood",
                  description="फिल्म ने 500 करोड़ कमाए")
        b = _item("भारत ने मैच जीता, रोहित ने 120 रन बनाए",
                  source="NDTV", topic="cricket",
                  description="रोहित ने 120 रन बनाए")
        _, sel_a, _ = verify_and_seo([a], limit=1)
        _, sel_b, _ = verify_and_seo([b], limit=1)
        self.assertTrue(sel_a and sel_b)
        self.assertNotEqual(sel_a[0]["seo"]["tags"], sel_b[0]["seo"]["tags"])
        self.assertNotEqual(sel_a[0]["seo"]["description"],
                            sel_b[0]["seo"]["description"])
        self.assertIn("500", sel_a[0]["seo"]["description"])
        self.assertIn("120", sel_b[0]["seo"]["description"])


class TestInsightsAgent(unittest.TestCase):
    def test_no_data_writes_no_engagement_yet(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "state.json")
            ins = os.path.join(d, "insights.json")
            cfg = os.path.join(d, "topics.yaml")
            with open(state, "w", encoding="utf-8") as f:
                json.dump({"posts": []}, f)
            out = learn(state, ins, cfg)
            self.assertIn("no engagement data yet",
                          out["report"]["recommendation"])
            self.assertFalse(out["report"]["weights_changed"])
            self.assertTrue(os.path.exists(ins))

    def test_engagement_adjusts_weights_within_bounds(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "state.json")
            ins = os.path.join(d, "insights.json")
            cfg = os.path.join(d, "topics.yaml")
            posts = [
                {"topic_id": "a", "bucket": "box_office", "slot": "11:00",
                 "title": "t", "status": {"youtube": "ok"},
                 "fingerprint": "f1",
                 "engagement": {"views": 10000, "likes": 500}},
                {"topic_id": "b", "bucket": "wwe_return", "slot": "06:00",
                 "title": "t", "status": {"youtube": "ok"},
                 "fingerprint": "f2",
                 "engagement": {"views": 100, "likes": 2}},
            ]
            with open(state, "w", encoding="utf-8") as f:
                json.dump({"posts": posts}, f)
            with open(cfg, "w", encoding="utf-8") as f:
                f.write("bucket_weights:\n  box_office: 15\n  wwe_return: 10\n")
            out = learn(state, ins, cfg)
            self.assertEqual(out["report"]["best_bucket"], "box_office")
            self.assertTrue(out["report"]["weights_changed"])
            self.assertEqual(out["report"]["new_bucket_weights"]["box_office"], 17)
            self.assertEqual(out["report"]["new_bucket_weights"]["wwe_return"], 8)


class TestPipeline(unittest.TestCase):
    def test_pipeline_json_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            news = os.path.join(d, "news.json")
            items = [
                _item("भारत ने मैच जीता, 250 रन बनाए", hours_ago=1,
                      description="रोहित ने 120 रन बनाए"),
                _item("फिल्म का कलेक्शन 500 करोड़", hours_ago=2,
                      source="Times of India", topic="bollywood",
                      description="फिल्म ने 500 करोड़ कमाए"),
            ]
            with open(news, "w", encoding="utf-8") as f:
                json.dump({"items": items}, f, ensure_ascii=False)
            result = run_pipeline(news, config_path=os.path.join(d, "nope.yaml"),
                                  limit=2, fetch_articles=False)
            self.assertIn("trends", result)
            self.assertIn("stories", result)
            self.assertIn("selected", result)
            self.assertTrue(result["selected"])
            for s in result["selected"]:
                self.assertIn("seo", s)
                self.assertTrue(s["seo"]["tags"])
            # Round-trip through JSON.
            blob = json.dumps(result, ensure_ascii=False)
            back = json.loads(blob)
            self.assertEqual(back["summary"], result["summary"])


if __name__ == "__main__":
    unittest.main()
