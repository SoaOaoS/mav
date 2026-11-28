"""How Mav sets up the opencode engine: defaults for an assistant, the quick
background helper, the locked config edits and the launcher's switches.

Run: python3 -m unittest tests.test_engine_tuning -v
"""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402
import mav_fs  # noqa: E402

eng = mav_api.mav_engine


class EngineDefaults(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.cfg = self.dir / "opencode.json"
        (self.dir / "agent").mkdir()
        self.patches = [
            mock.patch.object(eng.mav_core, "_opencode_config_path", return_value=self.cfg),
            mock.patch.object(eng, "agents_dir", return_value=self.dir / "agent"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_with_the_assistant_the_coding_helpers_go(self):
        (self.dir / "agent" / "assistant.md").write_text("---\nmode: primary\n---\nhi\n")
        self.cfg.write_text(json.dumps({"model": "x/y", "agent": {"plan": {"disable": False}}}))
        self.assertTrue(eng.ensure_engine_defaults())
        cfg = json.loads(self.cfg.read_text())
        self.assertEqual(cfg["model"], "x/y")
        self.assertEqual(cfg["default_agent"], "assistant")
        self.assertEqual(cfg["share"], "disabled")
        self.assertFalse(cfg["autoupdate"])
        for name in ("build", "general", "explore"):
            self.assertTrue(cfg["agent"][name]["disable"], name)
        self.assertFalse(cfg["agent"]["plan"]["disable"])  # the person's choice stays
        self.assertEqual(self.cfg.stat().st_mode & 0o777, 0o600)
        self.assertFalse(eng.ensure_engine_defaults())  # once only

    def test_without_the_assistant_nothing_points_to_it(self):
        (self.dir / "agent" / "assistant.md").write_text("x")
        self.cfg.write_text("{}")
        eng.ensure_engine_defaults()
        (self.dir / "agent" / "assistant.md").unlink()
        self.assertTrue(eng.ensure_engine_defaults())
        cfg = json.loads(self.cfg.read_text())
        self.assertNotIn("default_agent", cfg)
        self.assertNotIn("agent", cfg)

    def test_an_unreadable_config_is_left_alone(self):
        self.cfg.write_text("{ not json")
        self.assertFalse(eng.ensure_engine_defaults())
        self.assertEqual(self.cfg.read_text(), "{ not json")

    def test_deleting_a_helper_reconsiders_the_defaults(self):
        (self.dir / "agent" / "assistant.md").write_text("x")
        self.cfg.write_text("{}")
        eng.ensure_engine_defaults()
        self.assertTrue(eng.delete_agent_file("assistant")["ok"])
        self.assertNotIn("default_agent", json.loads(self.cfg.read_text()))


class QuickHelper(unittest.TestCase):
    def test_shipped_hidden_and_without_tools(self):
        text = (ROOT / "agents" / "quick.md").read_text()
        meta = eng._parse_frontmatter(text)
        self.assertEqual(meta["mode"], "primary")  # never offered to the task tool
        self.assertEqual(meta["hidden"], "true")
        self.assertIn('"*": deny', text)

    def test_background_calls_use_it(self):
        sent = []

        def http_json(url, method="GET", body=None, timeout=8):
            if url.endswith("/session") and method == "POST":
                return {"id": "tmp"}
            if url.endswith("/message") and method == "POST":
                sent.append(body)
                return {"parts": [{"type": "text", "text": "A title"}]}
            return True

        with mock.patch.object(mav_api.mav_core, "http_json", side_effect=http_json), \
             mock.patch.object(eng, "valid_agents", return_value={"assistant", "quick"}), \
             mock.patch.object(mav_api.mav_store, "budget_blocked", return_value=False), \
             mock.patch.object(mav_api.mav_store, "record_usage"):
            self.assertEqual(mav_api.quick_completion("Summarise"), "A title")
        self.assertEqual(sent[0]["agent"], "quick")

    def test_not_offered_in_the_chat_picker(self):
        agents = [{"name": "assistant", "mode": "primary"}, {"name": "quick", "mode": "primary"}]
        with mock.patch.object(eng, "engine_agents", return_value=agents):
            self.assertNotIn("quick", eng.get_agents()["agents"])


class LockedEdits(unittest.TestCase):
    def test_nested_and_concurrent_edits_do_not_lose_changes(self):
        path = Path(tempfile.mkdtemp()) / "opencode.json"
        mav_fs.write_json(path, {"n": 0})

        def bump():
            for _ in range(25):
                with mav_fs.locked(path):
                    with mav_fs.locked(path):  # re-entrant in one thread
                        data = json.loads(path.read_text())
                        data["n"] += 1
                        mav_fs.write_json(path, data)

        threads = [threading.Thread(target=bump) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertEqual(json.loads(path.read_text())["n"], 100)


class Caches(unittest.TestCase):
    def test_health_is_shared_for_a_moment(self):
        calls = []
        eng._health_cache["at"] = 0.0
        with mock.patch.object(eng.mav_core, "http_json",
                               side_effect=lambda *a, **k: calls.append(1) or {"healthy": True}):
            for _ in range(5):
                self.assertTrue(eng.engine_health()["healthy"])
        self.assertEqual(len(calls), 1)
        eng._health_cache["at"] = 0.0


class Launcher(unittest.TestCase):
    def test_coding_features_are_off_and_can_be_overridden(self):
        text = (ROOT / "run-opencode.sh").read_text()
        for flag in ("OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_LSP_DOWNLOAD",
                     "OPENCODE_EXPERIMENTAL_DISABLE_FILEWATCHER", "OPENCODE_DISABLE_AUTOUPDATE"):
            self.assertIn(f'export {flag}="${{{flag}:-1}}"', text)


if __name__ == "__main__":
    unittest.main()
