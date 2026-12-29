"""The limits of Claude Code and Codex: the windows the providers report, and
the tokens Mav's own runs spent, by day.

Run: python3 -m unittest tests.test_usage -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "runner")]

import ar_core  # noqa: E402
import ar_usage  # noqa: E402

USER = "7"


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = ar_core.ROOT
        ar_core.ROOT = Path(self.tmp.name)
        ar_core.ensure_layout()
        ar_core.init_db()
        ar_usage._cache.clear()

    def tearDown(self):
        ar_core.ROOT = self.saved
        self.tmp.cleanup()

    def signed_in(self, user: str = USER):
        """The sign-in files the two CLIs write, and their connection rows."""
        base = ar_core.ROOT / "users" / user
        (base / "claude" / ".claude").mkdir(parents=True, exist_ok=True)
        (base / "claude" / ".claude" / ".credentials.json").write_text(json.dumps(
            {"claudeAiOauth": {"accessToken": "tok", "subscriptionType": "pro"}}))
        (base / "codex" / ".codex").mkdir(parents=True, exist_ok=True)
        (base / "codex" / ".codex" / "auth.json").write_text(json.dumps(
            {"tokens": {"access_token": "tok", "account_id": "acct"}}))
        with ar_core.db() as c:
            for p in ar_core.PROVIDERS:
                c.execute("INSERT OR REPLACE INTO agent_connections (user_id, provider, status, changed_at, connected_at) "
                          "VALUES (?,?,'connected',1,1)", (user, p))

    def test_claude_windows(self):
        self.signed_in()
        reply = {"five_hour": {"utilization": 42.0, "resets_at": "2026-12-29T22:20:00+00:00"},
                 "seven_day": {"utilization": 7.0, "resets_at": "2027-01-02T00:00:00+00:00"},
                 "seven_day_opus": None}
        with mock.patch.object(ar_usage, "_get", return_value=reply):
            out = ar_usage.view(USER)["providers"]["claude"]
        self.assertEqual(out["status"], "ok")
        self.assertEqual([w["label"] for w in out["windows"]], ["5 hours", "Week"])
        self.assertEqual(out["windows"][0]["pct"], 42.0)
        self.assertIsInstance(out["windows"][0]["resets_at"], int)
        self.assertEqual(out["plan"], "pro")

    def test_codex_windows(self):
        self.signed_in()
        reply = {"plan_type": "plus", "rate_limit": {
            "primary_window": {"used_percent": 10, "limit_window_seconds": 18000, "reset_at": 1798585276},
            "secondary_window": {"used_percent": 3, "limit_window_seconds": 604800, "reset_at": 1799108111}}}
        with mock.patch.object(ar_usage, "_get", return_value=reply):
            out = ar_usage.view(USER)["providers"]["codex"]
        self.assertEqual(out["status"], "ok")
        self.assertEqual([w["label"] for w in out["windows"]], ["5 hours", "Week"])
        self.assertEqual(out["windows"][1]["pct"], 3.0)
        self.assertEqual(out["windows"][1]["resets_at"], 1799108111)
        self.assertEqual(out["plan"], "plus")

    def test_an_expired_sign_in_is_explained(self):
        self.signed_in()
        with mock.patch.object(ar_usage, "_get", side_effect=ar_usage.UsageError("The sign-in has expired.")):
            out = ar_usage.view(USER)["providers"]["claude"]
        self.assertEqual(out["status"], "error")
        self.assertIn("expired", out["error"])
        self.assertEqual(out["windows"], [])

    def test_not_connected(self):
        out = ar_usage.view("9")["providers"]
        self.assertFalse(out["claude"]["connected"])
        self.assertFalse(out["codex"]["connected"])

    def test_limits_are_cached(self):
        self.signed_in()
        calls = []

        def fake(url, headers, timeout=15):
            calls.append(url)
            return {"five_hour": {"utilization": 1, "resets_at": None},
                    "seven_day": {"utilization": 2, "resets_at": None},
                    "rate_limit": {"primary_window": {"used_percent": 1, "limit_window_seconds": 18000},
                                   "secondary_window": {"used_percent": 2, "limit_window_seconds": 604800}}}

        with mock.patch.object(ar_usage, "_get", side_effect=fake):
            ar_usage.view(USER)
            ar_usage.view(USER)
            self.assertEqual(len(calls), 2)  # one per provider, then the cache
            ar_usage.view(USER, refresh=True)
            self.assertEqual(len(calls), 4)

    def test_tokens_are_added_per_day(self):
        ar_usage.record(USER, "claude", {"input_tokens": 100, "output_tokens": 20,
                                         "cache_creation_input_tokens": 5, "cache_read_input_tokens": 7})
        ar_usage.record(USER, "claude", {"input_tokens": 10, "output_tokens": 1})
        ar_usage.record(USER, "codex", {"input_tokens": 50, "cached_input_tokens": 30, "output_tokens": 9})
        ar_usage.record(USER, "claude", {})  # nothing spent: not a run counted
        d = ar_usage.days(USER)
        self.assertEqual(len(d["days"]), 7)
        self.assertEqual(d["totals"]["claude"]["today"], 143)
        self.assertEqual(d["totals"]["claude"]["week"], 143)
        self.assertEqual(d["totals"]["codex"]["today"], 89)
        self.assertEqual(d["days"][-1]["claude_runs"], 2)
        self.assertEqual(d["days"][0]["claude"], 0)
        self.assertEqual(d["days"][0]["codex"], 0)

    def test_a_run_of_another_account_stays_its_own(self):
        ar_usage.record("7", "claude", {"output_tokens": 5})
        ar_usage.record("8", "claude", {"output_tokens": 9})
        self.assertEqual(ar_usage.days("7")["totals"]["claude"]["today"], 5)
        self.assertEqual(ar_usage.days("8")["totals"]["claude"]["today"], 9)

    def test_both_names_of_the_cache_counter(self):
        self.assertEqual(ar_usage.normalize({"cache_read_input_tokens": 4})["cache_read"], 4)
        self.assertEqual(ar_usage.normalize({"cached_input_tokens": 6})["cache_read"], 6)
        self.assertEqual(ar_usage.normalize({"output_tokens": "12"})["output"], 12)
        self.assertEqual(ar_usage.normalize({}), {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0})


if __name__ == "__main__":
    unittest.main()
