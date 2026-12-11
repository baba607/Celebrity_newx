#!/usr/bin/env python3
"""Tests for Agent 7 — the script writer.

Regression fixture: the REAL Patrika body behind the Shraddha story
that produced the repetitive old script — "फैंस से इतना प्यार देखकर
रोने लगीं" followed by "दर्शकों का प्यार देखकर भावुक हो गईं और आंसू
पोंछने लगीं" (same crying, twice) and an outro restating the headline
as a question. The new script must tell the same story once, logically.
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts", "agents"))

from script_agent import (  # noqa: E402
    NEAR_DUP_THRESHOLD, content_words, dedupe_sentences,
    generate_ai_script, make_hook, pick_outro, sentence_overlap,
    strip_source_mentions, validate_script,
    write_script, write_script_deterministic,
)
from gen_scripts import FILLER_PHRASES, deterministic_script  # noqa: E402

# The exact article body that produced the repetitive old script.
SHRADDHA_BODY = (
    "फिल्म में उनके अभिनय को दर्शकों की अच्छी प्रतिक्रिया मिल रही है। "
    "इस बीच मुंबई के एक सिनेमाघर से श्रद्धा का भावुक कर देने वाला "
    "वीडियो सामने आया है। दरअसल, अभिनेत्री अचानक अपनी फिल्म की "
    "स्क्रीनिंग के दौरान थिएटर पहुंच गईं। फैंस से इतना प्यार और सम्मान "
    "देखकर श्रद्धा अपने आंसू नहीं रोक पाईं और सबके सामने रोने लगीं। "
    "दर्शकों का प्यार देखकर श्रद्धा काफी भावुक हो गईं और अपनी आंखों "
    "से आंसू पोंछने लगीं। तभी एक दर्शक ने बताया कि फिल्म देखकर उनकी "
    "मां भी काफी रोई थीं। इससे पहले 3 दिसंबर को उन्होंने मुंबई में "
    "फिल्म की स्पेशल स्क्रीनिंग में हिस्सा लिया था। श्रद्धा कपूर की "
    "फिल्म 'ईठा' 4 दिसंबर 2026 को सिनेमाघरों में रिलीज हुई है। इसी "
    "दौरान एक अन्य फैन ने श्रद्धा से कहा कि वह लंबे समय से उन्हें "
    "कहीं देखने की इच्छा रखता था। इस पर श्रद्धा हंसते हुए बोलीं, "
    "''आपको इस अवतार में मिल गई हूं मैं।''"
)

SHRADDHA_TITLE = (
    "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर: दर्शकों की तारीफ "
    "सुन छलके आंसू; कंगना संग पुरानी तस्वीर पर भ... - Dainik Bhaskar")


def _shraddha_item():
    return {
        "title": SHRADDHA_TITLE,
        "source": "Dainik Bhaskar",
        "published_at": "2026-12-08T04:00:00Z",
        "description": "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर",
        "article_text": SHRADDHA_BODY,
        "verification_status": "DEVELOPING",
        "topic": "bollywood",
    }


def _sentences(script):
    return [s.strip() for s in re.split(r"[।.!?]+\s*", script)
            if len(s.strip()) >= 10]


class TestScriptAgent(unittest.TestCase):

    def test_no_sentence_repeats_an_earlier_sentence(self):
        # (a) No two sentences in the output share >=60% of the
        # shorter one's facts — the exact failure of the old script.
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        sents = _sentences(out["script"])
        self.assertGreaterEqual(len(sents), 5)
        for i in range(len(sents)):
            for j in range(i + 1, len(sents)):
                ov = sentence_overlap(sents[i], sents[j])
                self.assertLess(
                    ov, NEAR_DUP_THRESHOLD,
                    f"sentences {i + 1} and {j + 1} repeat the same "
                    f"facts (overlap {ov:.2f}): {sents[i][:40]!r} vs "
                    f"{sents[j][:40]!r}")

    def test_reason_appears_exactly_once(self):
        # (b) The WHY — "मां भी काफी रोई" — is in the script once,
        # not zero times and not twice.
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        self.assertEqual(out["script"].count("मां भी काफी रोई"), 1)

    def test_hook_why_quote_all_present(self):
        # (c) Hook is a CURIOSITY GAP (2026-12-08 feedback: the old
        # hook restated the headline and the video's start was boring)
        # — it names the entity, asks the question the video answers,
        # and is NOT the headline; the reason is there, and a quote
        # or new detail adds information.
        from script_agent import hook_is_interesting
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        script = out["script"]
        hook = script.splitlines()[0]
        ok, why = hook_is_interesting(hook, _shraddha_item()["title"])
        self.assertTrue(ok, f"hook not interesting: {why} (hook={hook!r})")
        self.assertIn("श्रद्धा कपूर", hook)
        self.assertNotIn("रो पड़ीं श्रद्धा कपूर", hook,
                         "hook must not restate the headline")
        self.assertIn("मां भी काफी रोई", script)
        self.assertTrue("बोलीं" in script or "कहा" in script,
                        "no quote/detail sentence in script")
        self.assertIn("4 दिसंबर 2026", script)
        self.assertIn("ईठा", script)

    def test_no_filler_phrases(self):
        # (d) No generic filler in the new script.
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        low = out["script"].lower()
        for phrase in FILLER_PHRASES:
            self.assertNotIn(phrase.lower(), low)

    def test_outro_never_restates_headline_as_question(self):
        # The old outro asked "आपको क्या लगता है, [headline] को लेकर
        # आगे क्या होगा?" — the new outro must not restate the hook.
        from script_agent import OUTRO_VARIANTS  # noqa: E402
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        script = out["script"]
        self.assertNotIn("को लेकर आगे क्या होगा", script)
        hook = script.splitlines()[0].rstrip(".…।")
        self.assertNotIn(hook, script.splitlines()[-1])
        # Every rotating outro variant is headline-free by construction.
        for variant in OUTRO_VARIANTS:
            self.assertNotIn("को लेकर आगे क्या होगा", variant)
            self.assertNotIn("आपको क्या लगता है", variant)

    def test_headline_only_story_is_skipped(self):
        # (e) A fact-less item returns None — never padded into a video.
        item = {"title": "बड़ी खबर: कुछ हुआ",
                "source": "X", "published_at": "2026-12-08T00:00:00Z",
                "description": "बड़ी खबर: कुछ हुआ", "article_text": ""}
        self.assertIsNone(write_script_deterministic(item, "celebrity"))
        self.assertIsNone(deterministic_script(item, "celebrity"))

    def test_validator_rejects_invented_number(self):
        # (f) A script claiming a number nowhere in the facts fails
        # validation — the AI path must fall back to deterministic.
        item = _shraddha_item()
        good = write_script_deterministic(item, "bollywood")
        self.assertIsNotNone(good)
        self.assertEqual(validate_script(good["script"], item), [])
        bad = good["script"].replace("4 दिसंबर 2026", "500 करोड़")
        issues = validate_script(bad, item)
        self.assertTrue(any("500" in i for i in issues),
                        f"invented number not flagged: {issues}")

    def test_validator_rejects_repeated_sentences(self):
        # An AI draft that says the same thing twice fails validation.
        item = _shraddha_item()
        good = write_script_deterministic(item, "bollywood")
        self.assertIsNotNone(good)
        first_body = _sentences(good["script"])[1]
        doubled = good["script"] + " " + first_body + "।"
        issues = validate_script(doubled, item)
        self.assertTrue(any("repeat" in i for i in issues),
                        f"repeated sentence not flagged: {issues}")

    def test_no_key_means_deterministic_only(self):
        # (g) With no AI keys set, the AI path returns None and
        # write_script falls back to the deterministic writer.
        for key in ("OPENROUTER_API_KEY", "GROQ_API_KEY",
                    "NVIDIA_API_KEY"):
            os.environ.pop(key, None)
        item = _shraddha_item()
        self.assertIsNone(generate_ai_script(item, "bollywood"))
        out = write_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertEqual(out["source"], "deterministic")

    def test_dedupe_catches_reworded_repeat(self):
        # The synonym normalisation must catch "दर्शकों का प्यार
        # देखकर भावुक हो गईं" as a repeat of "फैंस का प्यार देखकर
        # रोने लगीं" even though the words differ.
        a = ("फैंस से इतना प्यार और सम्मान देखकर श्रद्धा अपने आंसू "
             "नहीं रोक पाईं और सबके सामने रोने लगीं")
        b = ("दर्शकों का प्यार देखकर श्रद्धा काफी भावुक हो गईं और "
             "अपनी आंखों से आंसू पोंछने लगीं")
        self.assertGreaterEqual(sentence_overlap(a, b),
                                NEAR_DUP_THRESHOLD)
        self.assertEqual(dedupe_sentences([a, b]), [a])

    def test_deterministic_script_delegates_to_agent7(self):
        # gen_scripts.deterministic_script keeps its signature and
        # returns the same non-repetitive script.
        out = deterministic_script(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        self.assertEqual(validate_script(out["script"],
                                         _shraddha_item()), [])
        self.assertEqual(out["script"].count("मां भी काफी रोई"), 1)

    def test_sidebar_sentence_never_enters_script(self):
        # Article pages carry related-news sidebars ("अमिताभ बच्चन को
        # मिली धमकी...") and footers that paragraph extraction cannot
        # tell apart from the article. They must never reach the video.
        body = (SHRADDHA_BODY + " अमिताभ बच्चन को मिली धमकी के बाद "
                "डर के साए में हैं अभिषेक बच्चन। All Rights Reserved")
        item = _shraddha_item()
        item["article_text"] = body
        out = write_script_deterministic(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertNotIn("अमिताभ", out["script"])
        self.assertNotIn("अभिषेक बच्चन", out["script"])
        self.assertNotIn("All Rights Reserved", out["script"])
        self.assertEqual(validate_script(out["script"], item), [])

    def test_reason_prefers_explicit_cause_over_vague_line(self):
        # The KYU slot must pick the sentence that STATES the cause
        # ("बताया कि..."), not the vaguest emotional line ("यह सुनकर
        # भावुक नजर आईं") — novelty alone picks the vague one.
        body = (SHRADDHA_BODY + " यह सुनकर अभिनेत्री काफी भावुक नजर "
                "आई थीं। इसके बाद 5 दिसंबर की शाम वह ठाणे के एक "
                "थिएटर में अचानक पहुंच गई थीं।")
        item = _shraddha_item()
        item["article_text"] = body
        out = write_script_deterministic(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("मां भी काफी रोई", out["script"])
        self.assertEqual(out["script"].count("मां भी काफी रोई"), 1)

    def test_length_bounds(self):
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        self.assertTrue(600 <= len(out["script"]) <= 1250,
                        f"script length {len(out['script'])}")


class TestDec11ScriptCleanup(unittest.TestCase):
    """Dec 11: source-attribution sentences and filler must never
    become the video, and a zero-fact story must return None (the
    slot falls through to the evergreen fallback)."""

    def test_strip_source_mentions_drops_attribution(self):
        # Attribution sentences on middle lines are dropped whole;
        # real fact sentences survive.
        text = ("भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया।\n"
                "यह खबर originally appeared on Cricket News।\n"
                "साउथ अफ्रीका की खबर के मुताबिक, यह खबर चर्चा में है।\n"
                "रोहित शर्मा ने 121 रन बनाए।")
        out = strip_source_mentions(text)
        self.assertNotIn("originally appeared on", out)
        self.assertNotIn("की खबर के मुताबिक", out)
        self.assertIn("6 विकेट से हराया", out)
        self.assertIn("121 रन बनाए", out)

    def test_zero_fact_story_returns_none(self):
        # The EXACT cricket-1100-02 shape: no score, match, names,
        # result or event — only "7 साल बाद" and filler.
        item = {"title": ("साउथ अफ्रीका ने किया सूपड़ा साफ, 7 साल बाद "
                          "दिखा ऐसा नजारा - India TV Hindi"),
                "source": "India TV Hindi",
                "published_at": "2026-12-11T04:00:00Z",
                "description": ("साउथ अफ्रीका ने किया सूपड़ा साफ, 7 "
                                "साल बाद दिखा ऐसा नजारा।"),
                "article_text": ("साउथ अफ्रीका ने किया सूपड़ा साफ, 7 "
                                 "साल बाद दिखा ऐसा नजारा। यह खबर अभी "
                                 "सबसे ज़्यादा चर्चा में है। कहा जाता "
                                 "है कि इस खबर की पूरी पुष्टि अभी बाकी "
                                 "है। लोगों की अलग-अलग राय है।"),
                "verification_status": "DEVELOPING",
                "topic": "cricket"}
        self.assertIsNone(write_script_deterministic(item, "cricket"))
        self.assertIsNone(deterministic_script(item, "cricket"))

    def test_real_result_story_still_builds(self):
        item = {"title": ("भारत ने ऑस्ट्रेलिया को 6 विकेट से हराया, "
                          "रोहित शर्मा ने 121 रन बनाए"),
                "source": "Times of India",
                "published_at": "2026-12-11T04:00:00Z",
                "description": ("भारत ने ऑस्ट्रेलिया को 6 विकेट से "
                                "हराया।"),
                "article_text": ("भारत ने ऑस्ट्रेलिया को 6 विकेट से "
                                 "हराया। रोहित शर्मा के 121 रनों की "
                                 "बदौलत भारत ने लक्ष्य हासिल किया। "
                                 "रोहित शर्मा ने कहा कि टीम ने मिलकर "
                                 "अच्छा प्रदर्शन किया और सभी खिलाड़ियों "
                                 "ने अपना सर्वश्रेष्ठ दिया। यह जीत "
                                 "सीरीज में भारत की दूसरी जीत है। मैच "
                                 "मुंबई के वानखेड़े स्टेडियम में खेला "
                                 "गया। "
                                 "ऑस्ट्रेलिया ने पहले बल्लेबाजी करते हुए "
                                 "245 रन बनाए थे। भारत ने 46वें ओवर में "
                                 "लक्ष्य हासिल कर लिया। सीरीज अब 2-1 से "
                                 "भारत के पक्ष में है। रोहित शर्मा ने "
                                 "अपनी पारी में 14 चौके और 2 छक्के "
                                 "लगाए। मैन ऑफ द मैच का अवॉर्ड भी रोहित "
                                 "शर्मा को मिला।"),
                "verification_status": "VERIFIED",
                "topic": "cricket"}
        out = write_script_deterministic(item, "cricket")
        self.assertIsNotNone(out)
        self.assertIn("121 रन", out["script"])
        self.assertEqual(validate_script(out["script"], item), [])

    def test_validator_rejects_fact_free_script(self):
        item = _shraddha_item()
        script = ("साउथ अफ्रीका ने किया सूपड़ा साफ, 7 साल बाद दिखा ऐसा "
                  "नजारा। यह खबर अभी सबसे ज़्यादा चर्चा में है। लोगों "
                  "की अलग-अलग राय है। जैसे ही कोई नया अपडेट आता है, हम "
                  "आपको बताएंगे। ऐसी ही खबरों के लिए फॉलो करें।")
        issues = validate_script(script, item)
        self.assertTrue(any("concrete fact" in i for i in issues),
                        f"fact-free script not flagged: {issues}")

    def test_hook_prefers_number_with_unit_over_bare_number(self):
        # Dec 11: the hook led with a bare "300" — a number with a
        # unit ("350 फिल्में") must always lead the hook, never a
        # bare number.
        hook = make_hook(
            "मिथुन चक्रवर्ती",
            "मिथुन ने 350 फिल्में कीं, 300 का आंकड़ा भी पार",
            "मिथुन चक्रवर्ती ने 350 फिल्मों में काम किया है। 300 का "
            "आंकड़ा भी उनके नाम है।")
        self.assertTrue(hook.startswith("350"),
                        f"hook must lead with the unit'd number: {hook!r}")


if __name__ == "__main__":
    unittest.main()
