"""Chat tools built on the engine: take back and resend, copy a chat from any
answer, compact a long chat, a model per chat, built-in web search, export
every chat, metrics. Against the fake engine (no model, no database).

Run: python3 -m unittest tests.test_chat_power -v
"""

import io
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ChatPower(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "dashboard/tools/fake_engine.py"), "--port", str(port), "--word-delay", "0"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        cls.url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(f"{cls.url}/global/health", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.saved = (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META,
                     mav_api.JOBS_FILE, mav_api.DEFAULT_MODEL, mav_api.MEMORY)
        mav_api.OPENCODE_URL = cls.url
        mav_api.ENGINE_EVENTS = mav_api.EngineEvents(cls.url)
        mav_api.SESSIONS_META = cls.tmp / "dash_sessions.json"
        mav_api.JOBS_FILE = cls.tmp / "jobs.json"
        mav_api.DEFAULT_MODEL = "fake/fake-1"
        mav_api.MEMORY = None
        mav_api._agents_cache.update(at=0.0, names=set(), list=[])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META,
         mav_api.JOBS_FILE, mav_api.DEFAULT_MODEL, mav_api.MEMORY) = cls.saved

    def chat(self, *prompts) -> str:
        sid = mav_api.create_session()["id"]
        for p in prompts:
            self.turn(sid, p)
        return sid

    def turn(self, sid, prompt):
        events = [mav_api._parse_sse(c) for c in mav_api.stream_answer(prompt, sid, "assistant")]
        self.assertEqual(events[-1][0], "done", events[-3:])
        return events[-1][1]["text"]

    def prompts_sent(self, fn):
        """Run fn and return the bodies sent to the engine's prompt_async."""
        sent, real = [], mav_api.mav_core.http_json

        def spy(url, method="GET", body=None, timeout=8):
            if url.endswith("/prompt_async"):
                sent.append(body)
            return real(url, method=method, body=body, timeout=timeout)

        with mock.patch.object(mav_api.mav_core, "http_json", side_effect=spy):
            fn()
        return sent

    def test_a_chat_gets_the_general_prompt_mavs_own_calls_do_not(self):
        general = mav_api.mav_chat.general_prompt()
        self.assertIn("before the first tool call", general)
        # A person's chat: the general prompt rides along as `system`.
        sid = mav_api.create_session()["id"]
        sent = self.prompts_sent(lambda: list(mav_api.stream_answer("find a ramen place", sid, "assistant")))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["system"], general)
        # Mav's own call (raw session): nothing added.
        raw = mav_api.http_json(f"{self.url}/session", method="POST", body={"title": "mav-internal"})["id"]
        sent = self.prompts_sent(lambda: list(mav_api.stream_answer("Write a title of 2 to 5 words", raw,
                                                                     "assistant", raw_session=True)))
        self.assertNotIn("system", sent[0])
        # An empty file turns it off.
        empty = Path(tempfile.mkdtemp()) / "none.md"
        empty.write_text("")
        with mock.patch.object(mav_api.mav_chat, "GENERAL_PROMPT_FILE", empty):
            sent = self.prompts_sent(lambda: list(mav_api.stream_answer("and now?", sid, "assistant")))
        self.assertNotIn("system", sent[0])

    def view(self, sid):
        info = mav_api.session_info(sid)
        return mav_api.session_messages(sid, revert_from=(info.get("revert") or {}).get("messageID", ""))

    def test_take_back_and_send_again(self):
        sid = self.chat("first question", "second question")
        msgs = self.view(sid)
        self.assertEqual([m["role"] for m in msgs], ["me", "mav", "me", "mav"])
        self.assertTrue(all(m["id"] for m in msgs))
        # Regenerate: the last question is taken back, with its answer...
        res = mav_api.revert_to(sid, mav_api.last_user_message(sid))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["text"], "second question")
        self.assertEqual([m["role"] for m in self.view(sid)], ["me", "mav"])
        # ...then sent again (here edited): the chat holds it once.
        self.turn(sid, "second question, better")
        msgs = self.view(sid)
        self.assertEqual([m["text"] for m in msgs if m["role"] == "me"],
                         ["first question", "second question, better"])

    def test_cannot_take_back_an_answer_or_a_stranger(self):
        sid = self.chat("hello")
        answer = next(m for m in self.view(sid) if m["role"] == "mav")
        self.assertFalse(mav_api.revert_to(sid, answer["id"])["ok"])
        self.assertFalse(mav_api.revert_to(sid, "nope")["ok"])

    def test_copy_a_chat_from_an_answer(self):
        sid = self.chat("one", "two")
        first_answer = self.view(sid)[1]["id"]
        res = mav_api.fork_session(sid, first_answer)
        self.assertTrue(res["ok"], res)
        copy = self.view(res["id"])
        self.assertEqual([m["role"] for m in copy], ["me", "mav"])
        self.assertTrue(res["title"].endswith("(copy)"))
        self.assertEqual(mav_api.session_meta(res["id"])["user"], 0)
        self.assertIn(res["id"], [s["id"] for s in mav_api.list_sessions()])
        whole = mav_api.fork_session(sid)
        self.assertEqual(len(self.view(whole["id"])), 4)

    def test_compact_shows_a_note_not_the_summary(self):
        sid = self.chat("a long chat")
        self.assertTrue(mav_api.compact_session(sid)["ok"])
        msgs = self.view(sid)
        self.assertEqual(msgs[-1]["role"], "note")
        self.assertNotIn("Summary of the chat.", json.dumps(msgs))
        # The next answer is not mixed with the summary either.
        text = self.turn(sid, "and now?")
        self.assertNotIn("Summary of the chat.", text)

    def test_model_override_reaches_the_engine(self):
        sid = mav_api.create_session()["id"]
        self.assertFalse(mav_api.set_session_model(sid, "no-slash")["ok"])
        self.assertTrue(mav_api.set_session_model(sid, "fake/fake-mini")["ok"])
        self.assertEqual(mav_api._model_body(ref="fake/fake-mini")["model"]["modelID"], "fake-mini")
        self.turn(sid, "which model?")
        self.assertEqual(next(s for s in mav_api.list_sessions() if s["id"] == sid)["model"], "fake/fake-mini")

    def test_model_choices_come_from_the_configured_provider(self):
        with mock.patch.object(mav_api.mav_engine, "provider_current",
                               return_value={"provider": "fake", "ref": "fake/fake-1"}):
            res = mav_api.mav_engine.model_choices(force=True)
        self.assertEqual(res["default"], "fake/fake-1")
        self.assertEqual([m["ref"] for m in res["models"]][:1], ["fake/fake-1"])
        self.assertIn("fake/fake-mini", [m["ref"] for m in res["models"]])

    def test_export_every_chat(self):
        self.chat("export me")
        buf = io.BytesIO()
        n = mav_api.export_all(buf)
        self.assertGreaterEqual(n, 1)
        with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
            names = z.namelist()
            self.assertTrue(all(x.startswith("mav-chats/") and x.endswith(".md") for x in names))
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(any("export me" in z.read(x).decode() for x in names))

    def test_metrics(self):
        text = mav_api.mav_engine.metrics_text()
        self.assertIn("mav_engine_up 1", text)
        self.assertIn("# TYPE mav_answers_running gauge", text)


class WebSearchSwitch(unittest.TestCase):
    def test_on_and_off(self):
        env = Path(tempfile.mkdtemp()) / "server.env"
        env.write_text("ANTHROPIC_API_KEY=k\n")
        eng = mav_api.mav_engine
        with mock.patch.object(eng.mav_core, "ENV_SERVER", env), \
             mock.patch.object(eng, "restart_engine", return_value={"ok": True}) as restart:
            self.assertFalse(eng.websearch_state()["enabled"])
            self.assertTrue(eng.websearch_set(True)["enabled"])
            self.assertIn("OPENCODE_ENABLE_EXA=1", env.read_text())
            self.assertFalse(eng.websearch_set(False)["enabled"])
            self.assertNotIn("OPENCODE_ENABLE_EXA", env.read_text())
            self.assertIn("ANTHROPIC_API_KEY=k", env.read_text())
            self.assertEqual(restart.call_count, 2)
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
