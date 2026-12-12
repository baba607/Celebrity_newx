#!/usr/bin/env python3
"""Content-sourcing quality tests — Problems 4 (photos) and 5 (substance).

Problem 4: the Commons fetcher must return ONLY freely-licensed real
photos (CC-BY / CC-BY-SA / public domain). The Commons API is fully
mocked — no network. Problem 5: the substance scorer must REJECT
emotional/viral gossip with no news behind it and ACCEPT stories with
numbers, a concrete event or a verifiable achievement.

Run: python3 -m unittest discover -s tests -v
"""
import io
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from fetch_photos import (  # noqa: E402
    get_photos, is_free_license, photo_credit_line, ai_scene_prompt,
)
from verify_news import (  # noqa: E402
    substance_score, verify_items, load_verification_config,
    has_concrete_fact, is_preview_no_result,
)
from agents.trend_agent import rank_items  # noqa: E402

NOW = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)


def _commons_page(pageid, title, license_name, artist, width=2000,
                  height=1500, timestamp="2024-09-20T17:06:36Z", ext="jpg"):
    url = f"https://upload.wikimedia.org/wikipedia/commons/x/{title}.{ext}"
    return {
        "pageid": pageid, "title": f"File:{title}.{ext}",
        "imageinfo": [{
            "url": url,
            "thumburl": url.replace("/commons/x/", "/commons/thumb/x/"),
            "width": width, "height": height, "timestamp": timestamp,
            "extmetadata": {
                "LicenseShortName": {"value": license_name},
                "Artist": {"value": artist},
            },
        }],
    }


class _FakeResp:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestCommonsFetcher(unittest.TestCase):
    """(a) Only free-licence photos come back; everything else is out."""

    def _api_payload(self):
        return {"query": {"pages": {
            "1": _commons_page(1, "Shraddha Kapoor event", "CC BY-SA 3.0",
                               "<b>PR WIRE</b>",
                               timestamp="2024-09-20T17:06:36Z"),
            "2": _commons_page(2, "Shraddha Kapoor premiere", "CC BY 3.0",
                               "Bollywood Hungama",
                               timestamp="2020-01-24T07:27:12Z"),
            "3": _commons_page(3, "Shraddha Kapoor old", "Public domain",
                               "Unknown author",
                               timestamp="2019-02-06T05:35:19Z"),
            # Non-free: must be rejected even though it is a real photo.
            "4": _commons_page(4, "Shraddha Kapoor nc", "CC BY-NC 4.0",
                               "Some Photographer",
                               timestamp="2025-01-01T00:00:00Z"),
            "5": _commons_page(5, "Shraddha Kapoor rights",
                               "Copyrighted", "Agency",
                               timestamp="2025-06-01T00:00:00Z"),
            "6": _commons_page(6, "Shraddha Kapoor gfdl", "GFDL",
                               "Someone", timestamp="2025-06-01T00:00:00Z"),
            # Free licence but NOT a photo (autograph scan).
            "7": _commons_page(7, "Shraddha Kapoor signature",
                               "Public domain", "Vectorization: Mrmw",
                               timestamp="2025-02-05T13:26:36Z", ext="svg"),
            # No licence at all: never trusted.
            "8": _commons_page(8, "Shraddha Kapoor nolicense", "",
                               "Unknown", timestamp="2025-06-01T00:00:00Z"),
        }}}

    def test_returns_only_free_licence_photos_newest_first(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResp(self._api_payload())):
            photos = get_photos("Shraddha Kapoor", n=4)
        self.assertEqual(len(photos), 3)
        # Newest first: 2024 event photo before the 2020/2019 ones.
        self.assertEqual(photos[0]["license"], "CC BY-SA 3.0")
        self.assertEqual(photos[0]["author"], "PR WIRE")  # HTML stripped
        self.assertEqual(photos[1]["license"], "CC BY 3.0")
        self.assertEqual(photos[2]["license"], "Public domain")
        for p in photos:
            self.assertTrue(p["url"].endswith(".jpg"))
            self.assertIn("license", p)
            self.assertIn("author", p)
        # Nothing non-free, no signature, no licence-less file.
        titles = " ".join(p["title"] for p in photos)
        self.assertNotIn("signature", titles.lower())
        self.assertNotIn("nc", titles.lower())
        self.assertNotIn("nolicense", titles.lower())

    def test_license_gate(self):
        self.assertTrue(is_free_license("CC BY 3.0"))
        self.assertTrue(is_free_license("CC BY-SA 4.0"))
        self.assertTrue(is_free_license("CC0"))
        self.assertTrue(is_free_license("Public domain"))
        self.assertFalse(is_free_license("CC BY-NC 4.0"))
        self.assertFalse(is_free_license("CC BY-ND 4.0"))
        self.assertFalse(is_free_license("GFDL"))
        self.assertFalse(is_free_license("Copyrighted"))
        self.assertFalse(is_free_license("Fair use"))
        self.assertFalse(is_free_license(""))
        self.assertFalse(is_free_license(None))

    def test_api_failure_returns_empty_never_raises(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=Exception("no network")):
            self.assertEqual(get_photos("Shraddha Kapoor"), [])

    def test_credit_line_is_description_only_text(self):
        photos = [{"author": "PR WIRE", "license": "CC BY-SA 3.0"},
                  {"author": "Bollywood Hungama", "license": "CC BY 3.0"}]
        line = photo_credit_line(photos)
        self.assertIn("PR WIRE", line)
        self.assertIn("CC BY-SA 3.0", line)
        self.assertIn("Wikimedia Commons", line)
        self.assertEqual(photo_credit_line([]), "")

    def test_ai_fallback_prompt_has_no_person_no_likeness(self):
        prompt = ai_scene_prompt("Shraddha Kapoor")
        self.assertNotIn("shraddha", prompt.lower())
        self.assertNotIn("kapoor", prompt.lower())
        self.assertIn("no people", prompt)
        self.assertIn("no faces", prompt)


class TestSubstanceScorer(unittest.TestCase):
    """(b) gossip scores 0; (c) numbers/records pass; (d) event alone passes."""

    def _item(self, title, description=""):
        return {"title": title, "description": description,
                "source": "NDTV", "url": "https://example.com/x",
                "published_at": NOW.isoformat(), "topic": "bollywood"}

    def test_crying_only_story_scores_zero(self):
        score, reasons = substance_score(self._item(
            "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर: दर्शकों की "
            "तारीफ सुन छलके आंसू"))
        self.assertEqual(score, 0)
        self.assertIn("emotional/viral only", "; ".join(reasons))

    def test_viral_photo_story_scores_zero(self):
        score, _ = substance_score(self._item(
            "श्रद्धा कपूर की तस्वीर वायरल, फैंस हुए दीवाने"))
        self.assertEqual(score, 0)

    def test_box_office_story_with_numbers_passes(self):
        score, reasons = substance_score(self._item(
            "जवान ने पहले हफ्ते में 500 करोड़ कमाए",
            "शाहरुख खान की फिल्म जवान ने पहले हफ्ते में 500 करोड़ "
            "रुपये की कमाई की है।"))
        self.assertGreaterEqual(score, 2)
        self.assertTrue(any("numbers" in r for r in reasons))

    def test_cricket_record_story_passes(self):
        score, reasons = substance_score(self._item(
            "विराट कोहली ने 50वां शतक लगाकर रिकॉर्ड तोड़ा, 120 रन बनाए",
            "विराट कोहली ने 120 रन बनाए और सबसे तेज 50 शतक का रिकॉर्ड "
            "अपने नाम किया।"))
        self.assertGreaterEqual(score, 2)
        self.assertTrue(any("achievement" in r for r in reasons))

    def test_concrete_event_without_numbers_passes(self):
        score, reasons = substance_score(self._item(
            "फिल्म 'ईठा' का ट्रेलर रिलीज़ हुआ",
            "श्रद्धा कपूर की फिल्म ईठा का ट्रेलर रिलीज़ हुआ।"))
        self.assertGreaterEqual(score, 2)
        self.assertTrue(any("event" in r for r in reasons))

    def test_bare_year_is_not_a_quantity(self):
        # A year alone ("2026") is not substance; the event saves it.
        score, _ = substance_score(self._item(
            "फिल्म 2026 में रिलीज़ होगी", ""))
        self.assertGreaterEqual(score, 2)  # event: रिलीज़
        score, _ = substance_score(self._item(
            "श्रद्धा कपूर 2026 में वायरल हुईं", ""))
        self.assertEqual(score, 0)


class TestSubstanceIntegration(unittest.TestCase):
    """The scorer actually filters, in both verify and trend ranking."""

    def setUp(self):
        self.cfg = load_verification_config(
            os.path.join(ROOT, "config", "topics.yaml"))

    def _item(self, title, source, hours_ago=1, topic="bollywood",
              evidence=False, url="https://example.com/a"):
        pub = (NOW - timedelta(hours=hours_ago)).isoformat()
        d = {"title": title, "source": source, "url": url,
             "published_at": pub, "topic": topic, "origin": "indian"}
        if evidence:
            d["has_original_statement"] = True
        return d

    def test_verify_rejects_zero_substance_story(self):
        items = [self._item(
            "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर: दर्शकों की "
            "तारीफ सुन छलके आंसू", "Dainik Bhaskar")]
        verified, _ = verify_items(items, self.cfg, NOW)
        self.assertEqual(verified[0]["status"], "REJECTED")
        self.assertEqual(verified[0]["substance_score"], 0)
        self.assertIn("no substance", verified[0]["status_reason"])
        self.assertFalse(verified[0]["usable"])

    def test_verify_keeps_substantive_story_usable(self):
        items = [
            self._item("जवान ने पहले हफ्ते में 500 करोड़ कमाए",
                       "Times of India", evidence=True,
                       url="https://example.com/e1"),
            self._item("जवान ने पहले हफ्ते में 500 करोड़ कमाए",
                       "NDTV", url="https://example.com/e2"),
        ]
        verified, _ = verify_items(items, self.cfg, NOW)
        self.assertEqual(verified[0]["status"], "VERIFIED")
        self.assertGreaterEqual(verified[0]["substance_score"], 2)
        self.assertTrue(verified[0]["usable"])

    def test_trend_ranking_drops_zero_substance_before_ranking(self):
        crying = self._item(
            "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर",
            "Dainik Bhaskar")
        box_office = self._item(
            "जवान ने पहले हफ्ते में 500 करोड़ कमाए", "Times of India")
        ranked = rank_items([crying, box_office], limit=6, now=NOW)
        self.assertEqual(len(ranked), 1)
        self.assertIn("500 करोड़", ranked[0]["title"])
        self.assertGreaterEqual(ranked[0]["substance_score"], 2)


class TestConcreteFactGate(unittest.TestCase):
    """Dec 11: a story is usable ONLY with a concrete fact — a
    scoreline/result, a record, a dated event or an announcement.
    A bare time-gap number ("7 साल बाद") or "चर्चा में है /
    अलग-अलग राय" filler does NOT count, and a how-to-watch preview
    with no result yet is not a video."""

    def test_zero_fact_script_has_no_concrete_fact(self):
        # The EXACT cricket-1100-02 script: no score, match, names,
        # result or event — only "7 साल बाद" and filler.
        text = ("साउथ अफ्रीका ने किया सूपड़ा साफ, 7 साल बाद दिखा ऐसा "
                "नजारा। यह खबर अभी सबसे ज़्यादा चर्चा में है। कहा जाता "
                "है कि इस खबर की पूरी पुष्टि अभी बाकी है। लोगों की "
                "अलग-अलग राय है।")
        self.assertFalse(has_concrete_fact(text))

    def test_real_result_story_has_concrete_fact(self):
        self.assertTrue(has_concrete_fact(
            "भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया, रोहित शर्मा ने "
            "121 रन बनाए।"))
        self.assertTrue(has_concrete_fact(
            "विराट कोहली ने 50वां शतक लगाकर रिकॉर्ड तोड़ा।"))
        self.assertTrue(has_concrete_fact(
            "फिल्म 'ईठा' का ट्रेलर 4 दिसंबर 2026 को रिलीज़ हुआ।"))

    def test_bare_time_gap_alone_is_not_a_fact(self):
        self.assertFalse(has_concrete_fact("7 साल बाद दिखा ऐसा नजारा।"))
        self.assertFalse(has_concrete_fact(
            "यह खबर अभी सबसे ज़्यादा चर्चा में है।"))

    def test_preview_without_result_is_detected(self):
        item = {"title": ("IND Women vs SA Women One-off Test: Start "
                          "time, date, venue and how to watch "
                          "India-South Africa clash globally"),
                "description": "Live coverage will be available across "
                               "multiple regions.",
                "article_text": "GMT on all four days."}
        self.assertTrue(is_preview_no_result(item))

    def test_preview_with_result_is_not_a_preview(self):
        item = {"title": ("IND Women vs SA Women One-off Test: how to "
                          "watch"),
                "description": "",
                "article_text": "भारत ने दक्षिण अफ्रीका को 2-1 से हराया।"}
        self.assertFalse(is_preview_no_result(item))

    def test_verify_rejects_preview_and_zero_fact_stories(self):
        cfg = load_verification_config(
            os.path.join(ROOT, "config", "topics.yaml"))

        def _item(title, source, description="", article_text=""):
            return {"title": title, "source": source,
                    "url": "https://example.com/a",
                    "published_at": NOW.isoformat(), "topic": "cricket",
                    "origin": "indian", "description": description,
                    "article_text": article_text}

        preview = _item(
            "IND Women vs SA Women One-off Test: Start time, date, "
            "venue and how to watch India-South Africa clash globally",
            "Times of India",
            description="Live coverage will be available across "
                        "multiple regions.",
            article_text="GMT on all four days.")
        zero_fact = _item(
            "साउथ अफ्रीका ने किया सूपड़ा साफ, 7 साल बाद दिखा ऐसा नजारा",
            "India TV Hindi",
            description="यह खबर अभी सबसे ज़्यादा चर्चा में है। लोगों "
                        "की अलग-अलग राय है।")
        result = _item(
            "भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया, रोहित शर्मा ने "
            "121 रन बनाए",
            "Times of India",
            article_text="रोहित शर्मा ने 121 रन बनाए।")
        # Dec 11: the real story needs corroboration (same headline
        # from a second outlet) to be VERIFIED — a single-source story
        # is REJECTED, never hedged.
        result2 = _item(
            "भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया, रोहित शर्मा ने "
            "121 रन बनाए",
            "NDTV",
            article_text="रोहित शर्मा ने 121 रन बनाए।")
        verified, _ = verify_items(
            [preview, zero_fact, result, result2], cfg, NOW)
        by_title = {v["title"]: v for v in verified}
        self.assertEqual(by_title[preview["title"]]["status"], "REJECTED")
        self.assertIn("preview",
                      by_title[preview["title"]]["status_reason"])
        self.assertEqual(by_title[zero_fact["title"]]["status"], "REJECTED")
        self.assertFalse(by_title[zero_fact["title"]]["usable"])
        # The real result story stays usable.
        self.assertTrue(by_title[result["title"]]["usable"])


if __name__ == "__main__":
    unittest.main()
