#!/usr/bin/env python3
"""Dec 11 fixes: no hedging anywhere, titles never truncate mid-word,
no scraped website code in article bodies or descriptions. Uses the
exact Dec 11 leak phrases. No network, no keys.
"""
import os
import sys
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from article_body import (  # noqa: E402
    contains_hedging, is_code_fragment, split_sentences,
    strip_hedging_sentences,
)
from gen_meta import (  # noqa: E402
    deterministic_meta, fit_title, validate_meta,
)
from gen_scripts import deterministic_script, qc_script  # noqa: E402
from script_agent import validate_script  # noqa: E402
from verify_news import (  # noqa: E402
    load_verification_config, select_top, verify_items,
)

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)


def _item(title, source="NDTV", topic="cricket"):
    return {"title": title, "source": source,
            "url": "https://example.com/x", "topic": topic,
            "published_at": NOW.isoformat(),
            "description": "", "article_text": ""}


class TestNoHedging(unittest.TestCase):
    def test_exact_dec11_hedge_phrase_detected(self):
        self.assertTrue(contains_hedging(
            "कहा जाता है कि इस खबर की पूरी पुष्टि अभी बाकी है।"))
        self.assertTrue(contains_hedging("यह खबर अभी चर्चा में है।"))
        self.assertTrue(contains_hedging("अटकलें लगाई जा रही हैं।"))

    def test_plain_fact_has_no_hedging(self):
        self.assertFalse(contains_hedging("रोहित शर्मा ने 121 रन बनाए।"))
        self.assertFalse(contains_hedging(
            "भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया।"))

    def test_strip_hedging_removes_only_hedged_lines(self):
        script = ("रोहित शर्मा ने 121 रन बनाए।\n"
                  "कहा जाता है कि इस खबर की पूरी पुष्टि अभी बाकी है।\n"
                  "भारत ने मैच जीता।")
        out = strip_hedging_sentences(script)
        self.assertNotIn("कहा जाता है", out)
        self.assertIn("रोहित शर्मा ने 121 रन बनाए", out)
        self.assertIn("भारत ने मैच जीता", out)

    def test_validate_script_flags_hedging(self):
        script = ("रोहित शर्मा ने 121 रन बनाए। भारत ने मैच जीता। "
                  "कहा जाता है कि इस खबर की पूरी पुष्टि अभी बाकी है। "
                  "कमेंट में बताइए, Celebrity_newx को फॉलो करें। " * 3)
        item = _item("भारत ने मैच जीता, रोहित ने 121 रन बनाए")
        issues = validate_script(script, item)
        self.assertTrue(any("hedging" in i for i in issues), issues)

    def test_qc_script_rejects_hedging(self):
        # qc checks length first, so the script must clear 600 chars
        # before the hedging check is reached.
        block = ("121 रन — रोहित शर्मा ने ये कैसे कर दिखाया?\n"
                 "रोहित शर्मा ने 121 रन बनाए। भारत ने मैच जीता। "
                 "कहा जाता है कि इस खबर की पूरी पुष्टि अभी बाकी है। "
                 "कमेंट में बताइए, Celebrity_newx को फॉलो करें।\n")
        script = block * 4
        self.assertGreaterEqual(len(script), 600)
        ok, why = qc_script(script)
        self.assertFalse(ok)
        self.assertIn("hedging", why)

    def test_deterministic_script_drops_hedged_body_lines(self):
        item = _item("फिल्म जवान का ट्रेलर 8 दिसंबर को रिलीज़ होगा",
                     source="ABP News", topic="bollywood")
        item["description"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                               "8 दिसंबर को रिलीज़ होगा।")
        item["article_text"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                                "8 दिसंबर को रिलीज़ होगा। ट्रेलर में "
                                "शाहरुख खान का एक्शन अवतार देखने को "
                                "मिलेगा, क्योंकि फिल्म में उनका डबल रोल "
                                "है। कहा जाता है कि इस खबर की पूरी "
                                "पुष्टि अभी बाकी है। ट्रेड एनालिस्ट ने "
                                "कहा कि ट्रेलर से फिल्म की कमाई का "
                                "अंदाज़ा लगाया जा सकेगा। ट्रेलर यूट्यूब "
                                "पर 8 दिसंबर की सुबह 11 बजे रिलीज़ होगा। "
                                "फिल्म के निर्देशक एटली हैं और फिल्म में "
                                "नयनतारा भी अहम भूमिका में हैं। ट्रेलर "
                                "रिलीज़ के साथ ही फिल्म की अग्रिम बुकिंग "
                                "भी शुरू हो जाएगी।")
        item["verification_status"] = "DEVELOPING"
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertNotIn("कहा जाता है", out["script"])
        self.assertNotIn("पुष्टि", out["script"])

    def test_gen_meta_strips_hedging(self):
        script = ("रोहित शर्मा ने 121 रन बनाए। " * 20)
        meta = deterministic_meta(
            script, hook="कहा जाता है कि रोहित ने रिकॉर्ड तोड़ा",
            topic="cricket")
        self.assertNotIn("कहा जाता है", meta["title"])
        self.assertNotIn("कहा जाता है", meta["description"])


class TestVerifyRejectsUnconfirmed(unittest.TestCase):
    def test_single_source_credible_story_is_rejected(self):
        # Dec 11: a credible-but-not-fully-confirmed story (the old
        # DEVELOPING band, score 50-69) is REJECTED — never hedged.
        cfg = load_verification_config(
            os.path.join(ROOT, "config", "topics.yaml"))
        item = _item("फिल्म जवान का ट्रेलर 8 दिसंबर को रिलीज़ होगा")
        item["description"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                               "8 दिसंबर को रिलीज़ होगा।")
        verified, _ = verify_items([item], cfg, NOW)
        self.assertEqual(verified[0]["status"], "REJECTED")
        self.assertFalse(verified[0]["usable"])
        self.assertEqual(select_top(verified), [])

    def test_corroborated_story_is_verified_and_usable(self):
        cfg = load_verification_config(
            os.path.join(ROOT, "config", "topics.yaml"))
        a = _item("भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया",
                  source="Times of India")
        a["description"] = "रोहित शर्मा ने 121 रन बनाए।"
        b = _item("भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया",
                  source="NDTV")
        b["description"] = "रोहित शर्मा ने 121 रन बनाए।"
        verified, _ = verify_items([a, b], cfg, NOW)
        self.assertEqual(verified[0]["status"], "VERIFIED")
        self.assertTrue(verified[0]["usable"])
        self.assertEqual(len(select_top(verified)), 1)


class TestFitTitle(unittest.TestCase):
    def test_rohit_title_never_cuts_the_name(self):
        # Dec 11: the state title ended "रोहित शर्म" — Sharma cut
        # mid-word. A name is kept whole or dropped whole.
        title = ("bollywood | सब कुछ है'- वनडे के फ्यूचर पर रोहित शर्मा "
                 "| Celebrity_newx")
        fitted = fit_title(title)
        self.assertLessEqual(len(fitted), 90)
        self.assertTrue(fitted.endswith("Celebrity_newx"))
        self.assertNotIn("शर्म ", fitted)
        self.assertFalse(fitted.rstrip().endswith("शर्म"))
        # Either the full name survives or it is dropped whole.
        self.assertTrue("रोहित शर्मा" in fitted or "रोहित" not in fitted)

    def test_short_title_unchanged(self):
        self.assertEqual(fit_title("213 रन का रिकॉर्ड टूटा"),
                         "213 रन का रिकॉर्ड टूटा")

    def test_long_title_cuts_at_word_boundary(self):
        title = ("cricket | " + "बहुत लंबी खबर " * 12 + "| Celebrity_newx")
        fitted = fit_title(title)
        self.assertLessEqual(len(fitted), 90)
        # The cut lands on a space: the title never ends mid-word.
        self.assertFalse(fitted.endswith("बहुत"))
        self.assertTrue(fitted.endswith("Celebrity_newx"))


class TestCodeFragments(unittest.TestCase):
    def test_dec11_js_leak_sentence_dropped(self):
        text = ("रोहित ने दिया करारा जवाब, बताई तीनों फॉर्मेट की असली "
                "अहमियत window। page_counter = 1; // infinte scroll "
                "arti… भारत ने मैच जीता। रोहित शर्मा ने 121 रन बनाए।")
        sents = split_sentences(text)
        joined = " ".join(sents)
        self.assertNotIn("page_counter", joined)
        self.assertNotIn("//", joined)
        self.assertNotIn("window", joined)
        self.assertIn("भारत ने मैच जीता", joined)

    def test_dec11_css_leak_dropped(self):
        text = ("213,0,7,.1 — लिए ऑस्ट्रेलिया ने ये कैसे कर दिखाया? "
                "ArticleDetail_btn__kyzpi{padding:5px 25px "
                "0;display:inline-flex;align-items:center;"
                "text-transform:uppercase;min-height:30px;color:#fff;"
                "border-radius:4px} भारत ने मैच जीता।")
        sents = split_sentences(text)
        joined = " ".join(sents)
        self.assertNotIn("ArticleDetail", joined)
        self.assertNotIn("{", joined)
        self.assertNotIn("padding", joined)

    def test_browser_prompt_sentence_dropped(self):
        text = ("भारत ने मैच जीता। Turn on notifications for this "
                "browser to stay up to date। रोहित शर्मा ने 121 रन "
                "बनाए।")
        sents = split_sentences(text)
        joined = " ".join(sents)
        self.assertNotIn("notifications", joined)
        self.assertIn("भारत ने मैच जीता", joined)

    def test_is_code_fragment(self):
        self.assertTrue(is_code_fragment(
            "window। page_counter = 1; // infinte scroll arti…"))
        self.assertTrue(is_code_fragment(
            "ArticleDetail_btn__kyzpi{padding:5px 25px 0}"))
        self.assertFalse(is_code_fragment(
            "रोहित शर्मा ने 121 रन बनाए।"))

    def test_gen_meta_strips_code_from_description(self):
        script = ("रोहित ने दिया करारा जवाब। window। page_counter = 1; "
                  "// infinte scroll arti… भारत ने मैच जीता। "
                  "रोहित शर्मा ने 121 रन बनाए। " * 6)
        meta = deterministic_meta(script, hook="रोहित शर्मा का जवाब",
                                  topic="cricket")
        self.assertNotIn("page_counter", meta["description"])
        self.assertNotIn("//", meta["description"])
        self.assertIn("भारत ने मैच जीता", meta["description"])


if __name__ == "__main__":
    unittest.main()
