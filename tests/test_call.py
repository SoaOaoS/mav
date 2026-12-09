"""A call with Mav: how each message came (the "via" tags), Mav's turns on
a call (its prompt, no slow tools, the fast model), and the helpers that
work in the background while it talks (mav_helpers.py), against the fake
engine.

Run: python3 -m unittest tests.test_call -v
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]
os.environ.setdefault("PG_DSN", "host=127.0.0.1 port=1 user=x dbname=x connect_timeout=1")

import mav_api  # noqa: E402
import mav_chat  # noqa: E402
import mav_core  # noqa: E402
import mav_helpers  # noqa: E402
import mav_stream  # noqa: E402


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(cond, timeout=15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


class Tags(unittest.TestCase):
    """The [via: …] tags and what each turn is told, without an engine."""

    def test_every_via_has_its_note_but_typed(self):
        notes = mav_chat.via_notes()
        for via in mav_chat.VIAS:
            if via != "typed":
                self.assertTrue(notes.get(via), via)
        self.assertEqual(mav_chat.via_prompt("typed"), "")
        self.assertIn("How this message reached you: share", mav_chat.via_prompt("share"))
        self.assertIn("another app", mav_chat.via_prompt("share"))

    def test_an_unknown_via_is_typed(self):
        self.assertEqual(mav_chat.via_of("telegram"), "typed")
        self.assertEqual(mav_chat.via_of(" Voice "), "voice")
        self.assertIsNone(mav_chat.via_part("typed"))
        self.assertEqual(mav_chat.via_part("dictation"),
                         {"type": "text", "text": "[via: dictation]", "synthetic": True})

    def test_a_reloaded_chat_knows_how_each_message_came(self):
        entries = [
            {"info": {"id": "u1", "role": "user", "time": {"created": 1}},
             "parts": [{"type": "text", "text": "[via: voice]", "synthetic": True},
                       {"type": "text", "text": "what's on tomorrow"}]},
            {"info": {"id": "a1", "role": "assistant", "time": {"created": 2}},
             "parts": [{"type": "text", "text": "Not much!"}]},
            {"info": {"id": "u2", "role": "user", "time": {"created": 3}},
             "parts": [{"type": "text", "text": "thanks"}]},
        ]
        msgs = mav_chat.session_messages("s", entries)
        self.assertEqual([(m["role"], m["text"], m.get("via")) for m in msgs],
                         [("me", "what's on tomorrow", "voice"), ("mav", "Not much!", None), ("me", "thanks", None)])

    def test_the_task_lines_of_an_answer(self):
        text = "Sure!\n[[task: find a ramen place near the station, open tonight]]\nAnd [[task:  a second\n one ]]"
        self.assertEqual(mav_helpers.tasks_in(text),
                         ["find a ramen place near the station, open tonight", "a second one"])
        self.assertEqual(mav_helpers.strip_tasks(text), "Sure!\n\nAnd")
        self.assertEqual(mav_helpers.tasks_in("no task here [[next: a | b]]"), [])

    def test_the_prompts_are_there(self):
        self.assertIn("START TALKING IMMEDIATELY", mav_chat.voice_prompt())
        self.assertIn("[[task:", mav_chat.call_helpers_prompt())
        self.assertIn("[helper report]", mav_chat.call_helpers_prompt())
        self.assertIn("helper, working in the background", mav_chat.helper_prompt())
        self.assertIn("[via:", mav_chat.general_prompt())

    def test_routes(self):
        self.assertIn("/api/helpers", mav_api.MEMBER_GET)
        self.assertEqual(mav_api.SESSION_GET["/api/helpers"], "session")
        for path in ("/api/voice/call", "/api/helpers/stop"):
            self.assertIn(path, mav_api.MEMBER_POST)
            self.assertEqual(mav_api.SESSION_POST[path], "session")


class OnTheEngine(unittest.TestCase):
    """Real answers through the fake engine: the parts and the system text
    each kind of message gets, then helpers from start to report."""

    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "dashboard/tools/fake_engine.py"), "--port", str(port), "--word-delay", "0"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(f"{cls.url}/global/health", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.saved = (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META,
                     mav_api.JOBS_FILE, mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR)
        mav_api.OPENCODE_URL = cls.url
        mav_api.ENGINE_EVENTS = mav_api.EngineEvents(cls.url)
        mav_api.SESSIONS_META = cls.tmp / "dash_sessions.json"
        mav_api.JOBS_FILE = cls.tmp / "jobs.json"
        mav_api.DEFAULT_MODEL = "fake/fake-1"
        mav_api.MEMORY = None
        mav_core.BOT_DIR = cls.tmp
        mav_api._agents_cache.update(at=0.0, names=set(), list=[])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META, mav_api.JOBS_FILE,
         mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR) = cls.saved

    def setUp(self):
        self.sent = []
        real = mav_core.http_json

        def spy(url, method="GET", body=None, timeout=8):
            if url.endswith("/prompt_async"):
                self.sent.append((url.split("/session/")[1].split("/")[0], body))
            return real(url, method=method, body=body, timeout=timeout)

        for p in (mock.patch.object(mav_core, "http_json", side_effect=spy),
                  mock.patch.object(mav_api.mav_store, "record_usage"),
                  mock.patch.object(mav_api.mav_store, "record_speed")):
            p.start()
            self.addCleanup(p.stop)
        mav_helpers.TASKS.clear()
        mav_helpers.CALLS.clear()

    def run_turn(self, prompt, sid=None, **kw):
        sid = sid or mav_api.create_session()["id"]
        run = mav_stream.start_run(prompt, sid, "assistant", **kw)
        run._thread.join(20)
        return sid, run

    def body_for(self, sid, n=-1):
        return [b for s, b in self.sent if s == sid][n]

    def test_a_typed_message_has_no_tag(self):
        sid, _ = self.run_turn("hello")
        body = self.body_for(sid)
        self.assertFalse(any("[via:" in p.get("text", "") for p in body["parts"]))
        self.assertNotIn("How this message reached you", body["system"])
        self.assertNotIn("tools", body)

    def test_a_dictated_message_says_so(self):
        sid, _ = self.run_turn("remind me to call mum", via="dictation")
        body = self.body_for(sid)
        self.assertEqual(body["parts"][0], {"type": "text", "text": "[via: dictation]", "synthetic": True})
        self.assertIn("How this message reached you: dictation", body["system"])
        self.assertNotIn("spoken conversation", body["system"])
        msgs = mav_chat.session_messages(sid)
        self.assertEqual((msgs[0]["text"], msgs[0]["via"]), ("remind me to call mum", "dictation"))

    def test_on_a_call_mav_talks_and_leaves_the_slow_tools(self):
        sid, run = self.run_turn("what's on tomorrow?", voice=True)
        body = self.body_for(sid)
        self.assertEqual(body["parts"][0]["text"], "[via: voice]")
        self.assertIn("This is a spoken conversation", body["system"])
        self.assertIn("helpers work, you keep talking", body["system"])
        self.assertFalse(body["tools"]["websearch"])
        self.assertFalse(body["tools"]["task"])
        self.assertIn("I'll keep it short", run.text)

    def test_without_helpers_mav_keeps_its_tools(self):
        with mock.patch.dict(os.environ, {"MAV_CALL_HELPERS": "0"}):
            sid, _ = self.run_turn("look up the weather", voice=True)
        body = self.body_for(sid)
        self.assertNotIn("tools", body)
        self.assertNotIn("helpers work", body["system"])
        self.assertEqual(mav_helpers.TASKS, {})

    def test_talked_over_mav_knows_what_it_was_saying(self):
        sid, _ = self.run_turn("no wait, Lyon", voice=True, cut="The train to Paris leaves at")
        texts = [p["text"] for p in self.body_for(sid)["parts"]]
        self.assertTrue(any(t.startswith("[interrupted]") and "The train to Paris" in t for t in texts), texts)

    def test_a_call_fast_model_when_routing_is_on(self):
        usage = mock.Mock()
        usage.routing.return_value = "auto"
        usage.small_model.return_value = "fake/fake-mini"
        with mock.patch.object(mav_core, "USAGE", usage):
            self.assertEqual(mav_stream.route_for("plan my whole week in detail please", [], [], spoken=True),
                             {"kind": "fast", "why": "a call", "model": "fake/fake-mini"})
            self.assertEqual(mav_stream.route_for("plan my whole week in detail please, step by step, with "
                                                  "budget and everything " * 10, [], [])["kind"], "main")

    def test_a_helper_works_then_mav_tells_the_report(self):
        with mock.patch.object(mav_helpers, "SELF_DELIVER", 0.3):
            sid, run = self.run_turn("look up a ramen place near the station", voice=True)
            self.assertIn("I'll look into it", run.text)
            done = [d for e, d in run.events if e == "done"][0]
            self.assertEqual(len(done["helpers"]), 1)
            h = done["helpers"][0]
            self.assertEqual(h["state"], "running")
            self.assertEqual(h["task"], "look up a ramen place near the station")
            # The helper works in a chat of its own, with its own brief and
            # what the call said so far; it is not in the chat list.
            child = h["session"]
            self.assertTrue(wait_for(lambda: mav_helpers.TASKS[h["id"]]["state"] == "done"))
            hbody = self.body_for(child, 0)
            self.assertIn("helper, working in the background", hbody["system"])
            self.assertNotIn("tools", hbody)
            self.assertTrue(any("<call-so-far>" in p.get("text", "") for p in hbody["parts"]))
            self.assertNotIn(child, [c["id"] for c in mav_chat.list_sessions()])
            self.assertIn(sid, [c["id"] for c in mav_chat.list_sessions()])
            self.assertIn("Ichiran", mav_helpers.TASKS[h["id"]]["report"])
            # No call open: Mav posts the report into the chat itself.
            self.assertTrue(wait_for(lambda: mav_helpers.TASKS[h["id"]]["delivered"]))
            self.assertTrue(wait_for(lambda: len(mav_chat.session_messages(sid)) >= 4))
        msgs = mav_chat.session_messages(sid)
        self.assertEqual(msgs[2]["via"], "task")
        self.assertTrue(msgs[2]["text"].startswith("[helper report] "))
        self.assertIn("Ichiran", msgs[2]["text"])
        self.assertEqual(msgs[3]["role"], "mav")
        # The chat remembers its helpers.
        kept = mav_helpers.helpers_of(sid)
        self.assertEqual([(k["id"], k["state"], k["delivered"]) for k in kept], [(h["id"], "done", True)])

    def test_on_a_call_the_app_takes_the_report_once(self):
        sid, run = self.run_turn("look up train times to Lyon", voice=True)
        mav_helpers.call(sid, "listening")
        h = [d for e, d in run.events if e == "done"][0]["helpers"][0]
        self.assertTrue(wait_for(lambda: mav_helpers.TASKS[h["id"]]["state"] == "done"))
        time.sleep(1.5)  # the call is open: Mav does not post it itself
        self.assertFalse(mav_helpers.TASKS[h["id"]]["delivered"])
        news = mav_helpers.call(sid, "listening")["helpers"]
        self.assertEqual(news[0]["state"], "done")
        self.assertIn("Ichiran", news[0]["report"])
        prompt = mav_helpers.claim(sid, h["id"])
        self.assertTrue(prompt.startswith("[helper report] "))
        self.assertIsNone(mav_helpers.claim(sid, h["id"]))  # once
        self.assertIsNone(mav_helpers.claim("another-chat", h["id"]))
        _, told = self.run_turn(prompt, sid=sid, voice=True, via="task")
        self.assertIn("The helper found three good options", told.text)
        self.assertIn("How this message reached you: task", self.body_for(sid)["system"])
        mav_helpers.hang_up(sid)
        self.assertFalse(mav_helpers.on_call(sid))

    def test_three_helpers_at_most_and_one_can_be_stopped(self):
        sid = mav_api.create_session()["id"]
        with mock.patch.object(mav_helpers, "start", side_effect=lambda p, t, a="": mav_helpers.TASKS.setdefault(
                t, {"id": t, "parent": p, "state": "running", "started": time.time()}) or {}):
            mav_helpers.from_answer(sid, "".join(f"[[task: job {i}]]" for i in range(5)))
        self.assertEqual(len(mav_helpers.TASKS), 3)
        mav_helpers.TASKS.clear()
        sid, run = self.run_turn("look up concerts this weekend", voice=True)
        h = [d for e, d in run.events if e == "done"][0]["helpers"][0]
        mav_helpers.TASKS[h["id"]]["state"] = "running"  # still working, as far as the call knows
        self.assertEqual(mav_helpers.stop(sid, h["id"]), {"ok": True, "state": "stopped"})
        self.assertFalse(mav_helpers.stop("another-chat", h["id"])["ok"])
        self.assertIsNone(mav_helpers.claim(sid, h["id"]))  # nothing to tell


if __name__ == "__main__":
    unittest.main()
