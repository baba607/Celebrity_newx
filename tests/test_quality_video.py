#!/usr/bin/env python3
"""Quality tests for the video pipeline (Problems 1-3, 2026-12-08).

(a) captions never exceed the safe width (1080 - 2*60 px);
(b) no source/outlet name appears in any generated script;
(c) video duration = narration audio duration + tail;
(d) no doubled-quote artifacts in script text.

Regression fixture: the REAL Patrika body behind the Shraddha video
(output/shraddha_full2.mp4, 85.3s) whose 0:37 frame showed a caption
running off both edges, whose script said "यह खबर Dainik Bhaskar पर
... छपी है।" and carried "बोलीं, ''आपको..." quote junk, and whose
86.4s narration was cut to an 85.3s video.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts", "agents"))

from word_captions import (  # noqa: E402
    CAPTION_FONT_SIZE, CAPTION_MAX_WIDTH, build_ass, caption_text_width,
    fit_caption_lines, to_srt,
)
from make_video import (  # noqa: E402
    MIN_TAIL_SECONDS, TAIL_SECONDS, check_durations,
    compute_video_duration, verify_video_duration,
)
from script_agent import (  # noqa: E402
    clean_quote_artifacts, strip_source_mentions, validate_script,
    write_script_deterministic,
)
from gen_scripts import deterministic_script  # noqa: E402

# The exact article body behind the broken video (see module docstring).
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


# A long Hindi caption line — the 0:37 frame showed one of these
# running off both edges ("आपको इस अवत..." cut).
LONG_HINDI_LINE = (
    "थिएटर में फैंस के सामने रो पड़ीं श्रद्धा कपूर और दर्शकों की "
    "तारीफ सुनकर उनके आंसू छलक पड़े")


def _ass_dialogue_lines(ass_text):
    """Yield (font_size, [line, ...]) per Dialogue, overrides stripped."""
    for line in ass_text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        text = line.split(",", 9)[-1]
        size = CAPTION_FONT_SIZE
        m = re.search(r"\{\\fs(\d+)\}", text)
        if m:
            size = int(m.group(1))
        text = re.sub(r"\{[^}]*\}", "", text)
        yield size, text.split("\\N")


class TestCaptionSafeWidth(unittest.TestCase):
    """(a) Caption wrap never exceeds the safe width (1080 - 2*60)."""

    def test_long_hindi_line_wraps_within_safe_width(self):
        lines, size = fit_caption_lines(LONG_HINDI_LINE)
        # It must wrap (one line would overflow) and every line must
        # fit the 960px safe width at the returned font size.
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(
                caption_text_width(line, size), CAPTION_MAX_WIDTH,
                f"caption line overflows: {line!r} "
                f"({caption_text_width(line, size):.0f}px > "
                f"{CAPTION_MAX_WIDTH}px)")
        self.assertEqual(" ".join(lines), LONG_HINDI_LINE)

    def test_single_too_long_word_shrinks_then_splits(self):
        # A single 40-char word cannot wrap: the font must shrink, and
        # if it still does not fit, the word is hard-split — never
        # overflow, never an exception.
        word = "अ" * 40
        lines, size = fit_caption_lines(word)
        self.assertLessEqual(size, CAPTION_FONT_SIZE)
        for line in lines:
            self.assertLessEqual(caption_text_width(line, size),
                                 CAPTION_MAX_WIDTH)
        self.assertEqual("".join(lines), word)

    def test_build_ass_dialogues_fit_safe_width(self):
        # End to end through build_ass: every Dialogue line, at its
        # own (possibly shrunk) font size, fits the safe width.
        words = LONG_HINDI_LINE.split()
        timings = [{"word": w, "start": i * 0.4, "end": (i + 1) * 0.4}
                   for i, w in enumerate(words)]
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "captions.ass")
            build_ass(timings, out)
            text = open(out, encoding="utf-8").read()
        self.assertIn("PlayResX: 1080", text)
        self.assertIn("PlayResY: 1920", text)
        self.assertIn(",60,60,", text)  # 60px side margins
        for size, dialog_lines in _ass_dialogue_lines(text):
            for line in dialog_lines:
                self.assertLessEqual(
                    caption_text_width(line, size), CAPTION_MAX_WIDTH,
                    f"ASS line overflows at fs{size}: {line!r}")

    def test_to_srt_lines_fit_safe_width(self):
        # The SRT fallback gets the same wrap treatment.
        srt = to_srt([{"word": w, "start": i * 0.4, "end": (i + 1) * 0.4}
                      for i, w in enumerate(LONG_HINDI_LINE.split())])
        for block in srt.strip().split("\n\n"):
            for line in block.splitlines()[2:]:
                self.assertLessEqual(
                    caption_text_width(line, CAPTION_FONT_SIZE),
                    CAPTION_MAX_WIDTH,
                    f"SRT line overflows: {line!r}")


class TestNoSourceNameInScript(unittest.TestCase):
    """(b) No source name appears in any generated script."""

    def test_shraddha_script_names_no_source(self):
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        for name in ("Dainik Bhaskar", "दैनिक भास्कर"):
            self.assertNotIn(name, out["script"])
        self.assertNotIn("छपी है", out["script"])
        # The source stays in the description metadata, not the video.
        self.assertIn("Dainik Bhaskar", out["desc_extra"])
        # ...and there is NO hedging anywhere (Dec 11): an unconfirmed
        # story is REJECTED upstream, never hedged into a script.
        self.assertNotIn("कहा जाता है", out["script"])
        self.assertNotIn("पुष्टि", out["script"])
        self.assertNotIn("चर्चा में है", out["script"])

    def test_body_naming_other_outlets_is_stripped(self):
        # The body names Patrika and AajTak outright; neither may
        # reach the script, whichever writer produces it.
        body = (SHRADDHA_BODY + " Patrika के अनुसार श्रद्धा कपूर "
                "थिएटर में फैंस से मिलीं। AajTak पर दिखाया गया कि "
                "श्रद्धा कपूर की फिल्म ईठा 4 दिसंबर 2026 को रिलीज हुई।")
        item = _shraddha_item()
        item["source"] = "Patrika"
        item["article_text"] = body
        for fn in (write_script_deterministic, deterministic_script):
            out = fn(item, "bollywood")
            self.assertIsNotNone(out, f"{fn.__name__} returned None")
            for name in ("Patrika", "पत्रिका", "AajTak", "आजतक",
                         "Dainik Bhaskar"):
                self.assertNotIn(name, out["script"],
                                 f"{fn.__name__} leaked {name!r}")
            self.assertNotIn("छपी है", out["script"])
            self.assertEqual(validate_script(out["script"], item), [])

    def test_strip_source_mentions_drops_attribution_sentence(self):
        text = ("हुक लाइन...\n"
                "यह खबर Dainik Bhaskar पर 8 दिसंबर 2026 को छपी है। "
                "फिल्म 4 दिसंबर 2026 को रिलीज हुई है।\n"
                "आउट्रो लाइन फॉलो करें।")
        cleaned = strip_source_mentions(text, ["Dainik Bhaskar"])
        self.assertNotIn("Dainik Bhaskar", cleaned)
        self.assertNotIn("छपी है", cleaned)
        self.assertIn("फिल्म 4 दिसंबर 2026 को रिलीज हुई है।", cleaned)
        # Hook (first line) and outro (last line) survive.
        self.assertIn("हुक लाइन...", cleaned)
        self.assertIn("आउट्रो लाइन फॉलो करें।", cleaned)

    def test_validator_flags_source_name(self):
        item = _shraddha_item()
        bad = ("हुक...\nयह खबर Dainik Bhaskar पर छपी है। " +
               "फिल्म की कहानी। " * 20 + "\nकमेंट करें, फॉलो करें।")
        issues = validate_script(bad, item)
        self.assertTrue(any("Dainik Bhaskar" in i for i in issues),
                        f"source name not flagged: {issues}")


class TestVideoDurationRule(unittest.TestCase):
    """(c) Video duration = narration audio duration + tail."""

    def test_compute_video_duration_adds_tail(self):
        # The exact old failure: 86.4s of narration must yield 87.9s
        # of video, not 85.3s.
        self.assertAlmostEqual(compute_video_duration(86.4),
                               86.4 + TAIL_SECONDS)
        self.assertAlmostEqual(compute_video_duration(0), TAIL_SECONDS)
        self.assertAlmostEqual(compute_video_duration(60.0, tail=2.0),
                               62.0)

    def test_check_durations_requires_audio_plus_tail(self):
        self.assertTrue(check_durations(87.9, 86.4))   # audio + 1.5s
        self.assertTrue(check_durations(87.4, 86.4))   # audio + 1.0s
        self.assertFalse(check_durations(85.3, 86.4))  # the old cut
        self.assertFalse(check_durations(87.0, 86.4))  # 0.6s tail: no

    def test_make_video_no_longer_uses_shortest(self):
        # `-shortest` truncated the output to the shorter video stream.
        # (The flag is still named in comments explaining the removal;
        # check the ffmpeg argument literal, not the prose.)
        import make_video
        src = open(make_video.__file__, encoding="utf-8").read()
        self.assertNotIn('"-shortest"', src)
        self.assertIn("verify_video_duration", src)
        self.assertIn("compute_video_duration", src)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "ffmpeg/ffprobe needed to measure real files")
    def test_verify_video_duration_with_real_files(self):
        # A 5s video + 3s narration passes; a 2s video + 3s narration
        # fails loudly instead of shipping a cut video.
        with tempfile.TemporaryDirectory() as tmp:
            video_ok = os.path.join(tmp, "ok.mp4")
            video_cut = os.path.join(tmp, "cut.mp4")
            audio = os.path.join(tmp, "narr.mp3")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                            "-i", "color=c=black:s=1080x1920:d=5",
                            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                            "-t", "5", "-shortest", video_ok],
                           check=True)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                            "-i", "color=c=black:s=1080x1920:d=2",
                            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                            "-t", "2", "-shortest", video_cut],
                           check=True)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                            "-i", "anullsrc=r=44100:cl=mono", "-t", "3",
                            audio], check=True)
            vd, ad = verify_video_duration(video_ok, audio)
            self.assertAlmostEqual(vd, 5.0, places=1)
            self.assertAlmostEqual(ad, 3.0, places=1)
            with self.assertRaises(RuntimeError):
                verify_video_duration(video_cut, audio)


class TestQuoteArtifacts(unittest.TestCase):
    """(d) Script text has no '' / "" double-quote artifacts."""

    def test_clean_quote_artifacts(self):
        self.assertEqual(
            clean_quote_artifacts(
                "बोलीं, ''आपको इस अवतार में मिल गई हूं मैं।''"),
            "बोलीं, आपको इस अवतार में मिल गई हूं मैं।")
        self.assertEqual(
            clean_quote_artifacts('उन्होंने कहा, ""यह फिल्म खास है।""'),
            "उन्होंने कहा, यह फिल्म खास है।")
        # Single quotes are real punctuation and must stay.
        self.assertEqual(
            clean_quote_artifacts("फिल्म 'ईठा' 4 दिसंबर को रिलीज हुई।"),
            "फिल्म 'ईठा' 4 दिसंबर को रिलीज हुई।")

    def test_shraddha_script_has_no_quote_artifacts(self):
        out = write_script_deterministic(_shraddha_item(), "bollywood")
        self.assertIsNotNone(out)
        for junk in ("''", '""', "''", '""'):
            self.assertNotIn(junk, out["script"])
        # The quote itself survives, clean: TTS speaks it, captions
        # show it, without the doubled quotes.
        self.assertIn("आपको इस अवतार में मिल गई हूं मैं", out["script"])
        self.assertEqual(validate_script(out["script"],
                                         _shraddha_item()), [])


if __name__ == "__main__":
    unittest.main()
