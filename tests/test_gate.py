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
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from hindi_numbers import number_to_hindi_words, convert_for_tts  # noqa: E402
from gen_scripts import (score_hook, qc_script, deterministic_script,  # noqa: E402
                         FILLER_PHRASES)
from make_video import devanagari_to_roman  # noqa: E402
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

    def test_deterministic_from_news_only(self):
        # Real facts in -> real facts out: movie name + date must appear,
        # and no generic filler may be used to pad the script.
        item = {"title": "जवान ने बॉक्स ऑफिस पर रिकॉर्ड तोड़ा, पहले हफ्ते में "
                         "500 करोड़ की कमाई - ABP News",
                "description": "शाहरुख खान की फिल्म जवान ने पहले हफ्ते में "
                               "500 करोड़ रुपये की कमाई की है। फिल्म को "
                               "दर्शकों से जबरदस्त प्रतिक्रिया मिली है।",
                "source": "ABP News", "url": "https://example.com/x",
                "published_at": "2026-12-08T00:00:00Z"}
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("जवान", out["script"])
        self.assertIn("500 करोड़", out["script"])
        self.assertIn("8 दिसंबर 2026", out["script"])
        self.assertIn("ABP News", out["script"])
        for phrase in FILLER_PHRASES:
            self.assertNotIn(phrase, out["script"])

    def test_deterministic_skips_factless_item(self):
        # Bare headline, no numbers, no description -> no script at all,
        # never a padded filler video.
        item = {"title": "IPL में बड़ा उलटफेर", "source": "News18 Hindi",
                "url": "https://example.com/x", "published_at": "2026-12-07T00:00:00Z"}
        self.assertIsNone(deterministic_script(item, "cricket"))

    def test_roman_transliteration(self):
        # Kokoro must never be fed Devanagari (it appends an "anus"
        # sound); romanized output must contain no Devanagari chars.
        roman = devanagari_to_roman("बॉलीवुड से बड़ी खबर है। आईपीएल 2027")
        self.assertNotRegex(roman, r"[\u0900-\u097F]")
        self.assertIn("IPL", roman)
        self.assertIn("2027", roman)
        self.assertIn("khabar", roman)
        self.assertEqual(devanagari_to_roman("भारत ने ऑस्ट्रेलिया को हराया।"),
                         "bhaarat ne ostreliyaa ko haraayaa.")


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

    def test_sensitive_developing_is_held_not_auto_published(self):
        items = [self._item("बॉलीवुड स्टार की मौत से फैंस शॉक में",
                            "ABP News", topic="celebrity")]
        verified, _ = verify_items(items, self.cfg, self.now)
        self.assertEqual(verified[0]["status"], "DEVELOPING")
        self.assertTrue(verified[0]["held_for_review"])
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
        self.assertTrue(all(s["status"] in ("VERIFIED", "DEVELOPING")
                            for s in selected))

    def test_developing_script_marks_unconfirmed(self):
        item = self._item("फिल्म जवान का ट्रेलर 8 दिसंबर को रिलीज़ होगा",
                          "ABP News")
        item["description"] = ("शाहरुख खान की फिल्म जवान का ट्रेलर "
                               "8 दिसंबर को रिलीज़ होगा।")
        item["verification_status"] = "DEVELOPING"
        out = deterministic_script(item, "bollywood")
        self.assertIsNotNone(out)
        self.assertIn("कहा जाता है", out["script"])
        self.assertIn("पूरी पुष्टि अभी बाकी", out["script"])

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
             self._FakeResp({"status_code": "FINISHED"})],
            [self._FakeResp({"id": "creation123"}),
             self._FakeResp({"id": "ig123"})])
        self.assertEqual(mid, "ig123")
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(mock_post.call_count, 2)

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
        # Two status checks happened before the publish call.
        self.assertEqual(order.count("get"), 2)
        self.assertLess(order.index("get"), order.index("publish"))

    def test_media_publish_400_retried_once(self):
        err = self._FakeResp({"error": {"message": "bad request"}}, status=400)
        mid, mock_get, mock_post = self._run(
            [self._FakeResp({"status_code": "FINISHED"}),
             self._FakeResp({"status_code": "FINISHED"})],
            [self._FakeResp({"id": "creation123"}),
             err,
             self._FakeResp({"id": "ig123"})])
        self.assertEqual(mid, "ig123")
        # create + failed publish + retried publish
        self.assertEqual(mock_post.call_count, 3)


class TestVaultRetryMissingOnly(unittest.TestCase):
    """A vault retry must not re-post to platforms already published."""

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


if __name__ == "__main__":
    unittest.main()
