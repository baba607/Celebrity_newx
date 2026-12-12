#!/usr/bin/env python3
"""Offline unit-test gate — runs in daily-video.yml before any build/post.
No network, no keys, no heavy models required.
Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from hindi_numbers import number_to_hindi_words, convert_for_tts  # noqa: E402
from gen_scripts import (score_hook, qc_script, deterministic_script,  # noqa: E402
                         qc_draft, FILLER_PHRASES)
from make_video import _tts_normalize, _tts_kokoro, _tts_azure  # noqa: E402
import make_video  # noqa: E402
from verify_news import (normalize_title, source_tier, verify_items,  # noqa: E402
                         select_top, load_verification_config)
from gen_meta import deterministic_meta, validate_meta  # noqa: E402
from word_captions import word_timings, sentence_timings  # noqa: E402


class TestHindiNumbers(unittest.TestCase):
    def test_sau_style(self):
        self.assertEqual(number_to_hindi_words(1213), "बारह सौ तेरह")

    def test_hazaar_style(self):
        self.assertEqual(number_to_hindi_words(2012), "दो हज़ार बारह")

    def test_lakh(self):
        self.assertEqual(number_to_hindi_words(101213),
                         "एक लाख एक हज़ार दो सौ तेरह")

    def test_convert_for_tts(self):
        out = convert_for_tts("1213 रन, ₹500 करोड़, 25% बढ़त।")
        self.assertIn("बारह सौ तेरह", out)
        self.assertIn("रुपये", out)
        self.assertIn("प्रतिशत", out)
        self.assertNotIn("1213", out)  # spoken text only; captions keep digits


class TestHookScoring(unittest.TestCase):
    def test_verdict_formula(self):
        r = score_hook("एक गाँव... जहाँ रात को कोई नहीं जाता? भारत की सबसे बड़ी खबर!")
        expected = round((0.6 * (sum(r["scores"].values()) / 5)
                          + 0.4 * min(r["scores"].values())) / 20 * 100, 1)
        self.assertAlmostEqual(r["verdict"], expected)
        self.assertIn("pass", r)

    def test_short_hook_fails(self):
        r = score_hook("खबर")
        self.assertFalse(r["pass"])


class TestScriptQC(unittest.TestCase):
    def _script(self):
        hook = "एक स्टेडियम... जहाँ 1213 रन का रिकॉर्ड टूटा?"
        body = ("इस खबर ने सबको चौंका दिया। " * 30)
        return hook + "\n" + body + (" आपको क्या लगता है? कमेंट में बताइए, "
                                      "और फॉलो करें।")

    def test_qc_accepts_valid(self):
        s = self._script()
        self.assertTrue(600 <= len(s) <= 1250, len(s))
        ok, _ = qc_script(s)
        self.assertTrue(ok)

    def test_qc_rejects_too_short(self):
        ok, _ = qc_script("छोटी खबर।")
        self.assertFalse(ok)

    def test_qc_skipped_when_no_keys(self):
        # No second provider key -> qc_draft returns None (skip
        # gracefully); the draft is kept as-is, never blocked on QC.
        # Also covers the single-provider case: the generator itself is
        # never its own QC provider.
        script = self._script()
        item = {"title": "जवान ने बॉक्स ऑफिस पर रिकॉर्ड तोड़ा - ABP News",
                "source": "ABP News",
                "published_at": "2026-12-08T00:00:00Z"}
        keys = ("OPENROUTER_API_KEY", "NVIDIA_API_KEY",
                "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID",
                "GROQ_API_KEY")
        env = {k: v for k, v in os.environ.items() if k not in keys}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(
                qc_draft(script, "एक स्टेडियम... जहाँ रिकॉर्ड टूटा?",
                         item, "openrouter"))
            # Even a lone generator key is not enough for QC.
            os.environ["OPENROUTER_API_KEY"] = "test-only-one-key"
            self.assertIsNone(
                qc_draft(script, "एक स्टेडियम... जहाँ रिकॉर्ड टूटा?",
                         item, "openrouter"))

    def test_deterministic_from_news_only(self):
        # Real facts in -> real facts out: movie name + date must appear,
        # and no generic filler may be used to pad the script.
        item = {"title": "जवान ने बॉक्स ऑफिस पर रिकॉर्ड तोड़ा, पहले हफ्ते में "
                         "500 करोड़ की कमाई - ABP News",
                "description": "शाहरुख खान की फिल्म जवान ने पहले हफ्ते में "
                               "500 करोड़ रुपये की कमाई की है। फिल्म को "
                               "दर्शकों से जबरदस्त प्रतिक्रिया मिली है।",
                "article_text": "शाहरुख खान की फिल्म जवान ने पहले हफ्ते में "
                                "500 करोड़ रुपये की कमाई की है। फिल्म को "
                                "दर्शकों से जबरदस्त प्रतिक्रिया मिली है, "
                                "क्योंकि फिल्म की कहानी और एक्शन ने लोगों "
                                "को थिएटर तक खींच लिया। 8 दिसंबर को फिल्म "
                                "ने एक और रिकॉर्ड अपने नाम कर लिया। ट्रेड "
                                "एनालिस्ट ने कहा कि जवान साल की सबसे बड़ी "
                                "हिट फिल्मों में से एक बन गई है।",
                "source": "ABP News", "url": "https://example.com/x",
                "published_at": "2026-12-08T00:00:00Z"}
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("जवान", out["script"])
        self.assertIn("500 करोड़", out["script"])
        self.assertIn("8 दिसंबर 2026", out["script"])
        # Problem 2 (2026-12-08): the source is NEVER in the script —
        # no "यह खबर X पर छपी है" line, no outlet name spoken or
        # captioned. It stays only in the description metadata.
        self.assertNotIn("ABP News", out["script"])
        self.assertNotIn("छपी है", out["script"])
        self.assertIn("ABP News", out["desc_extra"])
        for phrase in FILLER_PHRASES:
            self.assertNotIn(phrase, out["script"])

    def test_deterministic_skips_factless_item(self):
        # Bare headline, no numbers, no description -> no script at all,
        # never a padded filler video.
        item = {"title": "IPL में बड़ा उलटफेर", "source": "News18 Hindi",
                "url": "https://example.com/x", "published_at": "2026-12-07T00:00:00Z"}
        self.assertIsNone(deterministic_script(item, "cricket"))

    def test_tts_normalize_latin_and_numbers(self):
        # Latin words -> Devanagari, digits -> Hindi words, for TTS only.
        out = _tts_normalize("Instagram पर subscribe करें, 1213 रन।")
        self.assertIn("इंस्टाग्राम", out)
        self.assertIn("सब्सक्राइब", out)
        self.assertIn("बारह सौ तेरह", out)
        self.assertNotIn("1213", out)
        self.assertNotIn("Instagram", out)

    def test_kokoro_lang_hi_devanagari_direct(self):
        # Kokoro must be called with lang="hi" and the Devanagari text
        # AS-IS (never romanized) — that is what kills the "anus"
        # artifact. Fake the kokoro_onnx + soundfile modules: no
        # network, no 350 MB model.
        calls = {}

        class FakeKokoro:
            def __init__(self, model, voices):
                calls["constructed"] = calls.get("constructed", 0) + 1

            def create(self, text, voice, speed, lang):
                calls.update(text=text, voice=voice, speed=speed,
                             lang=lang)
                return [0.1] * 100, 24000

        fake_kokoro_mod = mock.MagicMock()
        fake_kokoro_mod.Kokoro = FakeKokoro
        fake_sf = mock.MagicMock()
        fake_sf.write = lambda path, samples, sr: open(path, "wb").write(b"x")
        with mock.patch.dict(sys.modules,
                             {"kokoro_onnx": fake_kokoro_mod,
                              "soundfile": fake_sf}), \
                mock.patch.object(make_video, "_ensure_kokoro_files",
                                  return_value=("model.onnx", "voices.bin")), \
                mock.patch.dict(os.environ, {}, clear=False):
            make_video._KOKORO_MODEL = None
            out = os.path.join(ROOT, "output", "test_kokoro.mp3")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            self.assertTrue(_tts_kokoro(
                "बॉलीवुड से बड़ी खबर है।", out))
        self.assertEqual(calls["lang"], "hi")
        self.assertEqual(calls["text"], "बॉलीवुड से बड़ी खबर है।")
        self.assertRegex(calls["text"], r"[\u0900-\u097F]")  # Devanagari kept
        self.assertAlmostEqual(calls["speed"], 1.01)  # TTS_RATE +1%
        self.assertEqual(calls["voice"], "hm_omega")
        self.assertEqual(calls["constructed"], 1)  # lazy singleton
        if os.path.exists(out):
            os.remove(out)

    def test_kokoro_voice_survives_empty_env_var(self):
        # Regression (2026-12-08, run #5 failed the gate on this):
        # daily-video.yml sets KOKORO_TTS_VOICE from an unset repo
        # variable, so GitHub expands it to "" in the runner. The
        # old os.environ.get(X, default) returned "" (key present but
        # empty), so Kokoro was called with voice "" and the gate
        # failed '' != 'hm_omega' — while locally (var absent) it
        # passed. Re-run the kokoro test above in a subprocess with
        # the var explicitly empty, the exact CI condition.
        import subprocess
        env = dict(os.environ, KOKORO_TTS_VOICE="")
        r = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests",
             "-k", "test_kokoro_lang_hi_devanagari_direct"],
            cwd=ROOT, env=env, capture_output=True, text=True,
            timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stderr)


class TestAzureTTS(unittest.TestCase):
    def test_azure_skipped_when_no_key(self):
        # No AZURE_SPEECH_KEY -> _tts_azure returns False at once, no
        # network call, no file written; the chain falls through to
        # edge-tts. No key is available in CI either — code only.
        env = {k: v for k, v in os.environ.items()
               if k != "AZURE_SPEECH_KEY"}
        out = os.path.join(ROOT, "output", "test_azure.mp3")
        if os.path.exists(out):
            os.remove(out)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertFalse(
                _tts_azure("बॉलीवुड से बड़ी खबर है।", out))
        self.assertFalse(os.path.exists(out))

    def test_azure_sits_between_google_and_edge_in_chain(self):
        # Chain order (Rahasya): Kokoro -> Google -> Azure -> edge-tts.
        with open(os.path.join(ROOT, "scripts", "make_video.py"),
                  encoding="utf-8") as f:
            src = f.read()
        chain = src[src.index("def tts_sentence"):]
        self.assertLess(chain.index('("Google"'), chain.index('("Azure"'))
        self.assertLess(chain.index('("Azure"'), chain.index('("edge-tts"'))
        self.assertIn("hi-IN-SwaraNeural", src)
        self.assertIn("centralindia", src)


class TestMeta(unittest.TestCase):
    def test_deterministic_has_brand_hashtag(self):
        meta = deterministic_meta("क्रिकेट की बड़ी खबर। " * 20, topic="cricket")
        self.assertIn("#CelebrityNewx", meta["hashtags"])
        self.assertTrue(meta["title"].startswith("क्रिकेट") or len(meta["title"]) <= 100)

    def test_validate_adds_brand(self):
        meta = validate_meta({"title": "क्रिकेट खबर", "hashtags": []}, "क्रिकेट खबर")
        self.assertIn("#CelebrityNewx", meta["hashtags"])

    def test_validate_rejects_garbled_score_title(self):
        # Overnight cricket video shipped with a title like "213,0,7,.1"
        # (digits/punctuation, no real word). It must fall back to a
        # deterministic title built from the script instead.
        script = "क्रिकेट में बड़ा रिकॉर्ड टूटा। टीम ने 213 रन बनाए।"
        meta = validate_meta({"title": "213,0,7,.1", "hashtags": []},
                             script, topic="cricket")
        self.assertNotEqual(meta["title"], "213,0,7,.1")
        self.assertRegex(meta["title"], r"[\u0900-\u097Fa-zA-Z]{2,}")

    def test_validate_keeps_title_with_score_and_words(self):
        # A legit title that happens to carry a score must NOT be replaced.
        meta = validate_meta({"title": "213 रन का रिकॉर्ड टूटा", "hashtags": []},
                             "क्रिकेट में बड़ा रिकॉर्ड टूटा।")
        self.assertEqual(meta["title"], "213 रन का रिकॉर्ड टूटा")

    def test_validate_rejects_bare_number_lead_title(self):
        # Dec 11: a title led with a bare number — "300 — IND W vs ने
        # ये कैसे कर दिखाया?" — a bare number means nothing on its
        # own and must be rejected/regenerated.
        script = "क्रिकेट में बड़ा रिकॉर्ड टूटा। टीम ने 213 रन बनाए।"
        meta = validate_meta(
            {"title": "300 — IND W vs ने ये कैसे कर दिखाया?",
             "hashtags": []},
            script, topic="cricket",
            hook="300 — IND W vs ने ये कैसे कर दिखाया?")
        self.assertFalse(meta["title"].startswith("300"))
        self.assertRegex(meta["title"], r"[\u0900-\u097Fa-zA-Z]{2,}")

    def test_validate_keeps_number_with_unit_lead(self):
        # "213 रन" is a fact, not a bare number — it stays.
        meta = validate_meta({"title": "213 रन का रिकॉर्ड टूटा",
                              "hashtags": []},
                             "क्रिकेट में बड़ा रिकॉर्ड टूटा।")
        self.assertEqual(meta["title"], "213 रन का रिकॉर्ड टूटा")

    def test_deterministic_meta_strips_bare_number_hook(self):
        meta = deterministic_meta(
            "क्रिकेट में बड़ा रिकॉर्ड टूटा। टीम ने 213 रन बनाए। " * 5,
            hook="300 — IND W vs ने ये कैसे कर दिखाया?",
            topic="cricket")
        self.assertFalse(meta["title"].startswith("300"))


class TestCaptions(unittest.TestCase):
    def test_word_timings_use_script_words(self):
        script = "आज की बड़ी खबर। क्रिकेट में रिकॉर्ड टूटा।"
        timings = word_timings(script, audio_duration=10.0)
        words = [t["word"] for t in timings]
        self.assertEqual(" ".join(words), " ".join(script.split()))
        self.assertTrue(all(t["end"] > t["start"] for t in timings))

    def test_sentence_fallback(self):
        sents = sentence_timings("पहली खबर। दूसरी खबर।", audio_duration=10.0)
        self.assertEqual(len(sents), 2)


class TestDryRunBookkeeping(unittest.TestCase):
    """A dry-run must not consume a vault entry or record a post."""

    def setUp(self):
        import tempfile, shutil
        self.tmp = tempfile.mkdtemp()
        self.old = os.getcwd()
        os.chdir(self.tmp)
        # The CI gate runs with GITHUB_TOKEN set: force the local vault
        # so these offline tests never touch the release.
        self._env_patch = mock.patch.dict(
            os.environ, {"VAULT_REMOTE": "0"})
        self._env_patch.start()
        os.makedirs("output/vault", exist_ok=True)
        with open("output/vault/vault.json", "w", encoding="utf-8") as f:
            json.dump({"entries": [{"topic_id": "t1", "slot": "11:00",
                                    "video": "output/vault/t1.mp4",
                                    "meta": {"title": "x"},
                                    "status": {"youtube": False,
                                               "facebook": False,
                                               "instagram": False}}]}, f)
        open("output/vault/t1.mp4", "wb").write(b"fake")
        import run as run_mod
        self.run_mod = run_mod
        # Vault retry publishes only missing platforms via PUBLISHERS.
        self.orig_publishers = dict(run_mod.PUBLISHERS)
        run_mod.PUBLISHERS = {
            "youtube": lambda v, m, d: "dry-run" if d else "yt1",
            "facebook": lambda v, m, d: "dry-run" if d else "fb1",
            "instagram": lambda v, m, d: "dry-run" if d else "ig1",
            "threads": lambda v, m, d: "dry-run",
            "telegram": lambda v, m, d: "dry-run"}

    def tearDown(self):
        self.run_mod.PUBLISHERS = self.orig_publishers
        self._env_patch.stop()
        os.chdir(self.old)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dry_run_keeps_vault_and_records_nothing(self):
        from vault import pending_entries
        state = {"posts": []}
        self.assertFalse(self.run_mod.retry_vault(state, dry_run=True))
        self.assertEqual(len(pending_entries()), 1)
        self.assertEqual(state["posts"], [])

    def test_live_run_completes_and_removes_entry(self):
        from vault import pending_entries
        state = {"posts": []}
        self.assertTrue(self.run_mod.retry_vault(state, dry_run=False))
        self.assertEqual(pending_entries(), [])
        self.assertEqual(len(state["posts"]), 1)


class TestVerifyNews(unittest.TestCase):
    """Balanced verification: verify first, never block all videos alone."""

    def setUp(self):
        from datetime import datetime, timedelta, timezone
        self.now = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)
        self.cfg = load_verification_config(os.path.join(ROOT, "config", "topics.yaml"))

    def _item(self, title, source, hours_ago=1, topic="bollywood",
              evidence=False, url="https://example.com/a"):
        from datetime import timedelta
        pub = (self.now - timedelta(hours=hours_ago)).isoformat()
        d = {"title": title, "source": source, "url": url,
             "published_at": pub, "topic": topic, "origin": "indian"}
        if evidence:
            d["has_original_statement"] = True
        return d

    def test_dedup_merges_same_story(self):
        items = [
            self._item("IPL में बड़ा उलटफेर - Amar Ujala", "Amar Ujala",
                       url="https://example.com/a1"),
            self._item("IPL में बड़ा उलटफेर | ABP News", "ABP News",
                       url="https://example.com/a2"),
        ]
        self.assertEqual(normalize_title(items[0]["title"]),
                         normalize_title(items[1]["title"]))
        verified, summary = verify_items(items, self.cfg, self.now)
        self.assertEqual(len(verified), 1)
        self.assertEqual(summary["duplicates_removed"], 1)
        self.assertEqual(verified[0]["confirmation_count"], 2)
        self.assertEqual(len(verified[0]["evidence_urls"]), 2)

    def test_sensitive_unverified_is_rejected_and_not_selected(self):
        items = [self._item("बॉलीवुड स्टार की मौत, फैंस शॉक में",
                            "Instagram viral post", topic="celebrity")]
        verified, _ = verify_items(items, self.cfg, self.now)
        self.assertEqual(verified[0]["status"], "REJECTED")
        self.assertTrue(verified[0]["sensitive"])
        self.assertFalse(verified[0]["usable"])
        self.assertEqual(select_top(verified), [])

    def test_sensitive_developing_is_rejected_not_held(self):
        # Dec 11: an unconfirmed story is REJECTED — never hedged
        # into a video, never "held" as DEVELOPING.
        items = [self._item("बॉलीवुड स्टार की मौत से फैंस शॉक में",
                            "ABP News", topic="celebrity")]
        verified, _ = verify_items(items, self.cfg, self.now)
        self.assertEqual(verified[0]["status"], "REJECTED")
        self.assertTrue(verified[0]["sensitive"])
        self.assertFalse(verified[0]["held_for_review"])
        self.assertFalse(verified[0]["usable"])
        self.assertEqual(select_top(verified), [])

    def test_verified_multi_source_scores_higher_than_social_only(self):
        good = [
            self._item("शाहरुख की नई फिल्म का टीज़र रिलीज़",
                       "Times of India", evidence=True,
                       url="https://example.com/b1"),
            self._item("शाहरुख की नई फिल्म का टीज़र रिलीज़",
                       "NDTV", url="https://example.com/b2"),
        ]
        weak = [self._item("शाहरुख की नई फिल्म का टीज़र रिलीज़",
                           "Instagram viral post",
                           url="https://example.com/b3")]
        g, _ = verify_items(good, self.cfg, self.now)
        w, _ = verify_items(weak, self.cfg, self.now)
        self.assertEqual(g[0]["status"], "VERIFIED")
        self.assertEqual(w[0]["status"], "UNVERIFIED")
        self.assertGreater(g[0]["score"], w[0]["score"])

    def test_top3_never_includes_rejected(self):
        items = [
            self._item("फिल्म A का ट्रेलर रिलीज़", "Times of India",
                       evidence=True, url="https://example.com/c1"),
            self._item("फिल्म B का ट्रेलर रिलीज़", "NDTV",
                       evidence=True, url="https://example.com/c2"),
            self._item("फिल्म C का ट्रेलर रिलीज़", "News18",
                       evidence=True, url="https://example.com/c3"),
            self._item("बॉलीवुड स्टार की मौत, फैंस शॉक में",
                       "Instagram viral post", topic="celebrity",
                       url="https://example.com/c4"),
        ]
        verified, _ = verify_items(items, self.cfg, self.now)
        selected = select_top(verified, limit=3)
        self.assertEqual(len(selected), 3)
        self.assertTrue(all(s["status"] != "REJECTED" for s in selected))
        self.assertTrue(all(s["usable"] for s in selected))

    def test_selects_fewer_than_3_when_only_2_pass(self):
        items = [
            self._item("फिल्म A का ट्रेलर रिलीज़", "Times of India",
                       evidence=True, url="https://example.com/d1"),
            self._item("फिल्म B का ट्रेलर रिलीज़", "NDTV",
                       evidence=True, url="https://example.com/d2"),
            self._item("कुछ वायरल दावा", "Instagram viral post",
                       url="https://example.com/d3"),
            self._item("एक और वायरल दावा", "Telegram forward",
                       url="https://example.com/d4"),
        ]
        verified, _ = verify_items(items, self.cfg, self.now)
        selected = select_top(verified, limit=3)
        # 2 usable videos, never padded with UNVERIFIED stories.
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(s["status"] == "VERIFIED"
                            for s in selected))

    def test_developing_item_script_never_hedges(self):
        # Dec 11: NO hedging anywhere — not even for a DEVELOPING
        # item. The script states the verified facts directly; an
        # unconfirmed story is REJECTED upstream, never hedged.
        item = self._item("फिल्म जवान का ट्रेलर 8 दिसंबर को रिलीज़ होगा",
                          "ABP News")
        item["description"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                               "8 दिसंबर को रिलीज़ होगा।")
        item["article_text"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                                "8 दिसंबर को रिलीज़ होगा। ट्रेलर में "
                                "शाहरुख खान का एक्शन अवतार देखने को "
                                "मिलेगा, क्योंकि फिल्म में उनका डबल रोल "
                                "है। ट्रेड एनालिस्ट ने कहा कि ट्रेलर से "
                                "फिल्म की कमाई का अंदाज़ा लगाया जा सकेगा। "
                                "ट्रेलर लॉन्च इवेंट में फिल्म की पूरी "
                                "स्टारकास्ट मौजूद रहेगी।")
        item["verification_status"] = "DEVELOPING"
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertNotIn("कहा जाता है", out["script"])
        self.assertNotIn("पुष्टि", out["script"])
        self.assertNotIn("चर्चा में है", out["script"])

    def test_source_tiers(self):
        trusted = self.cfg["trusted_sources"]
        self.assertEqual(source_tier("Times of India", trusted), "trusted")
        self.assertEqual(source_tier("ABP News", trusted), "medium")
        self.assertEqual(source_tier("Instagram viral post", trusted), "low")
        self.assertEqual(source_tier("Google News", trusted), "low")


class TestInstagramPolling(unittest.TestCase):
    """publish_ig must wait for the container to finish (run #4 failed
    with 400 on media_publish because it published immediately). No real
    network calls — the Graph API is fully mocked."""

    def setUp(self):
        import publish_ig
        self.ig = publish_ig
        self.old_env = {k: os.environ.get(k) for k in
                        ("IG_USER_ID", "FB_PAGE_ACCESS_TOKEN", "GITHUB_TOKEN")}
        os.environ["IG_USER_ID"] = "17841459450392813"
        os.environ["FB_PAGE_ACCESS_TOKEN"] = "test-token"
        os.environ["GITHUB_TOKEN"] = "gh-test"
        self.patches = [
            mock.patch.object(publish_ig, "temporary_public_url",
                              return_value=("https://example.com/v.mp4", 999)),
            mock.patch.object(publish_ig, "delete_release",
                              return_value=None),
            mock.patch.object(publish_ig.time, "sleep", return_value=None),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status_code = status
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error", response=self)

    def _run(self, get_responses, post_responses):
        with mock.patch.object(self.ig.requests, "get",
                               side_effect=get_responses) as mock_get, \
             mock.patch.object(self.ig.requests, "post",
                               side_effect=post_responses) as mock_post:
            mid = self.ig.publish("output/video_1100.mp4",
                                  {"title": "x", "caption": "c"})
            return mid, mock_get, mock_post

    def test_in_progress_then_finished_publishes(self):
        mid, mock_get, mock_post = self._run(
            [self._FakeResp({"status_code": "IN_PROGRESS"}),
             self._FakeResp({"status_code": "FINISHED"}),
             self._FakeResp({"permalink":
                             "https://www.instagram.com/reel/ig123/"})],
            [self._FakeResp({"id": "creation123"}),
             self._FakeResp({"id": "ig123"})])
        self.assertEqual(mid, "ig123")
        self.assertEqual(mock_get.call_count, 3)  # 2 polls + permalink
        self.assertEqual(mock_post.call_count, 2)
        # Container created with share_to_feed=true (Graph API v25.0).
        create_data = mock_post.call_args_list[0][1]["data"]
        self.assertEqual(create_data.get("share_to_feed"), "true")
        # Permalink fetched after publish.
        permalink_calls = [c for c in mock_get.call_args_list
                           if c[1].get("params", {}).get("fields")
                           == "permalink"]
        self.assertEqual(len(permalink_calls), 1)

    def test_error_container_raises_without_publish(self):
        with mock.patch.object(self.ig.requests, "get",
                               return_value=self._FakeResp(
                                   {"status_code": "ERROR",
                                    "status": "Media processing failed"})), \
             mock.patch.object(self.ig.requests, "post",
                               return_value=self._FakeResp(
                                   {"id": "creation123"})) as mock_post:
            with self.assertRaises(RuntimeError):
                self.ig.publish("output/video_1100.mp4",
                                {"title": "x", "caption": "c"})
            # Only the container-creation POST ran; media_publish never did.
            self.assertEqual(mock_post.call_count, 1)

    def test_publish_not_called_before_finished(self):
        order = []

        def fake_get(*a, **k):
            order.append("get")
            if "publish" in order:
                # Permalink fetch after the publish.
                return self._FakeResp(
                    {"permalink": "https://www.instagram.com/reel/ig123/"})
            return self._FakeResp(
                {"status_code": "IN_PROGRESS" if len(order) < 3 else "FINISHED"})

        def fake_post(url, *a, **k):
            order.append("publish" if "media_publish" in url else "create")
            return self._FakeResp({"id": "creation123" if "create" in order[-1]
                                   else "ig123"})

        with mock.patch.object(self.ig.requests, "get",
                               side_effect=fake_get), \
             mock.patch.object(self.ig.requests, "post",
                               side_effect=fake_post):
            self.assertEqual(self.ig.publish("output/video_1100.mp4",
                                             {"title": "x", "caption": "c"}),
                             "ig123")
        # Two status checks happened before the publish call; the
        # permalink fetch is the last GET, after the publish.
        self.assertEqual(order.count("get"), 3)
        self.assertLess(order.index("get"), order.index("publish"))
        self.assertEqual(order[-1], "get")

    def test_media_publish_400_retried_once(self):
        err = self._FakeResp({"error": {"message": "bad request"}}, status=400)
        mid, mock_get, mock_post = self._run(
            [self._FakeResp({"status_code": "FINISHED"}),
             self._FakeResp({"status_code": "FINISHED"}),
             self._FakeResp({"permalink":
                             "https://www.instagram.com/reel/ig123/"})],
            [self._FakeResp({"id": "creation123"}),
             err,
             self._FakeResp({"id": "ig123"})])
        self.assertEqual(mid, "ig123")
        # create + failed publish + retried publish
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual(mock_get.call_count, 3)  # 2 polls + permalink

    def test_graph_v25_and_ten_minute_poll(self):
        self.assertEqual(self.ig.GRAPH,
                         "https://graph.facebook.com/v25.0")
        self.assertEqual(self.ig.POLL_TIMEOUT_SECONDS, 600)

    def test_permalink_fetch_failure_does_not_fail_publish(self):
        err = self._FakeResp({"error": {"message": "boom"}}, status=500)
        mid, mock_get, mock_post = self._run(
            [self._FakeResp({"status_code": "FINISHED"}), err],
            [self._FakeResp({"id": "creation123"}),
             self._FakeResp({"id": "ig123"})])
        # The Reel is live; a failed permalink lookup must not fail it.
        self.assertEqual(mid, "ig123")


class TestVaultRetryMissingOnly(unittest.TestCase):
    """A vault retry must not re-post to platforms already published."""

    def setUp(self):
        import tempfile, shutil
        self.tmp = tempfile.mkdtemp()
        self.old = os.getcwd()
        os.chdir(self.tmp)
        # The CI gate runs with GITHUB_TOKEN set: force the local vault
        # so these offline tests never touch the release.
        self._env_patch = mock.patch.dict(
            os.environ, {"VAULT_REMOTE": "0"})
        self._env_patch.start()
        os.makedirs("output/vault", exist_ok=True)
        with open("output/vault/vault.json", "w", encoding="utf-8") as f:
            json.dump({"entries": [{"topic_id": "t1", "slot": "11:00",
                                    "video": "output/vault/t1.mp4",
                                    "meta": {"title": "x"},
                                    "status": {"youtube": True,
                                               "facebook": True,
                                               "instagram": False}}]}, f)
        open("output/vault/t1.mp4", "wb").write(b"fake")
        import run as run_mod
        self.run_mod = run_mod
        self.called = []
        self.orig_publishers = dict(run_mod.PUBLISHERS)

        def _boom(platform):
            raise AssertionError(f"{platform} must not be re-posted")

        run_mod.PUBLISHERS = {
            "youtube": lambda v, m, d: _boom("youtube"),
            "facebook": lambda v, m, d: _boom("facebook"),
            "instagram": lambda v, m, d: self.called.append("instagram") or "ig1",
            "threads": lambda v, m, d: "dry-run",
            "telegram": lambda v, m, d: "dry-run"}

    def tearDown(self):
        self.run_mod.PUBLISHERS = self.orig_publishers
        self._env_patch.stop()
        os.chdir(self.old)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_only_missing_platform_is_published(self):
        from vault import pending_entries
        state = {"posts": []}
        self.assertTrue(self.run_mod.retry_vault(state, dry_run=False))
        self.assertEqual(self.called, ["instagram"])
        self.assertEqual(pending_entries(), [])
        self.assertEqual(len(state["posts"]), 1)


class TestVaultRemote(unittest.TestCase):
    """Release-backed vault: the video + manifest live in the `vault`
    release. The GitHub API is fully mocked — no network calls."""

    class _FakeResp:
        def __init__(self, payload, status=200):
            if isinstance(payload, bytes):
                self.content = payload
                self._json = None
                self.text = payload.decode("utf-8", "replace")
            else:
                self._json = payload
                self.content = json.dumps(payload).encode("utf-8")
                self.text = json.dumps(payload)
            self.status_code = status

        def json(self):
            return self._json

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"{self.status_code} error", response=self)

    def setUp(self):
        import tempfile
        import vault
        self.vault = vault
        self.tmp = tempfile.mkdtemp()
        self.old = os.getcwd()
        os.chdir(self.tmp)
        self.old_env = {k: os.environ.get(k) for k in
                        ("VAULT_REMOTE", "GITHUB_TOKEN", "GITHUB_REPOSITORY")}
        os.environ["VAULT_REMOTE"] = "1"
        os.environ["GITHUB_TOKEN"] = "gh-test"
        os.environ["GITHUB_REPOSITORY"] = "baba607/Celebrity_newx"
        # In-memory fake release: name -> asset.
        self.assets = {}
        self.next_id = 1
        self.deleted_asset_ids = []
        self.patches = [
            mock.patch.object(vault.requests, "get",
                              side_effect=self._fake_get),
            mock.patch.object(vault.requests, "post",
                              side_effect=self._fake_post),
            mock.patch.object(vault.time, "sleep", return_value=None),
            mock.patch.object(
                vault.gh_release, "get_or_create_release",
                return_value={"id": 7, "upload_url":
                              "https://uploads.github.com/x/releases/7/"
                              "assets{?name,label}"}),
            mock.patch.object(vault.gh_release, "delete_asset",
                              side_effect=self._fake_delete_asset),
        ]
        for p in self.patches:
            p.start()
        self.video = os.path.join(self.tmp, "video_1100.mp4")
        with open(self.video, "wb") as f:
            f.write(b"fake-video-bytes")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.chdir(self.old)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fake_get(self, url, headers=None, params=None, timeout=None):
        if url.endswith("/assets"):
            return self._FakeResp([{"id": a["id"], "name": a["name"]}
                                   for a in self.assets.values()])
        # GET /releases/assets/{id} — download.
        asset_id = int(url.rsplit("/", 1)[-1])
        for a in self.assets.values():
            if a["id"] == asset_id:
                return self._FakeResp(a["content"])
        return self._FakeResp({"message": "Not Found"}, status=404)

    def _fake_post(self, url, headers=None, params=None, data=None,
                   timeout=None):
        name = (params or {}).get("name")
        aid = self.next_id
        self.next_id += 1
        self.assets[name] = {"id": aid, "name": name, "content": data}
        return self._FakeResp({"id": aid, "name": name})

    def _fake_delete_asset(self, asset_id, token):
        self.deleted_asset_ids.append(asset_id)
        for name, a in list(self.assets.items()):
            if a["id"] == asset_id:
                del self.assets[name]

    def _manifest(self):
        return json.loads(self.assets["vault.json"]["content"].decode("utf-8"))

    def _add(self):
        return self.vault.add_to_vault(
            self.video, "t1", "11:00", {"title": "x"}, remote=True,
            fingerprint="abc123")

    def test_add_to_vault_uploads_video_and_manifest(self):
        entry = self._add()
        self.assertIn("t1_1100.mp4", self.assets)
        self.assertEqual(self.assets["t1_1100.mp4"]["content"],
                         b"fake-video-bytes")
        self.assertEqual(entry["video_asset"],
                         self.assets["t1_1100.mp4"]["id"])
        self.assertEqual(entry["fingerprint"], "abc123")
        m = self._manifest()
        self.assertEqual(len(m["entries"]), 1)
        self.assertEqual(m["entries"][0]["topic_id"], "t1")
        self.assertFalse(self.vault.is_complete(entry))

    def test_mark_published_saves_manifest_after_each_platform(self):
        entry = self._add()
        first_manifest = self.assets["vault.json"]["content"]
        self.vault.mark_published(entry, "youtube", remote=True)
        m = self._manifest()
        self.assertTrue(m["entries"][0]["status"]["youtube"])
        self.assertFalse(m["entries"][0]["status"]["facebook"])
        # The manifest asset was replaced (delete + re-upload).
        self.assertNotEqual(self.assets["vault.json"]["content"],
                            first_manifest)
        self.assertIn("t1_1100.mp4", self.assets)

    def test_quarantine_after_3_attempts(self):
        entry = self._add()
        self.assertFalse(self.vault.record_failed_attempt(entry, remote=True))
        self.assertFalse(self.vault.record_failed_attempt(entry, remote=True))
        self.assertTrue(self.vault.record_failed_attempt(entry, remote=True))
        self.assertEqual(self.vault.pending_entries(remote=True), [])
        m = self.vault.load_manifest(remote=True)
        self.assertEqual(len(m["quarantined"]), 1)
        self.assertEqual(m["quarantined"][0]["topic_id"], "t1")
        # Video stays stored; the script is still known (dedup).
        self.assertIn("t1_1100.mp4", self.assets)
        self.assertTrue(self.vault.has_fingerprint("abc123", remote=True))

    def test_fingerprint_dedup(self):
        self._add()
        self.assertTrue(self.vault.has_fingerprint("abc123", remote=True))
        self.assertFalse(self.vault.has_fingerprint("nope", remote=True))
        self.assertIn("abc123", self.vault.fingerprints(remote=True))

    def test_remove_entry_refuses_while_incomplete(self):
        entry = self._add()
        self.assertFalse(self.vault.remove_entry(entry, remote=True))
        self.assertIn("t1_1100.mp4", self.assets)
        self.assertEqual(len(self.vault.pending_entries(remote=True)), 1)
        for p in ("youtube", "facebook", "instagram"):
            self.vault.mark_published(entry, p, remote=True)
        self.assertTrue(self.vault.remove_entry(entry, remote=True))
        self.assertNotIn("t1_1100.mp4", self.assets)
        self.assertIn(entry["video_asset"], self.deleted_asset_ids)
        m = self.vault.load_manifest(remote=True)
        self.assertEqual(m["done"]["t1"]["fingerprint"], "abc123")

    def test_get_video_downloads_release_asset(self):
        entry = self._add()
        dest = os.path.join(self.tmp, "downloaded.mp4")
        self.assertEqual(self.vault.get_video(entry, dest, remote=True), dest)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), b"fake-video-bytes")


class TestRepoHygiene(unittest.TestCase):
    def test_no_hardcoded_secrets(self):
        # No plausible real key/token literal anywhere in code/docs.
        pat = re.compile(r"(sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|"
                         r"ya29\.[0-9A-Za-z_-]{10,}|EAAC[A-Za-z0-9]{20,})")
        bad = []
        for dirpath, _, files in os.walk(ROOT):
            if ".git" in dirpath or "output" in dirpath \
                    or ".venv" in dirpath:
                # .venv is gitignored third-party code (e.g. yt-dlp
                # extractors carry lookalike key strings) — never repo
                # code and never pushed; only scan real repo files.
                continue
            for fn in files:
                p = os.path.join(dirpath, fn)
                if fn.endswith((".py", ".yml", ".yaml", ".md", ".json", ".txt")):
                    text = open(p, encoding="utf-8", errors="ignore").read()
                    if pat.search(text):
                        bad.append(p)
        self.assertEqual(bad, [], f"possible hardcoded secret in {bad}")

    def test_topics_bank(self):
        bank = json.load(open(os.path.join(ROOT, "topics.json"), encoding="utf-8"))
        self.assertEqual(bank["channel"], "Celebrity_newx")
        per_slot = {}
        for t in bank["topics"]:
            per_slot[t["slot"]] = per_slot.get(t["slot"], 0) + 1
            # script is None when seeded, but a real run fills it in and
            # commits topics.json back — either state is valid; it must
            # never be a non-string.
            self.assertTrue(t.get("script") is None
                            or isinstance(t.get("script"), str))
        self.assertEqual(per_slot, {"06:00": 10, "11:00": 10, "15:00": 10})

    def test_video_specs_constants(self):
        src = open(os.path.join(ROOT, "scripts", "make_video.py"),
                   encoding="utf-8").read()
        self.assertIn("hm_omega", src)
        self.assertIn("hi-IN-Neural2-B", src)
        self.assertIn("hi-IN-MadhurNeural", src)
        self.assertIn("min(zoom+0.0007,1.14)", src)
        self.assertIn("0.25", src)  # music volume


class TestKaraokeAss(unittest.TestCase):
    def test_build_ass_gold_highlight_and_timings(self):
        from word_captions import build_ass
        timings = [
            {"word": "आज", "start": 0.0, "end": 0.4},
            {"word": "की", "start": 0.4, "end": 0.6},
            {"word": "बड़ी", "start": 0.6, "end": 1.0},
            {"word": "खबर", "start": 1.0, "end": 1.5},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "captions.ass")
            self.assertEqual(build_ass(timings, out), out)
            text = open(out, encoding="utf-8").read()
        self.assertIn("{\\c&H5EC4EE&}", text)  # gold spoken word (0xEEC45E)
        self.assertIn("0:00:00.00", text)      # first word start preserved
        self.assertIn("0:00:01.50", text)      # last word end preserved
        self.assertIn("आज", text)
        self.assertIn("[Events]", text)

    def test_build_ass_rejects_empty_timings(self):
        from word_captions import build_ass
        with self.assertRaises(ValueError):
            build_ass([], "/tmp/never.ass")

    def test_whisper_small_load_failure_falls_back_to_tiny(self):
        from word_captions import whisper_word_timings

        class FakeWord:
            def __init__(self, s, e):
                self.start, self.end, self.word = s, e, "x"

        class FakeSeg:
            words = [FakeWord(0.0, 0.5), FakeWord(0.5, 1.0)]

        class FakeModel:
            def __init__(self, name, device, compute_type):
                if name == "small":
                    raise RuntimeError("no small model here")
                self.name = name

            def transcribe(self, path, language, word_timestamps):
                return [FakeSeg()], None

        fake_mod = mock.MagicMock()
        fake_mod.WhisperModel = FakeModel
        with mock.patch.dict(sys.modules, {"faster_whisper": fake_mod}):
            out = whisper_word_timings("/tmp/voice.mp3", "आज की खबर है।")
        self.assertEqual(len(out), 4)  # script's own words, timed by whisper
        self.assertEqual(out[0]["word"], "आज")
        self.assertEqual(out[-1]["end"], 1.0)


class TestMusicBundle(unittest.TestCase):
    def test_decode_bundle_round_trip(self):
        import base64
        from make_video import _decode_bundle
        raw = os.urandom(2048)
        with tempfile.TemporaryDirectory() as tmp:
            b64 = os.path.join(tmp, "track.oga.b64")
            with open(b64, "w", encoding="utf-8") as f:
                f.write(base64.b64encode(raw).decode())
            dest = os.path.join(tmp, "track.oga")
            self.assertEqual(_decode_bundle(b64, dest), dest)
            self.assertEqual(open(dest, "rb").read(), raw)

    def test_music_track_prefers_bundle_over_download(self):
        import base64
        from make_video import music_track
        raw = os.urandom(2048)
        with tempfile.TemporaryDirectory() as tmp:
            music_dir = os.path.join(tmp, "music")
            os.makedirs(music_dir)
            manifest = {"slots": {"11:00": [{"title": "Limit 70",
                                              "file": "Limit_70.oga",
                                              "url": "https://example.invalid/x.oga"}]}}
            with open(os.path.join(tmp, "music.json"), "w", encoding="utf-8") as f:
                json.dump(manifest, f)
            with open(os.path.join(music_dir, "Limit_70.oga.b64"), "w",
                      encoding="utf-8") as f:
                f.write(base64.b64encode(raw).decode())
            got = music_track("11:00", assets_dir=tmp)
            self.assertEqual(got, os.path.join(music_dir, "Limit_70.oga"))
            self.assertEqual(open(got, "rb").read(), raw)

    def test_repo_bundle_decodes(self):
        # The real bundled track ships in the repo; decode must work.
        from make_video import music_track
        got = music_track("11:00", assets_dir=os.path.join(ROOT, "assets"))
        self.assertTrue(got.endswith("Limit_70.oga"))
        self.assertGreater(os.path.getsize(got), 1_000_000)


class TestMusicMix(unittest.TestCase):
    def test_mix_filter_rahasya_style(self):
        from make_video import _mix_filters
        filt = ";".join(_mix_filters(2, True, 70.0))
        self.assertIn("normalize=0", filt)
        self.assertIn("alimiter=limit=0.95", filt)
        self.assertIn("afade=t=in:st=0:d=2", filt)
        self.assertIn("afade=t=out:st=66.0:d=4", filt)
        self.assertIn("volume=0.25", filt)


class TestAutoEditorTrim(unittest.TestCase):
    def test_trim_skips_when_auto_editor_missing(self):
        from make_video import _trim_sentence_audio
        with mock.patch("make_video.shutil.which", return_value=None):
            self.assertEqual(_trim_sentence_audio("/tmp/sent0.mp3"),
                             "/tmp/sent0.mp3")

    def test_trim_keeps_original_when_shrunk_over_30_percent(self):
        from make_video import _trim_sentence_audio
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "sent0.mp3")
            trimmed = os.path.join(tmp, "sent0_trim.mp3")
            open(src, "wb").write(b"x" * 5000)
            open(trimmed, "wb").write(b"x" * 5000)
            with mock.patch("make_video.shutil.which",
                            return_value="/usr/bin/auto-editor"), \
                 mock.patch("make_video._mean_volume_db",
                            return_value=-20.0), \
                 mock.patch("make_video._audio_duration",
                            side_effect=[10.0, 6.0]), \
                 mock.patch("make_video.subprocess.run",
                            return_value=mock.Mock(returncode=0)):
                self.assertEqual(_trim_sentence_audio(src), src)
            # The over-shrunk trim output is discarded.
            self.assertFalse(os.path.exists(trimmed))

    def test_build_narration_inserts_gap_between_sentences(self):
        from make_video import build_narration
        with tempfile.TemporaryDirectory() as tmp:
            workdir = os.path.join(tmp, "tts")

            def fake_tts(text, path):
                open(path, "wb").write(b"x" * 100)
                return True

            with mock.patch("make_video.tts_sentence",
                            side_effect=fake_tts), \
                 mock.patch("make_video._trim_sentence_audio",
                            side_effect=lambda p: p), \
                 mock.patch("make_video._audio_duration",
                            return_value=5.0), \
                 mock.patch("make_video.subprocess.run"):
                audio, durations = build_narration(
                    "पहली खबर। दूसरी खबर।", workdir)
            self.assertEqual(durations, [5.08, 5.0])
            list_text = open(os.path.join(workdir, "tts_list.txt")).read()
            self.assertIn("gap.mp3", list_text)


if __name__ == "__main__":
    unittest.main()
