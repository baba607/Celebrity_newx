#!/usr/bin/env python3
"""Publisher error reporting + new-style encoding guard.

Run #11 (Dec 10) failed Facebook and Instagram with BARE 400s — the
log had no error body, so nobody could tell why. Two regressions are
locked in here:

1. Publishers must include the Graph API error body in the raised
   error (type stays HTTPError with .response, so the IG retry-on-400
   logic keeps working).
2. The new-style builder must force TV-range yuv420p + stereo: a
   yuvj420p/mono file (JPEG photo full range leaking through the
   filter graph) is what Meta rejected. The old make_video.py
   pipeline already outputs yuv420p + stereo — match it.
No network, no keys.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import publish_fb  # noqa: E402
import publish_ig  # noqa: E402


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
                f"{self.status_code} Client Error", response=self)


BODY = {"error": {"message": "Invalid video format",
                  "type": "OAuthException", "code": 100,
                  "error_subcode": 12345}}


class TestPublisherErrorBody(unittest.TestCase):
    def test_facebook_400_includes_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = os.path.join(tmp, "v.mp4")
            with open(video, "wb") as f:
                f.write(b"fake")
            with mock.patch.dict(os.environ,
                                 {"FB_PAGE_ID": "1473",
                                  "FB_PAGE_ACCESS_TOKEN": "tok"}), \
                    mock.patch.object(publish_fb.requests, "post",
                                      return_value=_FakeResp(BODY, 400)):
                with self.assertRaises(requests.exceptions.HTTPError) as cm:
                    publish_fb.publish(video, {"title": "t",
                                               "description": "d"})
        self.assertIn("Invalid video format", str(cm.exception))
        self.assertIn("12345", str(cm.exception))
        # .response preserved so callers can still inspect status.
        self.assertEqual(cm.exception.response.status_code, 400)

    def test_instagram_container_400_includes_body_and_stays_http_error(
            self):
        with mock.patch.dict(os.environ,
                             {"IG_USER_ID": "17841",
                              "FB_PAGE_ACCESS_TOKEN": "tok"}), \
                mock.patch.object(publish_ig, "temporary_public_url",
                                  return_value=("https://example.com/v.mp4",
                                                999)), \
                mock.patch.object(publish_ig, "delete_release",
                                  return_value=None), \
                mock.patch.object(publish_ig.requests, "post",
                                  return_value=_FakeResp(BODY, 400)):
            with self.assertRaises(requests.exceptions.HTTPError) as cm:
                publish_ig.publish("output/video_1100.mp4",
                                   {"title": "x", "caption": "c"})
        self.assertIn("Invalid video format", str(cm.exception))
        self.assertEqual(cm.exception.response.status_code, 400)


class TestNewstyleEncodingGuard(unittest.TestCase):
    def test_builder_forces_tv_range_yuv420p_and_stereo(self):
        # The ffmpeg command now lives in the shared builder
        # scripts/newstyle_video.py (newstyle_sample.py is a thin
        # wrapper over it) — the guard follows the command.
        with open(os.path.join(ROOT, "scripts", "newstyle_video.py"),
                  encoding="utf-8") as f:
            src = f.read()
        # Full-range JPEG photos leak yuvj420p through the filter graph;
        # the range must be converted to TV range at the end of it.
        self.assertIn("in_range=pc:out_range=tv", src)
        self.assertIn("format=yuv420p", src)
        # Meta-compatible audio: stereo, like the old pipeline.
        self.assertIn('"-ac", "2"', src)
        # Builder must fail loudly if the output is not yuv420p/stereo.
        self.assertIn("pix_fmt is not yuv420p", src)
        self.assertIn("audio is not stereo", src)

    def test_sample_is_a_thin_wrapper_over_shared_builder(self):
        with open(os.path.join(ROOT, "scripts", "newstyle_sample.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("build_newstyle_video", src)
        self.assertIn("from newstyle_video import", src)


if __name__ == "__main__":
    unittest.main()
