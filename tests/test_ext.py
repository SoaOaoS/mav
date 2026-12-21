"""The VS Code extension's server side (mav_ext): device tokens, remote
workspaces, inline edits, and how mav_api wires them (Bearer sign-in, owner
only, chats that run in a workspace's folder).

Run: python3 -m unittest tests.test_ext -v
"""
import base64
import http.client
import subprocess
import sys
import threading
import time
import urllib.request
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402
import mav_auth  # noqa: E402
import mav_core  # noqa: E402
import mav_ext  # noqa: E402
from mav_ext import ExtApi, sha256_hex  # noqa: E402


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class FakeEngine:
    def __init__(self):
        self.sessions = []
        self.prompts = []

    def create_session(self, title, agent, directory, model=""):
        self.sessions.append({"title": title, "agent": agent, "directory": directory})
        return f"ses_{len(self.sessions)}"

    def ask(self, prompt, agent, directory="", timeout=0):
        self.prompts.append((prompt, agent))
        return "async function load() {}"


class Clock:
    def __init__(self, t=1_766_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


WS = "0123456789abcdef"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.clock = Clock()
        self.engine = FakeEngine()
        self.api = ExtApi(self.dir, engine=self.engine, quota=10 * 1024 * 1024, clock=self.clock)
        self.token = self.api.tokens.issue("test")["token"]

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, method, path, body=None, params=None, token=None, cookie_ok=False):
        headers = {"Authorization": f"Bearer {token if token is not None else self.token}"}
        status, payload, ctype = self.api.handle(method, path, params or {}, body or {}, headers, "10.0.0.2", cookie_ok)
        return status, payload

    def sync(self, files: dict):
        entries = [{"path": p, "sha": sha256_hex(d), "size": len(d)} for p, d in files.items()]
        st, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "demo", "files": entries})
        self.assertEqual(st, 200, plan)
        up = [{"path": u["path"], "data": b64(files[u["path"]])} for u in plan["upload"]]
        st, res = self.call("POST", f"/api/ext/workspaces/{WS}/upload", {"plan": plan["plan"], "files": up})
        self.assertEqual(st, 200, res)
        return plan, res

    def work(self, rel):
        return self.dir / "ext-workspaces" / WS / "work" / rel


class TokenTests(Base):
    def test_issue_is_hashed_and_private(self):
        raw = (self.dir / "ext_tokens.json").read_text()
        self.assertNotIn(self.token.split("_", 2)[2], raw)
        mode = stat.S_IMODE(os.stat(self.dir / "ext_tokens.json").st_mode)
        self.assertEqual(mode, 0o600)
        self.assertRegex(self.token, mav_ext.TOKEN_RE)

    def test_whoami_and_list(self):
        st, me = self.call("GET", "/api/ext/whoami")
        self.assertEqual((st, me["owner"]), (200, True))
        st, lst = self.call("GET", "/api/ext/tokens")
        self.assertEqual(len(lst["tokens"]), 1)
        self.assertNotIn("hash", lst["tokens"][0])

    def test_issue_with_cookie(self):
        st, tok = self.call("POST", "/api/ext/token", {"name": "VS Code · laptop"}, token="", cookie_ok=True)
        self.assertEqual(st, 201)
        self.assertEqual(tok["name"], "VS Code · laptop")
        st, _ = self.call("GET", "/api/ext/whoami", token=tok["token"])
        self.assertEqual(st, 200)

    def test_revoke_then_401(self):
        tid = self.token.split("_")[1]
        st, _ = self.call("DELETE", "/api/ext/tokens", params={"id": tid})
        self.assertEqual(st, 200)
        st, body = self.call("GET", "/api/ext/whoami")
        self.assertEqual((st, body.get("auth")), (401, True))

    def test_wrong_secret_and_wrong_id(self):
        _, tid, secret = self.token.split("_", 2)
        for bad in (f"mavx_{tid}_{'x' * len(secret)}", f"mavx_deadbeef_{secret}", "mavx_nope", "", "Bearer"):
            st, _ = self.call("GET", "/api/ext/whoami", token=bad)
            self.assertEqual(st, 401, bad)

    def test_no_auth_no_access(self):
        st, _ = self.api.handle("GET", "/api/ext/whoami", {}, {}, {}, "", False)[:2]
        self.assertEqual(st, 401)

    def test_non_ext_path_refused(self):
        st, _ = self.call("GET", "/index.html")
        self.assertEqual(st, 404)

    def test_last_used_throttled(self):
        self.call("GET", "/api/ext/whoami")
        first = json.loads((self.dir / "ext_tokens.json").read_text())["tokens"][0]["last_used"]
        self.clock.t += 10
        self.call("GET", "/api/ext/whoami")
        again = json.loads((self.dir / "ext_tokens.json").read_text())["tokens"][0]["last_used"]
        self.assertEqual(first, again)
        self.clock.t += 120
        self.call("GET", "/api/ext/whoami")
        later = json.loads((self.dir / "ext_tokens.json").read_text())["tokens"][0]["last_used"]
        self.assertGreater(later, first)


class WorkspaceTests(Base):
    def test_plan_upload_diff_accept(self):
        plan, res = self.sync({"a.py": b"x = 1\n", "lib/b.txt": b"hello\n"})
        self.assertEqual(len(plan["upload"]), 2)
        self.assertEqual(res["uploaded"], 2)
        st, d = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        self.assertEqual(d["files"], [])
        # Mav edits work/
        self.work("a.py").write_text("x = 2\n")
        self.work("new.py").write_text("print('hi')\n")
        (self.work("lib/b.txt")).unlink()
        st, d = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        by = {f["path"]: f for f in d["files"]}
        self.assertEqual(by["a.py"]["status"], "modified")
        self.assertIn("--- a/a.py", by["a.py"]["patch"])
        self.assertIn("+x = 2", by["a.py"]["patch"])
        self.assertEqual(by["a.py"]["newText"], "x = 2\n")
        self.assertEqual(by["a.py"]["oldSha"], sha256_hex(b"x = 1\n"))
        self.assertEqual(by["new.py"]["status"], "added")
        self.assertIn("--- /dev/null", by["new.py"]["patch"])
        self.assertEqual(by["lib/b.txt"]["status"], "deleted")
        self.assertIsNone(by["lib/b.txt"]["newSha"])
        st, r = self.call("POST", f"/api/ext/workspaces/{WS}/accept", {"paths": ["a.py", "lib/b.txt"]})
        self.assertEqual(st, 200)
        st, d = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        self.assertEqual([f["path"] for f in d["files"]], ["new.py"])

    def test_second_sync_only_changed(self):
        self.sync({"a.py": b"1\n", "b.py": b"2\n"})
        plan, _ = self.sync({"a.py": b"1\n", "b.py": b"3\n"})
        self.assertEqual([u["path"] for u in plan["upload"]], ["b.py"])
        self.assertEqual(plan["unchanged"], 1)

    def test_deletions_applied_with_empty_upload(self):
        self.sync({"a.py": b"1\n", "b.py": b"2\n"})
        entries = [{"path": "a.py", "sha": sha256_hex(b"1\n"), "size": 2}]
        st, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "demo", "files": entries})
        self.assertEqual((plan["upload"], plan["delete"]), ([], ["b.py"]))
        st, _ = self.call("POST", f"/api/ext/workspaces/{WS}/upload", {"plan": plan["plan"], "files": []})
        self.assertEqual(st, 200)
        self.assertFalse(self.work("b.py").exists())

    def test_discard(self):
        self.sync({"a.py": b"x = 1\n"})
        self.work("a.py").write_text("broken\n")
        self.work("junk.py").write_text("junk\n")
        st, _ = self.call("POST", f"/api/ext/workspaces/{WS}/discard", {"all": True})
        self.assertEqual(st, 200)
        self.assertEqual(self.work("a.py").read_text(), "x = 1\n")
        self.assertFalse(self.work("junk.py").exists())

    def test_binary_and_large(self):
        self.sync({"img.bin": b"\x00\x01\x02", "big.txt": b"a\n"})
        self.work("img.bin").write_bytes(b"\x00\x09")
        self.work("big.txt").write_text("b\n" * (mav_ext.NEWTEXT_MAX_BYTES // 2 + 10))
        _, d = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        by = {f["path"]: f for f in d["files"]}
        self.assertTrue(by["img.bin"]["binary"])
        self.assertNotIn("patch", by["img.bin"])
        self.assertTrue(by["big.txt"]["tooLarge"])
        self.assertTrue(by["big.txt"]["truncated"])
        st, text = self.call("GET", f"/api/ext/workspaces/{WS}/file", params={"path": "big.txt", "rev": "work"})
        self.assertEqual(st, 200)
        self.assertTrue(text.startswith(b"b\n"))

    def test_path_traversal_refused(self):
        bad = ["../x", "/etc/passwd", "a/../../x", "a//b", "C:/x", "a\\b", "a\x00b", "./a", "x" * 300]
        entries = [{"path": p, "sha": "0" * 64, "size": 1} for p in bad]
        st, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": entries})
        self.assertEqual(st, 200)
        self.assertEqual(len(plan["rejected"]), len(bad))
        self.assertEqual(plan["upload"], [])
        st, _ = self.call("GET", f"/api/ext/workspaces/{WS}/file", params={"path": "../ext_tokens.json"})
        self.assertEqual(st, 400)
        st, _ = self.call("POST", f"/api/ext/workspaces/{WS}/accept", {"paths": ["../../ext_tokens.json"]})
        self.assertEqual(st, 400)

    def test_symlink_refused(self):
        self.sync({"a.py": b"1\n"})
        os.symlink(self.dir / "ext_tokens.json", self.work("leak"))
        st, _ = self.call("GET", f"/api/ext/workspaces/{WS}/file", params={"path": "leak"})
        self.assertEqual(st, 400)
        _, d = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        self.assertNotIn("leak", [f["path"] for f in d["files"]])

    def test_upload_not_in_plan_or_bad_sha(self):
        entries = [{"path": "a.py", "sha": sha256_hex(b"1"), "size": 1}]
        _, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": entries})
        st, body = self.call("POST", f"/api/ext/workspaces/{WS}/upload",
                             {"plan": plan["plan"], "files": [{"path": "other.py", "data": b64(b"1")}]})
        self.assertEqual(st, 400)
        st, body = self.call("POST", f"/api/ext/workspaces/{WS}/upload",
                             {"plan": plan["plan"], "files": [{"path": "a.py", "data": b64(b"2")}]})
        self.assertEqual((st, body["error"]), (400, "sha mismatch"))

    def test_plan_expired(self):
        entries = [{"path": "a.py", "sha": sha256_hex(b"1"), "size": 1}]
        _, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": entries})
        self.clock.t += mav_ext.PLAN_TTL_S + 1
        st, body = self.call("POST", f"/api/ext/workspaces/{WS}/upload",
                             {"plan": plan["plan"], "files": [{"path": "a.py", "data": b64(b"1")}]})
        self.assertEqual((st, body["code"]), (409, "plan_expired"))

    def test_quotas(self):
        too_big = [{"path": "a.bin", "sha": "0" * 64, "size": mav_ext.MAX_FILE_BYTES + 1}]
        _, plan = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": too_big})
        self.assertIn("too_large", plan["rejected"][0]["reason"])
        many = [{"path": f"f{i}", "sha": "0" * 64, "size": 1} for i in range(mav_ext.MAX_FILES + 1)]
        st, _ = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": many})
        self.assertEqual(st, 413)
        over = [{"path": f"f{i}", "sha": "0" * 64, "size": 900_000} for i in range(12)]
        st, body = self.call("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "d", "files": over})
        self.assertEqual(st, 507, body)

    def test_invalid_workspace_id(self):
        st, _ = self.call("GET", "/api/ext/workspaces/../../etc/diff")
        self.assertIn(st, (400, 404))
        st, _ = self.call("POST", "/api/ext/workspaces/plan", {"workspace": "XYZ", "label": "d", "files": []})
        self.assertEqual(st, 400)

    def test_list_and_delete(self):
        self.sync({"a.py": b"1\n"})
        _, lst = self.call("GET", "/api/ext/workspaces")
        self.assertEqual(lst["workspaces"][0]["id"], WS)
        self.assertEqual(lst["workspaces"][0]["files"], 1)
        st, _ = self.call("DELETE", f"/api/ext/workspaces/{WS}")
        self.assertEqual(st, 200)
        st, _ = self.call("GET", f"/api/ext/workspaces/{WS}/diff")
        self.assertEqual(st, 404)

    def test_session_uses_work_directory(self):
        self.sync({"a.py": b"1\n"})
        st, res = self.call("POST", f"/api/ext/workspaces/{WS}/session", {"agent": "dev"})
        self.assertEqual(st, 200)
        sess = self.engine.sessions[0]
        self.assertEqual(sess["directory"], str(self.work("").resolve()).rstrip("/"))
        self.assertEqual(sess["title"], "VS Code · demo")
        self.assertEqual(self.api.session_directory(res["session"]), sess["directory"])
        self.assertEqual(self.api.session_directory("ses_other"), "")

    def test_purge_inactive(self):
        self.sync({"a.py": b"1\n"})
        self.clock.t += mav_ext.PURGE_AFTER_S + 86400
        gone = self.api.workspaces.purge_inactive()
        self.assertEqual(gone, [WS])


class InlineTests(Base):
    def test_inline_prompt_and_answer(self):
        body = {"instruction": "rends-la async", "path": "src/api.ts", "language": "typescript",
                "selection": "function load() {\n}", "before": "// a\n// b\n", "after": "\n", "diagnostics": ["l2: x"]}
        st, res = self.call("POST", "/api/ext/inline", body)
        self.assertEqual(st, 200)
        self.assertEqual(res["text"], "async function load() {}")
        prompt, agent = self.engine.prompts[0]
        self.assertEqual(agent, "dev")
        self.assertIn('<selection lignes="3-4">', prompt)
        self.assertIn("Fichier : src/api.ts (typescript)", prompt)
        self.assertIn("l2: x", prompt)

    def test_inline_requires_instruction(self):
        st, _ = self.call("POST", "/api/ext/inline", {"instruction": " ", "selection": "x"})
        self.assertEqual(st, 400)

    def test_no_engine_503(self):
        api = ExtApi(self.dir, engine=None, clock=self.clock)
        st = api.handle("POST", "/api/ext/inline", {}, {"instruction": "x"},
                        {"Authorization": f"Bearer {self.token}"})[0]
        self.assertEqual(st, 503)


class OpencodeEngineTests(unittest.TestCase):
    def test_directory_header_and_cleanup(self):
        calls = []

        def http_json(url, method="GET", body=None, headers=None, timeout=0):
            calls.append((method, url, headers, body))
            if url.endswith("/session") and method == "POST":
                return {"id": "tmp1"}
            if url.endswith("/message"):
                return {"parts": [{"type": "reasoning", "text": "…"}, {"type": "text", "text": " ok "}]}
            return {}

        eng = mav_ext.OpencodeEngine("http://oc:4096/", http_json)
        self.assertEqual(eng.ask("p", "dev", directory="/w"), "ok")
        self.assertTrue(all(c[2] == {"x-opencode-directory": "/w"} for c in calls))
        self.assertEqual(calls[-1][0], "DELETE")
        self.assertEqual(eng.create_session("t", "dev", "/w"), "tmp1")


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OverHttp(unittest.TestCase):
    """The real handler, the fake engine, sign-in on, an owner and a member."""

    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.engine_dir = Path(tempfile.mkdtemp())
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "dashboard/tools/fake_engine.py"), "--port", str(port), "--word-delay", "0"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cls.engine_dir)
        cls.url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(f"{cls.url}/global/health", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.saved = (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META, mav_api.JOBS_FILE,
                     mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR, mav_api.AUTH)
        mav_api.OPENCODE_URL = cls.url
        mav_api.ENGINE_EVENTS = mav_api.EngineEvents(cls.url)
        mav_api.SESSIONS_META = cls.tmp / "dash_sessions.json"
        mav_api.JOBS_FILE = cls.tmp / "jobs.json"
        mav_api.DEFAULT_MODEL = "fake/fake-1"
        mav_api.MEMORY = None
        mav_core.BOT_DIR = cls.tmp
        mav_api.AUTH = mav_auth.Auth(cls.tmp / "auth.json")
        mav_api.AUTH.set_password("correct horse")
        cls.member = mav_api.AUTH.add_member("Léa", "battery staple")["id"]
        mav_api._agents_cache.update(at=0.0, names=set(), list=[])
        cls.srv = mav_api.ThreadedHTTPServer(("127.0.0.1", 0), mav_api.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.proc.terminate()
        cls.proc.wait(5)
        (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META, mav_api.JOBS_FILE,
         mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR, mav_api.AUTH) = cls.saved

    def setUp(self):
        for p in (mock.patch.object(mav_api.mav_store, "record_usage"),
                  mock.patch.object(mav_api.mav_store, "record_speed")):
            p.start()
            self.addCleanup(p.stop)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        data = json.dumps(body) if body is not None else None
        c.request(method, path, data, {"Content-Type": "application/json", **(headers or {})})
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw

    def cookie(self, uid=None):
        return {"Cookie": f"{mav_auth.COOKIE}={mav_api.AUTH.issue(uid) if uid else mav_api.AUTH.issue()}"}

    def token(self):
        st, tok = self.req("POST", "/api/ext/token", {"name": "VS Code · test"}, self.cookie())
        self.assertEqual(st, 201, tok)
        return {"Authorization": f"Bearer {tok['token']}"}, tok

    def test_token_from_a_cookie_then_bearer_everywhere_in_the_api(self):
        bearer, tok = self.token()
        self.assertEqual(self.req("GET", "/api/ext/whoami", headers=bearer)[0], 200)
        st, body = self.req("GET", "/api/sessions", headers=bearer)
        self.assertEqual(st, 200, body)
        self.assertEqual(self.req("GET", "/api/sessions")[0], 401)
        self.assertEqual(self.req("DELETE", f"/api/ext/tokens?id={tok['id']}", headers=bearer)[0], 200)
        st, body = self.req("GET", "/api/ext/whoami", headers=bearer)
        self.assertEqual((st, body.get("auth")), (401, True))

    def test_bad_tokens_and_members_are_refused(self):
        for bad in ("Bearer mavx_deadbeef_xxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "Bearer nope", "Basic abc"):
            self.assertEqual(self.req("GET", "/api/sessions", headers={"Authorization": bad})[0], 401, bad)
        st, _ = self.req("POST", "/api/ext/token", {"name": "x"}, self.cookie(self.member))
        self.assertEqual(st, 403)
        st, _ = self.req("DELETE", "/api/ext/workspaces/0123456789abcdef", headers=self.cookie(self.member))
        self.assertEqual(st, 403)

    def test_workspace_chat_runs_in_its_folder_and_streams(self):
        bearer, _ = self.token()
        files = {"app.py": b"print('hi')\n"}
        entries = [{"path": p, "sha": sha256_hex(d), "size": len(d)} for p, d in files.items()]
        st, plan = self.req("POST", "/api/ext/workspaces/plan", {"workspace": WS, "label": "demo", "files": entries}, bearer)
        self.assertEqual(st, 200, plan)
        st, up = self.req("POST", f"/api/ext/workspaces/{WS}/upload",
                          {"plan": plan["plan"], "files": [{"path": "app.py", "data": b64(files["app.py"])}]}, bearer)
        self.assertEqual(st, 200, up)
        st, ses = self.req("POST", f"/api/ext/workspaces/{WS}/session", {"agent": "dev"}, bearer)
        self.assertEqual(st, 200, ses)
        sid = ses["session"]
        work = str((self.tmp / "ext-workspaces" / WS / "work").resolve())
        # The engine made the chat in the workspace's folder, and Mav remembers it.
        engine_session = json.loads(urllib.request.urlopen(f"{self.url}/session/{sid}").read())
        self.assertEqual(engine_session["directory"], work)
        self.assertEqual(mav_api.mav_chat.session_meta(sid)["directory"], work)
        # Later engine calls for that chat carry the folder.
        seen = []
        real = urllib.request.urlopen

        def spy(req, *a, **kw):
            if hasattr(req, "full_url") and f"/session/{sid}" in req.full_url:
                seen.append((req.get_method(), req.full_url, req.headers.get("X-opencode-directory")))
            return real(req, *a, **kw)

        with mock.patch.object(mav_core.urllib.request, "urlopen", side_effect=spy):
            st, res = self.req("POST", "/api/run/start", {"session": sid, "prompt": "salut", "via": "vscode"}, bearer)
            self.assertEqual(st, 200, res)
            st, stream = self.req("GET", f"/api/stream?session={sid}&from=0", headers=bearer)
        self.assertEqual(st, 200)
        self.assertIn(b"event: done", stream)
        posts = [s for s in seen if s[0] == "POST"]
        self.assertTrue(posts and all(s[2] == work for s in posts), seen)
        gets = [s for s in seen if s[0] == "GET"]
        self.assertTrue(all("directory=" in s[1] for s in gets), gets)
        # The answer is told it comes from VS Code.
        self.assertIn("vscode", mav_api.mav_chat.VIAS)

    def test_inline_edit_through_the_engine(self):
        bearer, _ = self.token()
        st, res = self.req("POST", "/api/ext/inline", {"instruction": "rends-la async", "path": "a.ts",
                                                       "language": "typescript", "selection": "function f() {}",
                                                       "before": "", "after": ""}, bearer)
        self.assertEqual(st, 200, res)
        self.assertIsInstance(res["text"], str)
        self.assertTrue(res["text"])
        # The throwaway chat is gone.
        listed = json.loads(urllib.request.urlopen(f"{self.url}/session").read())
        self.assertFalse([s for s in listed if s.get("title") == "mav-internal"])


if __name__ == "__main__":
    unittest.main()
