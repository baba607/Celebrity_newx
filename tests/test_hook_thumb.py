#!/usr/bin/env python3
"""Tests for the 2026-12-08 hook/thumbnail/multi-photo fixes.

User feedback on quality_sample.mp4: the video was good AFTER the
start, but the starting was boring (hook = headline restated); every
video needs a thumbnail; and only ONE photo showed though 4 were
fetched. These tests pin the three fixes.
"""
import os
import sys
import tempfile
import unittest
import unittest.mock as mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts",
                                "agents"))

from script_agent import (  # noqa: E402
    hook_is_interesting, make_hook, validate_script,
)
from make_video import assign_photos, resolve_image_query  # noqa: E402
from thumbnail import fit_hook_lines, make_thumbnail  # noqa: E402
from fetch_photos import related_queries_from_text  # noqa: E402


class TestHookCuriosityGap(unittest.TestCase):
    MITHUN_TITLE = ("मिथुन चक्रवर्ती की 350 फिल्में — सबसे ज्यादा "
                    "फिल्में करने वाले एक्टर")
    MITHUN_BODY = ("मिथुन चक्रवर्ती ने 350 से ज्यादा फिल्में — हिंदी "
                   "और बंगाली में सबसे ज्यादा, साथ ही भोजपुरी, तेलुगु, "
                   "ओड़िया, तमिल, कन्नड़ और पंजाबी में भी। मिथुन ने "
                   "1976 में मृगया से डेब्यू किया था।")

    def test_hook_has_number_and_question_not_headline(self):
        hook = make_hook("मिथुन चक्रवर्ती", self.MITHUN_TITLE,
                         self.MITHUN_BODY)
        self.assertEqual(
            hook, "350 फिल्में — मिथुन चक्रवर्ती ने ये कैसे कर दिखाया?")
        ok, why = hook_is_interesting(hook, self.MITHUN_TITLE)
        self.assertTrue(ok, why)
        self.assertLessEqual(len(hook), 120)

    def test_hook_never_repeats_the_same_number(self):
        # "350 फिल्में" in the title + bare "350" in "350 से ज्यादा"
        # is ONE fact — never "350 फिल्में, 350 — ...".
        hook = make_hook("मिथुन चक्रवर्ती", self.MITHUN_TITLE,
                         self.MITHUN_BODY)
        self.assertEqual(hook.count("350"), 1)

    def test_hook_years_never_lead(self):
        # Years are dates, not hook facts: "2024" must not beat
        # "350 फिल्में".
        hook = make_hook("मिथुन चक्रवर्ती", self.MITHUN_TITLE,
                         self.MITHUN_BODY + " 2024 में उन्हें दादासाहेब "
                         "फाल्के अवॉर्ड मिला था।")
        self.assertNotIn("2024", hook)

    def test_hook_without_numbers_asks_a_question(self):
        hook = make_hook("श्रद्धा कपूर",
                         "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर",
                         "श्रद्धा कपूर फैंस की तारीफ सुनकर रो पड़ीं।")
        ok, why = hook_is_interesting(hook)
        self.assertTrue(ok, why)
        self.assertTrue("?" in hook or "क्यों" in hook)

    def test_hook_never_a_flat_opener(self):
        ok, _ = hook_is_interesting("आज की खबर है कि मिथुन ने 350 "
                                    "फिल्में कीं।")
        self.assertFalse(ok)

    def test_hook_equal_to_headline_rejected(self):
        ok, _ = hook_is_interesting(self.MITHUN_TITLE, self.MITHUN_TITLE)
        self.assertFalse(ok)

    def test_validator_rejects_flat_headline_hook(self):
        item = {
            "title": self.MITHUN_TITLE,
            "description": self.MITHUN_BODY,
            "article_text": self.MITHUN_BODY,
            "source": "Test", "published_at": "2026-12-08",
            "verification_status": "VERIFIED",
        }
        script = (self.MITHUN_TITLE + "\n" + self.MITHUN_BODY + " "
                  "मिथुन ने 1976 में मृगया से डेब्यू किया था और पहली "
                  "ही फिल्म के लिए नेशनल अवॉर्ड जीता था। डिस्को डांसर "
                  "(1982) ने उन्हें सुपरस्टार बना दिया था। 2024 में "
                  "उन्हें दादासाहेब फाल्के अवॉर्ड मिला था।\n"
                  "आपको मिथुन चक्रवर्ती की यह खबर कैसी लगी? कमेंट में "
                  "बताइए, और Celebrity_newx को फॉलो करें।")
        issues = validate_script(script, item)
        self.assertTrue(any("hook" in i.lower() for i in issues),
                        f"flat headline hook should fail validation: "
                        f"{issues}")


class TestThumbnail(unittest.TestCase):
    HOOK = "350 फिल्में — मिथुन चक्रवर्ती ने ये कैसे कर दिखाया?"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        from PIL import Image
        self.photo = os.path.join(self.tmp, "photo.jpg")
        Image.new("RGB", (1200, 900), (40, 80, 140)).save(self.photo)

    def test_thumbnail_created_1080x1920(self):
        out = os.path.join(self.tmp, "thumb.jpg")
        result = make_thumbnail(self.photo, self.HOOK, out)
        self.assertEqual(result, out)
        from PIL import Image
        self.assertEqual(Image.open(out).size, (1080, 1920))

    def test_thumbnail_text_fits_safe_margins(self):
        # Every wrapped hook line must fit the 960px safe box at the
        # fitted font size (60px margin each side).
        from PIL import Image, ImageDraw
        from thumbnail import _text_width, MAX_TEXT_WIDTH
        draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
        lines, size = fit_hook_lines(draw, self.HOOK)
        self.assertLessEqual(len(lines), 4)
        for ln in lines:
            self.assertLessEqual(
                _text_width(draw, ln, size, bold=True), MAX_TEXT_WIDTH,
                f"line overflows safe width: {ln!r}")

    def test_thumbnail_without_photo_still_builds(self):
        out = os.path.join(self.tmp, "thumb2.jpg")
        result = make_thumbnail(None, self.HOOK, out)
        self.assertEqual(result, out)


class TestMultiPhoto(unittest.TestCase):
    def test_assign_photos_uses_all_photos(self):
        photos = ["p0.jpg", "p1.jpg", "p2.jpg", "p3.jpg"]
        assigned = assign_photos(photos, 7)
        self.assertEqual(len(assigned), 7)
        self.assertGreaterEqual(len(set(assigned)), 3)
        for a, b in zip(assigned, assigned[1:]):
            self.assertNotEqual(a, b, "adjacent segments repeat a photo")

    def test_assign_photos_single_photo_is_all_there_is(self):
        self.assertEqual(assign_photos(["only.jpg"], 3), ["only.jpg"] * 3)
        self.assertEqual(assign_photos([], 3), [])

    def test_image_query_is_the_person_not_the_bucket(self):
        # The old bug: --topic "bollywood" was the Commons query, so
        # the video got generic photos instead of the person.
        q = resolve_image_query("मिथुन चक्रवर्ती ने 350 फिल्में कीं।",
                                "350 फिल्में — मिथुन चक्रवर्ती ने ये "
                                "कैसे कर दिखाया?", "bollywood")
        self.assertIn("मिथुन", q)
        self.assertNotEqual(q, "bollywood")

    def test_related_queries_from_text(self):
        text = ("मिथुन ने 1976 में मृगया से डेब्यू किया था। डिस्को "
                "डांसर (1982) ने उन्हें सुपरस्टार बना दिया था। 2024 "
                "में उन्हें दादासाहेब फाल्के अवॉर्ड मिला था।")
        qs = related_queries_from_text(text)
        self.assertIn("डिस्को डांसर", qs)
        self.assertIn("मृगया", qs)
        self.assertIn("दादासाहेब फाल्के", qs)
        self.assertFalse(any("।" in q for q in qs),
                         "query must not cross a sentence boundary")

    def test_related_entity_fallback_fills_thin_main_query(self):
        # Main person query finds nothing; a related film query finds
        # photos — the video must use those instead of one photo.
        import stock_media

        def fake_meta(query, dest_dir, limit=4):
            if "Disco" in query:
                metas = [{"title": f"File:Disco{i}.jpg",
                          "url": "http://x/y.jpg",
                          "author": f"A{i}", "license": "CC BY 3.0"}
                         for i in range(2)]
                return [os.path.join(dest_dir, f"disco{i}.jpg")
                        for i in range(2)], metas
            return [], []

        with mock.patch.object(stock_media, "_wikimedia_with_meta",
                               side_effect=fake_meta), \
             mock.patch.object(stock_media, "stock_clips",
                               return_value=[]), \
             mock.patch("fetch_photos.get_photos_from_category",
                        return_value=[]):
            with tempfile.TemporaryDirectory() as d:
                for i in range(2):
                    open(os.path.join(d, f"disco{i}.jpg"), "wb").write(b"x")
                photos, clips, credits, queries = \
                    stock_media.fetch_visuals_with_credits(
                        {"image_query": "Nobody Unknown",
                         "stock_query": "x"},
                        d, limit=2, extra_queries=["Disco Dancer"])
        self.assertEqual(len(photos), 2)
        self.assertTrue(all("disco" in p for p in photos))
        # Provenance: both came from the related query, none is a
        # photo of the person — assign_photos must still use them
        # (they are all the video has).
        self.assertEqual(queries, ["Disco Dancer", "Disco Dancer"])


class TestScenePhotoMatching(unittest.TestCase):
    # 2026-12-08 regression: quality_sample2 showed generic disco
    # images (Commons results for 'Disco Dancer') on the Dadasaheb
    # Phalke award sentence and the records sentence — a related
    # photo must only appear where its entity is mentioned.
    SENTS = [
        "350 फिल्में — मिथुन चक्रवर्ती ने ये कैसे कर दिखाया?",
        "मिथुन चक्रवर्ती ने 350 से ज्यादा फिल्में कीं।",
        "मिथुन ने 1976 में मृगया से डेब्यू किया था।",
        "डिस्को डांसर (1982) ने उन्हें सुपरस्टार बना दिया था।",
        "2024 में उन्हें दादासाहेब फाल्के अवॉर्ड मिला था।",
        "यह रिकॉर्ड 1976-2025 को हिंदी सिनेमा में बना था।",
        "ऐसे ही रिकॉर्ड्स की कहानियां जानने के लिए फॉलो करें।",
    ]
    PHOTOS = ["mithun0.jpg", "mithun1.jpg", "mithun2.jpg",
              "mithun3.jpg", "disco0.jpg", "disco1.jpg"]
    QUERIES = [None, None, None, None, "डिस्को डांसर", "डिस्को डांसर"]

    def test_related_photo_only_on_matching_sentence(self):
        assigned = assign_photos(self.PHOTOS, len(self.SENTS),
                                 self.SENTS, self.QUERIES)
        self.assertEqual(len(assigned), len(self.SENTS))
        # Disco photos only on the Disco Dancer sentence (index 3).
        for i, photo in enumerate(assigned):
            if i == 3:
                self.assertIn(photo, ("disco0.jpg", "disco1.jpg"))
            else:
                self.assertTrue(photo.startswith("mithun"),
                                f"segment {i} shows {photo}")
        for a, b in zip(assigned, assigned[1:]):
            self.assertNotEqual(a, b, "adjacent segments repeat a photo")

    def test_unmatched_related_photo_never_shown(self):
        queries = [None, None, "मृगया", "कुछ और"]
        sents = ["मिथुन ने 1976 में मृगया से डेब्यू किया था।",
                 "2024 में उन्हें दादासाहेब फाल्के अवॉर्ड मिला था।"]
        assigned = assign_photos(
            ["m0.jpg", "m1.jpg", "mrigaya.jpg", "other.jpg"],
            len(sents), sents, queries)
        # 'मृगया' photo on sentence 0 only; 'कुछ और' matches nothing.
        self.assertEqual(assigned[0], "mrigaya.jpg")
        self.assertTrue(assigned[1].startswith("m"))
        self.assertNotIn("other.jpg", assigned)

    def test_no_person_photos_falls_back_to_all(self):
        assigned = assign_photos(
            ["disco0.jpg", "disco1.jpg"], 3,
            ["कुछ भी।", "कुछ और।", "तीसरा।"],
            ["Disco Dancer", "Disco Dancer"])
        self.assertEqual(len(assigned), 3)
        self.assertTrue(all("disco" in p for p in assigned))


if __name__ == "__main__":
    unittest.main()
