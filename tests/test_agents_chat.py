"""Claude Code and Codex in Mav itself: the /api/agents/cli routes, a chat
answered by one of them, and a routine given to one.

The real web app, the real runner, a pretend engine and pretend CLIs.
Needs bubblewrap, git and the cryptography package (CI has them).

Run: python3 -m unittest tests.test_agents_chat -v
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server"), str(Path(__file__).resolve().parent)]

import agents_support  # noqa: E402
import occli  # noqa: E402
from agents_support import PAT, GitHub, Runner  # noqa: E402
from e2e_support import Stack  # noqa: E402
from test_family import ALICE_PW, OWNER_PW, Client  # noqa: E402

READY = agents_support.sandbox_works()


def events(body) -> list[tuple[str, dict]]:
    text = body.decode() if isinstance(body, bytes) else str(body)
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in text.split("\n\n") if b.startswith("event: ")]


@unittest.skipUnless(READY, "needs bubblewrap, git and cryptography")
class AgentsChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.git_dir = tempfile.TemporaryDirectory()
        cls.gh = GitHub(Path(cls.git_dir.name))
        cls.runner = Runner(cls.gh.url)
        cls.stack = Stack(engine_args=("--word-delay", "0"), env={
            "MAV_AUTH": "on", "MAV_RUNNER_URL": cls.runner.url, "MAV_RUNNER_TOKEN": agents_support.TOKEN}).__enter__()
        cls.owner = Client(cls.stack)
        assert cls.owner.post("/api/auth/setup", {"password": OWNER_PW})[0] == 200
        res = cls.owner.post("/api/family/add", {"name": "Alice", "password": ALICE_PW})[1]
        cls.alice_id, cls.alice = res["member"]["id"], Client(cls.stack)
        assert cls.alice.post("/api/auth/login", {"name": "Alice", "password": ALICE_PW})[0] == 200
        flow = cls.owner.post("/api/agents/cli/claude/connect/start", {})[1]
        res = cls.owner.post("/api/agents/cli/claude/connect/complete", {"flow_id": flow["flow_id"], "code": "good-code#abc"})
        assert res[1]["status"] == "connected", res
        cls.owner_id = "0"

    @classmethod
    def tearDownClass(cls):
        cls.stack.__exit__(None, None, None)
        cls.runner.close()
        cls.gh.close()
        cls.git_dir.cleanup()

    def chat(self, agent="claude-code", who=None):
        return (who or self.owner).post("/api/session/new", {"agent": agent})[1]["id"]

    def say(self, sid, prompt, who=None, **more):
        who = who or self.owner
        st, res = who.post("/api/run/start", {"session": sid, "prompt": prompt, **more})
        self.assertEqual(st, 200, res)
        return events(who.get(f"/api/stream?session={sid}&from=0")[1])

    def messages(self, sid):
        return self.owner.get(f"/api/session?id={sid}")[1]["messages"]

    # -- routes ---------------------------------------------------------
    def test_who_may_do_what(self):
        st, res = self.owner.get("/api/agents/cli")
        self.assertEqual((st, res["available"], res["owner"]), (200, True, True))
        self.assertEqual(self.alice.get("/api/agents/cli")[1]["owner"], False)
        self.assertEqual(self.alice.get("/api/agents/cli/agents-md")[0], 200)
        for path, body in (("agents-md", {"text": "mine"}), ("claude/install", {}), ("config", {"global": {"gitlab_url": "https://evil.example"}})):
            self.assertEqual(self.alice.post(f"/api/agents/cli/{path}", body)[0], 403, path)
        self.assertEqual(Client(self.stack).get("/api/agents/cli")[0], 401)
        self.assertEqual(self.owner.get("/api/agents/cli/account/forget")[0], 404)  # only what is listed goes through
        self.assertEqual(self.owner.post("/api/agents/cli/account/forget", {})[0], 404)
        self.assertNotIn("SECRET", json.dumps(res))

    def test_a_helper_only_for_whoever_signed_in(self):
        mine = self.owner.get("/api/agents")[1]
        self.assertIn("claude-code", mine["agents"])
        self.assertNotIn("codex", mine["agents"])
        self.assertEqual(mine["details"]["claude-code"]["models"][0]["id"], "default")
        self.assertNotIn("claude-code", self.alice.get("/api/agents")[1]["agents"])
        res = self.say(self.chat(who=self.alice), "SAY: hi", who=self.alice)
        self.assertEqual((res[-1][0], res[-1][1]["cli"]["kind"]), ("error", "auth"))

    def test_runs_from_the_screen(self):
        st, res = self.owner.post("/api/agents/cli/runs/start", {"provider": "claude", "prompt": "SAY: from the screen"})
        self.assertEqual(st, 200, res)
        got = events(self.owner.get(f"/api/agents/cli/runs/{res['id']}/stream")[1])
        self.assertEqual("".join(d["delta"] for e, d in got if e == "delta"), "from the screen")
        self.assertEqual(self.alice.get(f"/api/agents/cli/runs/{res['id']}/stream")[0], 404)
        self.assertEqual(self.owner.get("/api/agents/cli/runs?limit=1")[1]["runs"][0]["source"], "app")
        self.assertIn("mav_agent_runs_total", str(self.owner.get("/api/metrics")[1]))

    # -- the chat -------------------------------------------------------
    def test_a_conversation(self):
        sid = self.chat()
        got = self.say(sid, "SAY: First answer\nBASH: echo step")
        kinds = [e for e, _ in got]
        self.assertEqual((kinds[0], kinds[-1]), ("start", "done"))
        self.assertIn("metrics", kinds)
        self.assertEqual([d["name"] for e, d in got if e == "tool"], ["bash", "bash"])
        done = got[-1][1]
        msgs = self.messages(sid)
        self.assertEqual([(m["role"], m["id"]) for m in msgs], [("me", done["user_id"]), ("mav", done["id"])])
        self.assertEqual((msgs[1]["text"], msgs[1]["agent"], msgs[1]["tools"][0]["output"]), ("First answer", "claude-code", "step"))
        # The next message goes on in the agent's own conversation.
        self.assertIn("--resume", self.say(sid, "ARGS:")[-1][1]["text"])
        # Mav answers next: it is told what the agent said.
        self.say(sid, "and now you", agent="assistant")
        raw = json.loads((self.stack.tmp / "cli_turns" / f"{sid}.json").read_text())
        self.assertEqual(len(raw), 2)
        roles = [(m["role"], m.get("agent")) for m in self.messages(sid)]
        self.assertEqual(roles[:4], [("me", None), ("mav", "claude-code")] * 2)
        self.assertEqual(roles[4][0], "me")
        # And the agent is told what Mav said since.
        said = self.say(sid, "BASH: true", agent="claude-code")
        self.assertEqual(said[-1][0], "done")
        listed = next(s for s in self.owner.get("/api/sessions")[1]["sessions"] if s["id"] == sid)
        self.assertEqual((listed["title"], listed["agent"]), ("SAY: First answer BASH: echo step", "claude-code"))
        self.assertIn("First answer", str(self.owner.get(f"/api/session/export?id={sid}")[1]))

    def test_model_and_repository_of_a_chat(self):
        sid = self.chat()
        self.assertEqual(self.owner.post("/api/session/model", {"id": sid, "model": "claude-code/opus"})[0], 200)
        self.assertIn('"--model", "opus"', self.say(sid, "ARGS:")[-1][1]["text"])
        self.assertEqual(self.owner.get(f"/api/session?id={sid}")[1]["cli_model"], {"claude-code": "opus"})
        self.assertEqual(self.owner.post("/api/session/model", {"id": sid, "model": "", "workspace": "../x"})[0], 400)
        c = self.owner.post("/api/agents/cli/integrations/github/connect/start", {"mode": "pat", "token": PAT})
        self.assertEqual(c[0], 200, c)
        self.assertEqual(self.owner.post("/api/session/model", {"id": sid, "workspace": "github:sam/app"})[0], 200)
        got = self.say(sid, "BASH: cat hello.txt")
        self.assertEqual(next(d["output"] for e, d in got if e == "tool" and d["status"] == "completed"), "hello")
        work = next(d for e, d in got if e == "agent" and d["kind"] == "workspace")
        self.assertTrue(work["branch"].startswith("agent/"))
        self.assertEqual(self.messages(sid)[-1]["work"]["repo"], "sam/app")

    def test_stop(self):
        sid = self.chat()
        self.owner.post("/api/run/start", {"session": sid, "prompt": "SAY: begin\nSLEEP: 60"})
        time.sleep(1.2)
        self.assertEqual([m["role"] for m in self.messages(sid)], ["me"])  # the question is kept, the answer is live
        self.assertEqual(self.owner.post("/api/run/stop", {"id": sid})[0], 200)
        got = events(self.owner.get(f"/api/stream?session={sid}&from=0")[1])
        self.assertEqual((got[-1][0], got[-1][1]["interrupted"], got[-1][1]["text"]), ("done", True, "begin"))
        self.assertEqual(self.owner.get("/api/agents/cli/runs?limit=1")[1]["runs"][0]["status"], "cancelled")

    def test_an_error_says_what_it_is_about(self):
        sid = self.chat()
        got = self.say(sid, "FAIL: You've hit your usage limit · resets 3pm")
        self.assertEqual((got[-1][0], got[-1][1]["cli"]["kind"]), ("error", "quota"))
        self.assertIn("usage limit", self.messages(sid)[-1]["text"])

    def test_edit_and_copy(self):
        sid = self.chat()
        self.say(sid, "SAY: one")
        two = self.say(sid, "SAY: two")[-1][1]
        self.say(sid, "tell me something", agent="assistant")
        three = self.say(sid, "SAY: three", agent="claude-code")[-1][1]
        self.assertEqual(len(self.messages(sid)), 8)
        copy = self.owner.post("/api/session/fork", {"id": sid, "message": two["id"]})[1]
        self.assertEqual([m["text"] for m in self.messages(copy["id"])], ["SAY: one", "one", "SAY: two", "two"])
        res = self.owner.post("/api/session/revert", {"id": sid})[1]  # the last question
        self.assertEqual(res["text"], "SAY: three")
        self.assertNotIn(three["id"], [m["id"] for m in self.messages(sid)])
        self.assertEqual(len(self.messages(sid)), 6)
        self.assertNotIn("--resume", self.say(sid, "ARGS:")[-1][1]["text"])
        res = self.owner.post("/api/session/revert", {"id": sid, "message": two["user_id"]})[1]
        self.assertEqual(res["text"], "SAY: two")
        self.assertEqual([m["text"] for m in self.messages(sid)], ["SAY: one", "one"])
        self.assertEqual(self.owner.post("/api/session/delete", {"id": sid})[0], 200)
        self.assertFalse((self.stack.tmp / "cli_turns" / f"{sid}.json").exists())

    def test_a_file(self):
        sid = self.chat()
        up = self.owner.post("/api/upload", {"name": "note.txt", "data": "aGVsbG8gZmlsZQ==", "mime": "text/plain"})[1]
        got = self.say(sid, "BASH: cat /run/mav/attachments/*", files=[{"url": up["url"], "mime": up["mime"], "filename": "note.txt"}])
        self.assertEqual(next(d["output"] for e, d in got if e == "tool" and d["status"] == "completed"), "hello file")
        got = self.say(sid, "BASH: true", files=[{"url": "file:///etc/hostname", "filename": "x"}])
        self.assertIn("not a file of this chat", got[-1][1]["message"])

    def test_a_turn_left_open_is_settled(self):
        """The web app was restarted while an agent worked: its answer is
        fetched from the runner when the chat is opened again."""
        sid = self.chat()
        run = self.runner.run("SAY: finished meanwhile", user=self.owner_id)
        occli.begin_turn(self.stack.tmp, sid, "claude-code", "a question", run["id"])
        self.assertEqual([m["text"] for m in self.messages(sid)], ["a question", "finished meanwhile"])

    def test_a_routine(self):
        sid = self.chat()
        keep = {k: os.environ.get(k) for k in ("MAV_RUNNER_URL", "MAV_RUNNER_TOKEN")}
        os.environ.update(MAV_RUNNER_URL=self.runner.url, MAV_RUNNER_TOKEN=agents_support.TOKEN)
        try:
            res = occli.run_task(self.stack.tmp, sid, "claude-code", "SAY: the report", int(self.owner_id), context="Some context")
            self.assertEqual(res["text"], "the report")
            self.assertEqual([m["text"] for m in self.messages(sid)], ["SAY: the report", "the report"])
            bad = occli.run_task(self.stack.tmp, sid, "codex", "SAY: x", int(self.owner_id))
            self.assertEqual(bad["kind"], "auth")
        finally:
            for k, v in keep.items():
                os.environ.pop(k) if v is None else os.environ.update({k: v})

    def test_a_routine_run_now(self):
        job = {"name": "Tidy", "prompt": "SAY: tidied", "time": "08:00", "agent": "claude-code"}
        self.assertEqual(self.owner.post("/api/job/save", job)[0], 200)
        res = self.owner.post("/api/job/run", {"name": "Tidy"})[1]
        self.assertTrue(res["ok"], res)
        sid = next(s["id"] for s in self.owner.get("/api/sessions")[1]["sessions"] if "Tidy" in s["title"])
        self.assertEqual(events(self.owner.get(f"/api/stream?session={sid}&from=0")[1])[-1][1]["text"], "tidied")

    def test_a_removed_member_leaves_nothing(self):
        res = self.owner.post("/api/family/add", {"name": "Bob", "password": "bob-password-1"})[1]
        bob = Client(self.stack)
        bob.post("/api/auth/login", {"name": "Bob", "password": "bob-password-1"})
        flow = bob.post("/api/agents/cli/claude/connect/start", {})[1]
        bob.post("/api/agents/cli/claude/connect/complete", {"flow_id": flow["flow_id"], "code": "good-code#abc"})
        folder = self.runner.dir / "users" / str(res["member"]["id"])
        self.assertTrue(folder.exists())
        self.assertEqual(self.owner.post("/api/family/remove", {"id": res["member"]["id"]})[0], 200)
        self.assertFalse(folder.exists())


class TurnsTest(unittest.TestCase):
    @unittest.skipUnless(os.geteuid() == 0, "needs root")
    def test_the_worker_can_open_what_the_web_app_wrote(self):
        """With the installer the web app runs as root, the worker does not."""
        with tempfile.TemporaryDirectory() as tmp:
            os.chown(tmp, 1234, 1234)
            occli.begin_turn(tmp, "ses_1", "codex", "hi", "")
            for p in [Path(tmp) / "cli_turns", *(Path(tmp) / "cli_turns").iterdir()]:
                self.assertEqual(p.stat().st_uid, 1234, p)
            self.assertEqual((Path(tmp) / "cli_turns" / "ses_1.json").stat().st_mode & 0o777, 0o600)


class WithoutRunnerTest(unittest.TestCase):
    def test_mav_works_the_same(self):
        with Stack(engine_args=("--word-delay", "0"), env={"MAV_AUTH": "off", "MAV_RUNNER_TOKEN": ""}) as stack:
            c = Client(stack)
            self.assertEqual(c.get("/api/agents/cli")[1]["reason"], "not_set_up")
            self.assertEqual(c.get("/api/agents/cli/runs")[0], 503)
            self.assertNotIn("claude-code", c.get("/api/agents")[1]["agents"])
            sid = c.post("/api/session/new", {"agent": "claude-code"})[1]["id"]
            c.post("/api/run/start", {"session": sid, "prompt": "hi"})
            self.assertEqual(events(c.get(f"/api/stream?session={sid}&from=0")[1])[-1][1]["cli"]["kind"], "not_set_up")
            c.post("/api/run/start", {"session": sid, "prompt": "hi", "agent": "assistant"})
            self.assertEqual(events(c.get(f"/api/stream?session={sid}&from=0")[1])[-1][0], "done")
        with Stack(env={"MAV_AUTH": "off", "MAV_RUNNER_TOKEN": "x", "MAV_RUNNER_URL": "http://127.0.0.1:1"}) as stack:
            self.assertEqual(Client(stack).get("/api/agents/cli")[1]["reason"], "offline")


class SyncAgentsBaseTest(unittest.TestCase):
    """Mav's rules reach the runner as owner data: the runner refuses them
    from anyone else, so the startup sync was silently doing nothing."""

    def _sync(self, text):
        from unittest import mock
        import mav_agents

        calls = {}

        class FakeCli:
            @staticmethod
            def configured():
                return True

            @staticmethod
            def call(method, path, user, body=None, **kw):
                calls.update(method=method, path=path, user=user, body=body, kw=kw)
                return {}

        with mock.patch.object(mav_agents, "occli", FakeCli), \
             mock.patch.object(mav_agents.mav_engine, "read_agents", return_value={"text": text}):
            return mav_agents.sync_agents_base(0), calls

    def test_the_base_is_pushed_as_owner(self):
        ok, calls = self._sync("# Mav\n")
        self.assertTrue(ok)
        self.assertEqual(calls["method"], "PUT")
        self.assertEqual(calls["path"], "/agents-md/base")
        self.assertEqual(calls["body"], {"text": "# Mav\n"})
        self.assertTrue(calls["kw"].get("owner"))

    def test_nothing_is_pushed_without_rules(self):
        ok, calls = self._sync("")
        self.assertFalse(ok)
        self.assertEqual(calls, {})


if __name__ == "__main__":
    unittest.main()
