"""Dead tokens must not burn vault attempts (2026-12-20 run #45:
YT invalid_grant + FB OAuthException 190/460 + IG 400 on the same
token — three scheduled slots would quarantine a good video)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import run as run_mod  # noqa: E402

AUTH_RESULTS = {
    "youtube": "FAILED: ('invalid_grant: Token has been expired or "
               "revoked.', {'error': 'invalid_grant'})",
    "facebook": 'FAILED: 400 ... {"error":{"message":"Error validating '
                'access token: The session has been invalidated",'
                '"type":"OAuthException","code":190}}',
    "instagram": 'FAILED: 400 ... {"error":{"type":"OAuthException",'
                 '"code":190}}',
}
ALL = ["youtube", "facebook", "instagram"]


class AuthAttemptGuardTest(unittest.TestCase):
    def test_all_auth_failures_detected(self):
        self.assertTrue(run_mod._auth_only_failure(AUTH_RESULTS, ALL))

    def test_mixed_failure_counts(self):
        results = dict(AUTH_RESULTS, instagram="FAILED: 400 bad media")
        self.assertFalse(run_mod._auth_only_failure(results, ALL))

    def test_no_failure_is_not_auth(self):
        self.assertFalse(run_mod._auth_only_failure({}, []))

    def test_auth_failure_does_not_record_attempt(self):
        with mock.patch.object(run_mod, "record_failed_attempt") as rec:
            out = run_mod._record_attempt_unless_auth(
                {"topic_id": "yuvraj-6-sixes"}, AUTH_RESULTS, ALL)
        self.assertFalse(out)
        rec.assert_not_called()

    def test_real_failure_still_records_attempt(self):
        results = {"youtube": "FAILED: quota exceeded"}
        with mock.patch.object(run_mod, "record_failed_attempt",
                               return_value=True) as rec:
            out = run_mod._record_attempt_unless_auth(
                {"topic_id": "x"}, results, ["youtube"])
        self.assertTrue(out)
        rec.assert_called_once()


if __name__ == "__main__":
    unittest.main()
