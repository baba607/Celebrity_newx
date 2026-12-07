#!/usr/bin/env python3
"""Offline unit-test gate — runs in daily-video.yml before any build/post.
No network, no keys, no heavy models required.
Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from hindi_numbers import number_to_hindi_words, convert_for_tts  # noqa: E402
from gen_scripts import score_hook, qc_script, deterministic_script  # noqa: E402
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

    def test_deterministic_from_news_only(self):
        item = {"title": "IPL में बड़ा उलटफेर", "source": "News18 Hindi",
                "url": "https://example.com/x", "published_at": "2026-12-07T00:00:00Z"}
        out = deterministic_script(item, "cricket")
        self.assertIn("IPL में बड़ा उलटफेर", out["script"])
        self.assertTrue(600 <= len(out["script"]) <= 1250, len(out["script"]))


class TestMeta(unittest.TestCase):
    def test_deterministic_has_brand_hashtag(self):
        meta = deterministic_meta("क्रिकेट की बड़ी खबर। " * 20, topic="cricket")
        self.assertIn("#CelebrityNewx", meta["hashtags"])
        self.assertTrue(meta["title"].startswith("क्रिकेट") or len(meta["title"]) <= 100)

    def test_validate_adds_brand(self):
        meta = validate_meta({"title": "क्रिकेट खबर", "hashtags": []}, "क्रिकेट खबर")
        self.assertIn("#CelebrityNewx", meta["hashtags"])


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
        self.orig = run_mod.publish_all
        run_mod.publish_all = lambda v, m, d: (
            {"youtube": "dry-run" if d else "yt1",
             "facebook": "dry-run" if d else "fb1",
             "instagram": "dry-run" if d else "ig1",
             "threads": "dry-run", "telegram": "dry-run"}, [])

    def tearDown(self):
        self.run_mod.publish_all = self.orig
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


class TestRepoHygiene(unittest.TestCase):
    def test_no_hardcoded_secrets(self):
        # No plausible real key/token literal anywhere in code/docs.
        pat = re.compile(r"(sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|"
                         r"ya29\.[0-9A-Za-z_-]{10,}|EAAC[A-Za-z0-9]{20,})")
        bad = []
        for dirpath, _, files in os.walk(ROOT):
            if ".git" in dirpath or "output" in dirpath:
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
            self.assertIsNone(t.get("script"))  # seeded script:null
        self.assertEqual(per_slot, {"06:00": 10, "11:00": 10, "15:00": 10})

    def test_video_specs_constants(self):
        src = open(os.path.join(ROOT, "scripts", "make_video.py"),
                   encoding="utf-8").read()
        self.assertIn("hm_omega", src)
        self.assertIn("hi-IN-Neural2-B", src)
        self.assertIn("hi-IN-MadhurNeural", src)
        self.assertIn("min(zoom+0.0007,1.14)", src)
        self.assertIn("0.25", src)  # music volume


if __name__ == "__main__":
    unittest.main()
