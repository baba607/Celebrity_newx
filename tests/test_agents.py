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
from article_body import (  # noqa: E402
    bing_search_urls, extract_body_text, fetch_first, has_body_facts,
    split_sentences, _is_junk_sentence,
)
from gen_scripts import deterministic_script, hindi_date  # noqa: E402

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
        # Dec 11: a story is VERIFIED only with corroboration — a
        # single-source story is REJECTED, never hedged. Each story
        # below carries the same headline from two outlets.
        a = _item("शाहरुख खान की फिल्म 500 करोड़ कलेक्शन",
                  source="NDTV", topic="bollywood",
                  description="फिल्म ने 500 करोड़ कमाए")
        a2 = _item("शाहरुख खान की फिल्म 500 करोड़ कलेक्शन",
                   source="Times of India", topic="bollywood",
                   description="फिल्म ने 500 करोड़ कमाए")
        b = _item("भारत ने मैच जीता, रोहित ने 120 रन बनाए",
                  source="NDTV", topic="cricket",
                  description="रोहित ने 120 रन बनाए")
        b2 = _item("भारत ने मैच जीता, रोहित ने 120 रन बनाए",
                   source="Times of India", topic="cricket",
                   description="रोहित ने 120 रन बनाए")
        _, sel_a, _ = verify_and_seo([a, a2], limit=1)
        _, sel_b, _ = verify_and_seo([b, b2], limit=1)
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


class TestArticleBody(unittest.TestCase):
    """Full-story fetch: paragraph extraction, multi-source fallback,
    Bing direct-URL extraction. No real network — fetchers are mocked
    except the invalid-URL case (which must fail safe)."""

    def test_paragraph_extraction_beats_nav_junk(self):
        html_doc = ("<html><head><title>x</title></head><body>"
                    "<nav>होम ई-पेपर Get App Sign in</nav>"
                    "<script>var x = 1;</script>"
                    "<p>श्रद्धा कपूर मुंबई के एक थिएटर में अचानक पहुंच गईं। "
                    "दर्शकों ने उनके अभिनय की जमकर तारीफ की।</p>"
                    "<p>फैंस से इतना प्यार देखकर वह रो पड़ीं, क्योंकि एक "
                    "दर्शक ने कहा कि फिल्म देखकर उनकी मां बहुत रोई थीं।</p>"
                    "</body></html>")
        text = extract_body_text(html_doc)
        self.assertIn("मुंबई के एक थिएटर", text)
        self.assertIn("मां बहुत रोई", text)
        self.assertNotIn("ई-पेपर", text)
        self.assertNotIn("var x", text)

    def test_google_news_url_is_never_fetched(self):
        # CBMi links cannot resolve server-side; fetch returns "" fast.
        self.assertEqual(
            fetch_article("https://news.google.com/rss/articles/CBMi123"),
            "")

    def test_fetch_first_tries_second_source(self):
        import unittest.mock as mock
        import article_body
        calls = []

        def fake_fetch(url, timeout=15, max_chars=3000):
            calls.append(url)
            return "दूसरे सोर्स की पूरी खबर। " * 10 if "second" in url else ""

        with mock.patch.object(article_body, "fetch_article",
                               side_effect=fake_fetch):
            text, used = article_body.fetch_first(
                ["https://first.example/x", "https://second.example/y"])
        self.assertIn("दूसरे सोर्स", text)
        self.assertIn("second", used)
        self.assertEqual(calls, ["https://first.example/x",
                                 "https://second.example/y"])

    def test_bing_rss_url_param_extraction(self):
        import unittest.mock as mock
        import article_body
        rss = ('<rss><channel><item><title>खबर</title><link>'
               'http://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;'
               'url=https%3A%2F%2Fwww.patrika.com%2Fnews%2Fx'
               '</link></item></channel></rss>')
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = rss.encode()
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            urls = bing_search_urls("श्रद्धा कपूर ईठा", limit=3)
        self.assertEqual(urls, ["https://www.patrika.com/news/x"])

    def test_truncated_title_resolves_via_first_clause_query(self):
        # Regression: the real Shraddha RSS title is truncated mid-word
        # ("...पर भ...") and Bing returns ZERO URLs for it. resolve_body
        # must fall back to the first-clause query and find the article.
        import unittest.mock as mock
        import article_body
        truncated = ("थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर: "
                     "दर्शकों की तारीफ सुन छलके आंसू; कंगना संग पुरानी "
                     "तस्वीर पर भ... - Dainik Bhaskar")
        patrika = "https://www.patrika.com/entertainment-news/eetha"
        queries = []

        def fake_bing(query, limit=3, timeout=15):
            queries.append(query)
            # Real Bing behaviour (verified live): the poisoned full
            # truncated title returns ZERO URLs; only the clean first
            # clause finds the Patrika article.
            if query == "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर":
                return [patrika]
            return []

        body = ("श्रद्धा कपूर मुंबई के एक थिएटर में अचानक पहुंच गईं। "
                "फैंस से इतना प्यार देखकर वह रो पड़ीं, क्योंकि एक दर्शक "
                "ने बताया कि फिल्म देखकर उनकी मां भी काफी रोई थीं। "
                "फिल्म 'ईठा' 4 दिसंबर 2026 को रिलीज हुई है।")
        def fake_fetch(url, timeout=15, max_chars=3000):
            # Google News CBMi links never resolve (real behaviour) —
            # only the Patrika URL yields a body.
            if "news.google.com" in url:
                return ""
            return body

        item = {"title": truncated,
                "url": "https://news.google.com/rss/articles/CBMiX",
                "evidence_urls": []}
        with mock.patch.object(article_body, "bing_search_urls",
                               side_effect=fake_bing), \
             mock.patch.object(article_body, "fetch_article",
                               side_effect=fake_fetch):
            out = article_body.resolve_body(item)
        self.assertTrue(out["article_fetched"])
        self.assertEqual(out["article_url"], patrika)
        self.assertIn("मां भी काफी रोई", out["article_text"])
        # The poisoned full title was tried first, the clean first
        # clause is what actually found the article.
        self.assertIn("थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर",
                      queries)

    def test_ellipsis_discourse_marker_splits_and_keeps_reason(self):
        # "... तभी ..." is a truncated quote glued to the next
        # sentence: split there, drop the dangling quote fragment,
        # keep the real (reason) sentence on its own.
        text = ("एक्ट्रेस ने कहा, 'मैं बहुत ज्यादा...' तभी एक दर्शक ने "
                "बताया कि फिल्म देखकर उनकी मां भी काफी रोई थीं।")
        sents = split_sentences(text)
        self.assertEqual(len(sents), 1)
        self.assertIn("मां भी काफी रोई", sents[0])
        self.assertNotIn("मैं बहुत ज्यादा", sents[0])

    def test_dec11_engagement_boilerplate_is_junk(self):
        # The EXACT sentences from the Dec 11 celebrity-0600-01 video
        # that were read aloud as news — site navigation / engagement
        # prompts and sidebar leads, never body text.
        junk = [
            "Add Cricket News as a Preferred Source by clicking here.",
            "Head to the comments section to give us your views on "
            "this story and share your opinion with our Cricket News "
            "Community, or you can visit Facebook, Instagram, and X "
            "(Twitter) to share your views on our socials.",
            "MORE: Are Smriti Mandhana and Harmanpreet Kaur at odds.",
            "IND Women vs SA Women One-off Test: Start time, date, "
            "venue and how to watch India-South Africa clash globally "
            "originally appeared on Cricket News.",
            "Live coverage will be available across multiple regions, "
            "with TV and streaming options varying by country.",
            "GMT on all four days.",
        ]
        for sent in junk:
            self.assertTrue(_is_junk_sentence(sent), sent)

    def test_dec11_junk_never_reaches_script_sentences(self):
        # The junk is dropped when the body is split into sentences
        # (script building), so it can never be narrated as news.
        text = ("IND Women vs SA Women One-off Test: Start time, date, "
                "venue and how to watch India-South Africa clash "
                "globally originally appeared on Cricket News. Add "
                "Cricket News as a Preferred Source by clicking here. "
                "भारत ने दक्षिण अफ्रीका को 6 विकेट से हराया। "
                "रोहित शर्मा ने 121 रन बनाए।")
        sents = split_sentences(text)
        joined = " ".join(sents)
        self.assertIn("6 विकेट से हराया", joined)
        self.assertNotIn("Preferred Source", joined)
        self.assertNotIn("originally appeared on", joined)


class TestFullStoryScript(unittest.TestCase):
    """The script must tell the WHOLE story — KYA/KYU/KAB/KISNE —
    from the article body, or the story is skipped."""

    SHRADDHA_BODY = (
        "श्रद्धा कपूर मुंबई के एक थिएटर में अचानक पहुंच गईं। "
        "दर्शकों ने उनके अभिनय की जमकर तारीफ की। "
        "फैंस से इतना प्यार और सम्मान देखकर श्रद्धा अपने आंसू नहीं रोक "
        "पाईं और सबके सामने रोने लगीं, क्योंकि एक दर्शक ने बताया कि "
        "फिल्म देखकर उनकी मां भी काफी रोई थीं। "
        "इस पर श्रद्धा ने दर्शकों का शुक्रिया अदा करते हुए कहा कि यह "
        "सम्मान और प्यार मेरे लिए बहुत मायने रखता है। "
        "श्रद्धा कपूर की फिल्म 'ईठा' 4 दिसंबर 2026 को सिनेमाघरों में "
        "रिलीज हुई है।")

    def _shraddha_item(self):
        return _item(
            "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर: दर्शकों की "
            "तारीफ सुन छलके आंसू",
            source="Dainik Bhaskar", topic="bollywood",
            description="थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर")

    def test_reason_from_body_is_in_script(self):
        # (a) The WHY must survive into the script.
        item = self._shraddha_item()
        item["article_text"] = self.SHRADDHA_BODY
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("मां भी काफी रोई", out["script"])
        self.assertIn("ईठा", out["script"])
        self.assertIn("4 दिसंबर 2026", out["script"])
        self.assertGreaterEqual(len(out["script"]), 600)

    def test_headline_only_story_is_skipped(self):
        # (b) No body, no facts -> no script, never a padded video.
        item = _item("IPL में बड़ा उलटफेर", source="News18 Hindi",
                     topic="cricket")
        self.assertIsNone(deterministic_script(item, "cricket"))
        # Even with a one-line description and no body: still skipped.
        item["description"] = "IPL में बड़ा उलटफेर हुआ।"
        self.assertIsNone(deterministic_script(item, "cricket"))

    def test_script_has_who_what_when_from_body(self):
        # (c) Who/what/when come from the body, not the headline alone.
        item = self._shraddha_item()
        item["article_text"] = self.SHRADDHA_BODY
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("श्रद्धा कपूर", out["script"])   # who
        self.assertIn("मुंबई", out["script"])          # where
        self.assertIn(hindi_date(item["published_at"]), out["script"])  # when (published)
        self.assertIn("थिएटर", out["script"])          # what
        for phrase in ("सोशल मीडिया पर भी लोगों की अलग-अलग राय",
                       "पूरी सच्चाई अभी सामने आनी बाकी है"):
            self.assertNotIn(phrase, out["script"])


class TestPipeline(unittest.TestCase):
    def test_pipeline_json_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            news = os.path.join(d, "news.json")
            items = [
                # Dec 11: each story needs corroboration (same headline
                # from two outlets) to be VERIFIED — a single-source
                # story is REJECTED, never hedged.
                _item("भारत ने मैच जीता, 250 रन बनाए", hours_ago=1,
                      description="रोहित ने 120 रन बनाए"),
                _item("भारत ने मैच जीता, 250 रन बनाए", hours_ago=1,
                      source="Times of India",
                      description="रोहित ने 120 रन बनाए"),
                _item("फिल्म का कलेक्शन 500 करोड़", hours_ago=2,
                      source="Times of India", topic="bollywood",
                      description="फिल्म ने 500 करोड़ कमाए"),
                _item("फिल्म का कलेक्शन 500 करोड़", hours_ago=2,
                      source="NDTV", topic="bollywood",
                      description="फिल्म ने 500 करोड़ कमाए"),
            ]
            with open(news, "w", encoding="utf-8") as f:
                json.dump({"items": items}, f, ensure_ascii=False)
            result = run_pipeline(news, config_path=os.path.join(d, "nope.yaml"),
                                  limit=4, fetch_articles=False)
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
