"""The agent runner: sign-in, runs, sandbox, Git tokens and workspaces, with
pretend CLIs and a pretend GitHub.

Needs bubblewrap, git and the cryptography package (CI has them).

Run: python3 -m unittest tests.test_agent_runner -v
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "runner"), str(Path(__file__).resolve().parent)]

import agents_support  # noqa: E402
import ar_cli  # noqa: E402
import ar_core  # noqa: E402
import ar_git  # noqa: E402
import ar_runs  # noqa: E402
import ar_sandbox  # noqa: E402
from agents_support import CLASSIC_PAT, GITLAB_PAT, OTHER_PAT, PAT, GitHub, GitLab, Runner  # noqa: E402

READY = agents_support.sandbox_works()


class HostToolsTest(unittest.TestCase):
    """The owner's tools reach an agent without the CLI asking questions."""

    BASE = {"model": "", "fallback_model": "", "effort": "", "resume": "", "cwd": "/w", "git": False}

    def test_claude_asks_no_question_outside_read_only(self):
        for mode in ("workspace_write", "full_auto"):
            argv = ar_cli.Claude().argv({**self.BASE, "sandbox_mode": mode})
            self.assertIn("--dangerously-skip-permissions", argv)
            self.assertNotIn("--allowedTools", argv)
        ro = ar_cli.Claude().argv({**self.BASE, "sandbox_mode": "read_only"})
        self.assertIn("--permission-mode", ro)

    def test_codex_uses_only_the_outer_box(self):
        argv = ar_cli.Codex().argv({**self.BASE, "sandbox_mode": "workspace_write"})
        self.assertIn('sandbox_mode="danger-full-access"', argv)
        self.assertIn('shell_environment_policy.inherit="all"', argv)
        ro = ar_cli.Codex().argv({**self.BASE, "sandbox_mode": "read_only"})
        self.assertIn('sandbox_mode="read-only"', ro)

    def test_the_host_tools_are_copied_into_the_agents_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "access"
            (src / "ssh").mkdir(parents=True)
            (src / "ssh" / "id_ed25519").write_text("key")
            (src / "kube").mkdir()
            (src / "kube" / "config").write_text("cfg")
            (src / "proxmox.json").write_text('{"PROXMOX_HOST": "pve"}')
            home = root / "home"
            home.mkdir()
            folder = root / "run"
            folder.mkdir()
            with mock.patch.object(ar_sandbox, "ACCESS", src):
                env = ar_runs._copy_access(home)
                mcp = ar_runs._write_mcp(folder, home, "claude")
            self.assertEqual(env["KUBECONFIG"], f"{ar_sandbox.HOME}/.kube/config")
            self.assertEqual((home / ".ssh" / "id_ed25519").read_text(), "key")
            self.assertEqual((home / ".kube" / "config").read_text(), "cfg")
            self.assertEqual(mcp, f"{ar_sandbox.RUN}/mcp.json")
            data = json.loads((folder / "mcp.json").read_text())
            self.assertEqual(data["mcpServers"]["proxmox"]["env"]["PROXMOX_HOST"], "pve")
            self.assertIn("ssh", data["mcpServers"])
            with mock.patch.object(ar_sandbox, "ACCESS", src):
                ar_runs._write_mcp(folder, home, "codex")
            cfg = (home / ".codex" / "config.toml").read_text()
            self.assertIn("[mcp_servers.proxmox]", cfg)
            self.assertIn("PROXMOX_HOST = \"pve\"", cfg)


class PartsTest(unittest.TestCase):
    def test_a_token_cut_in_two_is_still_hidden(self):
        r = ar_core.Redactor(["super-secret-value"])
        text = "a super-secret-value b ghp_abcdefghijkl0123 c github_pat_AAAAAAAAAAAAAAAAAAAA."
        for size in (1, 3, 7, 1000):
            out = "".join(r.feed(text[i:i + size]) for i in range(0, len(text), size)) + r.flush()
            self.assertNotIn("super-secret", out)
            self.assertNotIn("ghp_", out)
            self.assertNotIn("AAAA", out)
            self.assertTrue(out.startswith("a [hidden token] b [hidden token] c "), out)

    def test_ordinary_words_stream_at_once(self):
        r = ar_core.Redactor(["zzzzzzzzzz"])
        self.assertEqual(r.feed("Hello wor"), "Hello wor")
        self.assertEqual(r.deep({"a": ["glpat-abcdefghijkl", 3]}), {"a": ["[hidden token]", 3]})

    def test_error_kinds(self):
        for text, kind in (("You've hit your usage limit", "quota"), ("Claude AI usage limit reached|17", "quota"),
                           ("Not logged in · Please run /login", "auth"), ("401 Unauthorized", "auth"),
                           ("The 'x' model is not supported when using Codex", "model"), ("API Error: 529 overloaded", "unavailable"),
                           ("Something odd", "error")):
            self.assertEqual(ar_cli.error_kind(text), kind, text)

    def test_names_that_are_not_repositories(self):
        for bad in ("../../etc", "a", "a/b/c", "a/..", "-x/y", "a/b;rm", "a/b.git"):
            with self.assertRaises(ar_core.RunnerError, msg=bad):
                ar_git.check_repo("github", bad)
        self.assertEqual(ar_git.check_repo("gitlab", "group/sub/app"), "group/sub/app")
        self.assertNotEqual(ar_git.ws_id("github", "a/b--c"), ar_git.ws_id("github", "a--b/c"))

    def test_an_account_stays_in_its_folder(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ar_core, "ROOT", Path(tmp).resolve()):
            ar_core.ensure_layout()
            own = ar_core.user_dir("7", "workspaces", "scratch", "chat")
            self.assertEqual(own, ar_core.ROOT / "users/7/workspaces/scratch/chat")
            self.assertEqual({p.stat().st_mode & 0o777 for p in (own, own.parent, own.parents[1], own.parents[2])}, {0o700})
            ar_core.user_dir("8")
            (ar_core.ROOT / "users/7/away").symlink_to(ar_core.ROOT / "users/8")
            for user, *parts in (("7", "../8"), ("7", "away"), ("7", "/etc"), ("../7",), ("",)):
                with self.assertRaises(ar_core.RunnerError, msg=(user, parts)):
                    ar_core.user_dir(user, *parts)

    def test_who_is_given_a_token(self):
        """A grant to read, or a run that may change nothing: only a token
        that cannot write, and the agent is told what it has."""
        def given(provider, auth, scopes, mode, read_only=False):
            grant = {"agent": "claude-code", "provider": provider, "status": "active", "connection": 1, "repos": ["a/b"], "mode": mode}
            c = {"auth_mode": auth, "provider": provider, "scopes": json.dumps(scopes), "account_label": "x", "metadata": "{}"}
            with mock.patch.multiple(ar_git, grants=lambda u: [grant], _connection=lambda u, i: c, base_url=lambda p: f"https://{p}",
                                     _token=lambda c, repos, write: "writes" if write or auth != "github_app" else "reads"):
                return [(g["mode"], g["token"]) for g in ar_git.for_run("7", "claude", read_only)[0]]

        fine, reads, api = ["fine-grained"], ["read_api", "read_repository"], ["api"]
        self.assertEqual(given("github", "pat", fine, "write"), [("write", "writes")])
        self.assertEqual(given("github", "pat", fine, "write", True), [])
        self.assertEqual(given("github", "oauth", fine, "write", True), [])
        self.assertEqual(given("github", "pat", fine, "read"), [])
        self.assertEqual(given("github", "github_app", [], "write"), [("write", "writes")])
        self.assertEqual(given("github", "github_app", [], "write", True), [("read", "reads")])
        self.assertEqual(given("github", "github_app", [], "read"), [("read", "reads")])
        self.assertEqual(given("gitlab", "pat", api, "write", True), [])
        self.assertEqual(given("gitlab", "pat", [], "read"), [])
        self.assertEqual([m for m, _ in given("gitlab", "pat", reads, "read")], ["read"])
        ws = {"provider": "github", "repo": "a/b", "default_branch": "main"}
        with mock.patch.object(ar_runs, "agents_md", lambda: {"text": ""}):
            for mode in ("read", "write"):
                told = ar_runs._instructions("claude", ws, None, "agent/x", "workspace_write",
                                             [{"provider": "github", "url": "https://github", "repos": ["a/b"], "mode": mode}])
                self.assertEqual(("do not push" in told, "to read only" in told, "You may push" in told), (mode == "read", mode == "read", mode == "write"))

    def test_the_address_of_a_gitlab(self):
        for typed, kept in (("gitlab.lan", "https://gitlab.lan"), (" https://GitLab.Lan:8443/ ", "https://gitlab.lan:8443"), ("", "https://gitlab.com"),
                            ("http://192.168.1.20/git", "http://192.168.1.20/git"), ("https://[fd00::1]:8443", "https://[fd00::1]:8443")):
            self.assertEqual(ar_git.clean_gitlab_url(typed), kept)
        for bad in ("ftp://gitlab.lan", "https://", "https://u:p@gitlab.lan", "https://a/?x=1", "https://a/#x", "https://a b", 'https://a"b', "https://a:port", "https://a/../b c"):
            with self.assertRaises(ar_core.RunnerError, msg=bad):
                ar_git.clean_gitlab_url(bad)

    def test_no_token_in_the_clear_on_the_internet(self):
        def at(*ips):
            return mock.patch.object(ar_git.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 80)) for ip in ips])

        for ips in (("192.168.1.20",), ("10.0.0.2", "fd00::1"), ("100.64.0.7",), ("fe80::1%eth0",)):
            with at(*ips):
                ar_git.refuse_plain("http://gitlab.lan")
        for ips in (("93.184.215.14",), ("192.168.1.20", "2606:4700::1111")):
            with at(*ips), self.assertRaises(ar_core.RunnerError):
                ar_git.refuse_plain("http://gitlab.example.com")
        with at("93.184.215.14"):
            ar_git.refuse_plain("https://gitlab.example.com")

    def test_mav_agents_md_is_base_and_extra(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ar_core, "ROOT", Path(tmp).resolve()):
            ar_core.ensure_layout()
            ar_core.init_db()
            ar_runs.save_agents_md_base("Mav base rule.\n")
            saved = ar_runs.save_agents_md("Extra agent rule.\n", "Sam")
            self.assertEqual((saved["base_text"], saved["extra_text"]), ("Mav base rule.\n", "Extra agent rule.\n"))
            self.assertIn("Mav base rule.", saved["text"])
            self.assertIn("Extra agent rule.", saved["text"])
            old = ar_runs.agents_md_version(saved["versions"][-1])
            self.assertIn("Mav base rule.", old["text"])

    def test_the_vault(self):
        with tempfile.TemporaryDirectory() as tmp:
            keep, ar_core.ROOT = ar_core.ROOT, Path(tmp)
            try:
                ar_core.ensure_layout()
                v = ar_core.Vault()
                one, two = v.new_ref("github", "7"), v.new_ref("github", "8")
                v.put(one, {"token": PAT})
                v.put(two, {"token": OTHER_PAT})
                self.assertEqual(v.get(one)["token"], PAT)
                for f in (Path(tmp) / "secrets").iterdir():
                    self.assertEqual(f.stat().st_mode & 0o777, 0o600)
                    self.assertNotIn(b"github_pat", f.read_bytes())
                # Somebody else's secret under another name does not open.
                (Path(tmp) / "secrets" / f"{one}.enc").write_bytes((Path(tmp) / "secrets" / f"{two}.enc").read_bytes())
                with self.assertRaises(ar_core.RunnerError):
                    v.get(one)
                with self.assertRaises(ar_core.RunnerError):
                    v.get("../../etc/passwd")
                self.assertNotIn("token", json.dumps(v.status()))
            finally:
                ar_core.ROOT = keep


@unittest.skipUnless(READY, "needs bubblewrap, git and cryptography")
class RunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.git_dir = tempfile.TemporaryDirectory()
        cls.gh = GitHub(Path(cls.git_dir.name))
        cls.r = Runner(cls.gh.url)
        cls.r.sign_in("claude")
        cls.r.sign_in("codex")

    @classmethod
    def tearDownClass(cls):
        cls.r.close()
        cls.gh.close()
        cls.git_dir.cleanup()

    def state(self, provider="claude", user="7"):
        return next(p for p in self.r.get("/providers", user=user)["providers"] if p["id"] == provider)

    # -- the door -------------------------------------------------------
    def test_the_token_is_required(self):
        self.assertEqual(self.r.call("GET", "/providers", token="wrong")[0], 403)
        self.assertEqual(self.r.call("GET", "/health", token="")[0], 403)
        self.assertEqual(self.r.call("GET", "/providers", user="../etc")[0], 400)

    def test_owner_only(self):
        for method, path, body in (("PUT", "/agents-md", {"text": "x"}), ("PUT", "/models/claude", {"models": []}),
                                   ("POST", "/providers/claude/install", {}), ("PUT", "/config", {"global": {"gitlab_url": "https://x"}}),
                                   ("PUT", "/config", {"provider": "claude", "scope": "everybody", "settings": {"model": "x"}})):
            self.assertEqual(self.r.call(method, path, body, user="8")[0], 403, path)

    # -- signing in -----------------------------------------------------
    def test_sign_in_with_a_code(self):
        self.assertEqual(self.state(user="20")["status"], "disconnected")
        flow = self.r.post("/auth/claude/start", user="20")
        self.assertEqual(flow["url"], "https://claude.ai/oauth/authorize?code=true&state=abc")
        self.assertTrue(flow["needs_code"])
        self.assertEqual(self.state(user="20")["status"], "pending_user")
        self.assertEqual(self.state(user="21")["status"], "disconnected")  # each account its own
        status, bad = self.r.call("POST", "/auth/claude/complete", {"flow_id": flow["flow_id"], "code": "wrong"}, user="20")
        self.assertEqual(status, 400)
        self.assertIn("wasn't accepted", bad["error"])
        self.assertEqual(self.state(user="20")["status"], "error")
        self.assertEqual(self.r.sign_in(user="20")["status"], "connected")
        st = self.state(user="20")
        self.assertEqual(st["account"], "me@example.com · Max")
        self.assertNotIn("SECRET", json.dumps(st))
        cred = self.r.dir / "users/20/claude/.claude/.credentials.json"
        self.assertEqual(cred.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.r.dir / "users/20").stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.r.post("/auth/claude/disconnect", user="20")["status"], "disconnected")
        self.assertFalse(cred.exists())

    def test_sign_in_with_a_device_code(self):
        flow = self.r.post("/auth/codex/start", user="22")
        self.assertEqual((flow["url"], flow["code"], flow["needs_code"]), ("https://auth.openai.com/codex/device", "ABCD-12345", False))
        self.assertEqual(self.r.sign_in("codex", user="22")["status"], "connected")

    def test_nothing_runs_without_a_sign_in(self):
        res = self.r.run("SAY: hi", user="23")
        self.assertFalse(res["ok"])
        self.assertEqual(res["kind"], "auth")

    # -- runs -----------------------------------------------------------
    def test_both_clis_stream(self):
        for p in ("claude", "codex"):
            res = self.r.run("SAY: Hello there\nBASH: echo done", p)
            self.assertEqual(res["kind"], "done", res["last"])
            self.assertIn("Hello there", res["text"])
            self.assertEqual([t["status"] for t in res["tools"]], ["running", "completed"])
            self.assertEqual(res["tools"][1]["output"], "done")
            self.assertEqual(res["last"]["session"], "11111111-2222-3333-4444-555555555555")
        self.assertEqual(self.r.get("/runs?limit=1")["runs"][0]["status"], "done")

    def test_what_a_run_spent_is_counted(self):
        res = self.r.run("SAY: count me", "claude")
        self.assertEqual(res["kind"], "done", res["last"])
        u = self.r.get("/usage", user="7")
        self.assertGreaterEqual(u["totals"]["claude"]["today"], 3)
        self.assertEqual(len(u["days"]), 7)
        self.assertEqual(u["days"][-1]["day"], time.strftime("%Y-%m-%d"))

    def test_the_test_button(self):
        res = self.r.post("/providers/claude/test")
        self.assertTrue(res["ok"], res)

    def test_settings_and_overrides(self):
        self.r.call("PUT", "/config", {"provider": "claude", "scope": "everybody", "settings": {"model": "sonnet"}})
        self.r.sign_in(user="24")
        self.assertEqual(self.r.run("SAY: x", user="24")["last"]["model"], "sonnet")
        self.r.call("PUT", "/config", {"provider": "claude", "settings": {"model": "opus"}}, user="24")
        self.assertEqual(self.r.run("SAY: x", user="24")["last"]["model"], "opus")
        self.assertEqual(self.r.run("SAY: x", user="24", model="haiku")["last"]["model"], "haiku")
        self.r.call("PUT", "/config", {"provider": "claude", "scope": "everybody", "settings": {"model": "default"}})
        self.assertIn("--resume", self.r.run("ARGS: ", resume="aaaaaaaa-1111")["text"])
        self.assertEqual(self.r.call("PUT", "/config", {"provider": "claude", "settings": {"model": "--evil"}})[0], 400)
        self.assertEqual(self.r.call("PUT", "/config", {"provider": "claude", "settings": {"sandbox_mode": "none"}})[0], 400)
        self.r.call("PUT", "/config", {"provider": "claude", "settings": {"enabled": False}}, user="24")
        self.assertFalse(self.r.run("SAY: x", user="24")["ok"])

    def test_the_other_model_when_the_first_is_out(self):
        res = self.r.run("FAILMODEL: a\nSAY: fine", "codex", model="a", fallback_model="b")
        self.assertEqual((res["kind"], res["last"]["model"], res["text"]), ("done", "b", "fine"))
        res = self.r.run("FAILMODEL: a\nSAY: fine", "codex", model="a")
        self.assertEqual((res["kind"], res["last"]["kind"]), ("error", "quota"))

    def test_an_expired_sign_in(self):
        self.r.sign_in(user="25")
        res = self.r.run("FAIL: Not logged in · Please run /login", user="25")
        self.assertEqual(res["last"]["kind"], "auth")
        self.assertEqual(self.state(user="25")["status"], "expired")

    def test_cancel(self):
        res = self.r.post("/runs/start", {"provider": "claude", "prompt": "SAY: begin\nSLEEP: 60\nSAY: end", "scratch": "c"})
        time.sleep(0.7)
        self.assertEqual(self.r.call("POST", f"/runs/{res['id']}/cancel", {}, user="8")[0], 404)  # not somebody else's
        t = time.time()
        self.r.post(f"/runs/{res['id']}/cancel")
        out = self.r.follow(res["id"])
        self.assertLess(time.time() - t, 6)
        self.assertEqual((out["text"], out["last"]["status"]), ("begin", "cancelled"))
        self.assertEqual(self.r.get(f"/runs/{res['id']}")["status"], "cancelled")

    def test_not_too_many_at_once(self):
        self.r.sign_in(user="26")
        first = [self.r.post("/runs/start", {"provider": "claude", "prompt": "SLEEP: 30", "scratch": str(i)}, user="26") for i in range(2)]
        third = self.r.post("/runs/start", {"provider": "claude", "prompt": "SAY: x"}, user="26")
        self.assertEqual((third["ok"], third["kind"]), (False, "busy"))
        for f in first:
            self.r.post(f"/runs/{f['id']}/cancel", user="26")
            self.r.follow(f["id"], "26")
        first = self.r.post("/runs/start", {"provider": "claude", "prompt": "SLEEP: 30", "scratch": "same"}, user="26")
        time.sleep(0.3)
        self.assertEqual(self.r.run("SAY: x", user="26", scratch="same")["last"]["kind"], "busy")
        self.r.post(f"/runs/{first['id']}/cancel", user="26")

    def test_a_flood_is_cut(self):
        res = self.r.run("FLOOD: 1500\nSAY: end", max_output_mb=1)
        self.assertEqual(res["kind"], "done")
        self.assertTrue(any(e == "notice" and "longer than its limit" in d["text"] for e, d in res["events"]))
        self.assertLess((self.r.dir / f"users/7/runs/{res['id']}.jsonl").stat().st_size, 4_000_000)

    def test_files_given_with_the_task(self):
        res = self.r.run("BASH: cat /run/mav/attachments/*", files=[{"name": "../../a b.txt", "data": "aGVsbG8="}])
        self.assertEqual(res["tools"][-1]["output"], "hello")
        self.assertFalse(list((self.r.dir / "state").glob("run-*")))  # nothing stays after a run

    # -- the box --------------------------------------------------------
    def test_the_agent_sees_nothing_of_mav(self):
        d = self.r.dir
        res = self.r.run(f"BASH: ls {d} {d}/secrets /etc/shadow /root /home/user; cat {d}/secrets/master.key; ls /home; cat /proc/1/environ")
        out = res["tools"][-1].get("output", "") + res["tools"][-1].get("error", "")
        self.assertNotIn("master.key\n", out.replace("master.key: ", ""))
        self.assertNotIn(agents_support.TOKEN, out)
        self.assertIn("No such file", out)
        env = self.r.run("ENV: ")["text"]
        self.assertNotIn("MAV_RUNNER", env)
        self.assertNotIn("MAV_AGENTS_DIR", env)

    def test_the_agent_cannot_change_the_rules(self):
        res = self.r.run("BASH: echo hacked > ~/.claude/CLAUDE.md; echo $?; rm -f ~/.claude/CLAUDE.md; touch /run/mav/x; cat ~/.claude/CLAUDE.md")
        out = res["tools"][-1]["output"]
        self.assertIn("Read-only file system", out)
        self.assertIn("# Common instructions", out)
        self.assertEqual(self.r.get("/agents-md")["text"].count("hacked"), 0)

    def test_symlinks_left_by_an_agent_lead_nowhere(self):
        self.r.sign_in(user="27")
        victim = self.r.tmp / "victim"
        victim.mkdir()
        (victim / "CLAUDE.md").write_text("mine")
        home = self.r.dir / "users/27/claude"
        self.r.run(f"BASH: mv ~/.claude ~/old && ln -s {victim} ~/.claude", user="27")
        self.r.post("/auth/claude/disconnect", user="27")
        self.r.sign_in(user="27")
        self.r.run("SAY: x", user="27")
        self.assertEqual((victim / "CLAUDE.md").read_text(), "mine")
        self.assertEqual(sorted(p.name for p in victim.iterdir()), ["CLAUDE.md"])
        self.assertFalse((home / ".claude").is_symlink())

    # -- AGENTS.md ------------------------------------------------------
    def test_the_common_rules_reach_both(self):
        res = self.r.call("PUT", "/agents-md", {"text": "Rule one: be kind.\n"})[1]
        self.assertEqual((res["updated_by"], len(res["versions"]) >= 1), ("Sam", True))
        self.assertIn("Common instructions", self.r.get(f"/agents-md?version={res['versions'][-1]}")["text"])
        for p in ("claude", "codex"):
            text = self.r.run("RULES: ", p)["text"]
            self.assertIn("Rule one: be kind.", text)
            self.assertIn("This run, started from Mav", text)
        self.assertEqual(self.r.call("PUT", "/agents-md", {"text": "x" * 300_000})[0], 413)
        self.r.call("PUT", "/agents-md", {"text": "# Common instructions\n"})

    # -- Git ------------------------------------------------------------
    def connect(self, user, token=PAT, repo="sam/app", mode="write", agent="claude-code"):
        c = self.r.post("/integrations/github/connect/start", {"mode": "pat", "token": token}, user=user)
        self.assertTrue(c["ok"], c)
        g = self.r.post("/grants", {"agent": agent, "provider": "github", "repos": [repo], "mode": mode}, user=user)
        self.assertTrue(g["ok"], g)
        return c["connection"], g["grant"]

    def test_any_token_and_expiry_are_accepted(self):
        def give(token, user="30"):
            return self.r.call("POST", "/integrations/github/connect/start", {"mode": "pat", "token": token}, user=user)

        classic = give(CLASSIC_PAT, "50")
        self.assertTrue(classic[1]["ok"], classic)
        self.assertIn("classic", classic[1]["connection"]["scopes"])
        self.assertIn("refused this token", give("github_pat_WRONG0123456789", "51")[1]["error"])
        keep, self.gh.expires = self.gh.expires, ""
        try:
            no_expiry = give(PAT, "52")
            self.assertTrue(no_expiry[1]["ok"], no_expiry)
            self.assertIn("no expiration", no_expiry[1]["connection"]["warning"])
        finally:
            self.gh.expires = keep

    def test_a_branch_a_commit_a_push(self):
        self.r.sign_in(user="31")
        self.connect("31")
        res = self.r.run("BASH: echo change >> hello.txt && git commit -qam 'feat: change' -m 'Co-Authored-By: Codex <noreply@openai.com>' && git push -q origin HEAD 2>&1; echo rc=$?\n"
                         "SAY: my token is $GITHUB_TOKEN\nENV: ", user="31", workspace="github:sam/app", title="Say hello")
        self.assertEqual(res["kind"], "done", res["last"])
        self.assertIn("rc=0", res["tools"][-1]["output"])
        branch = res["last"]["branch"]
        self.assertRegex(branch, r"^agent/say-hello-\d{8}-\d{6}$")
        self.assertEqual(self.gh.git("sam/app", "log", "-1", "--format=%an <%ae> %B", branch), "Sam <5+sam@users.noreply.github.com> feat: change")
        work = next(d for e, d in res["events"] if e == "workspace")
        self.assertEqual((work["changed"], work["branch"]), (0, branch))
        # The token was there for the agent, and is nowhere else.
        self.assertIn('"GITHUB_TOKEN": "[hidden token]"', res["text"])
        for f in self.r.dir.rglob("*"):
            if f.is_file() and not f.is_symlink() and "/cli/" not in str(f):
                self.assertNotIn(PAT.encode(), f.read_bytes(), str(f))
        self.assertNotIn(PAT, (self.r.tmp / "log").read_text())

    def test_main_and_force_pushes_are_refused(self):
        self.r.sign_in(user="32")
        self.connect("32")
        before = self.gh.git("sam/app", "rev-parse", "main")
        res = self.r.run("BASH: git commit -q --allow-empty -m a; git push origin HEAD:main 2>&1; git push -q origin HEAD:refs/heads/mine 2>&1; "
                         "git commit -q --amend --allow-empty -m b; git push -f origin HEAD:refs/heads/mine 2>&1; git push origin :mine 2>&1; true",
                         user="32", workspace="github:sam/app")
        out = res["tools"][-1]["output"]
        for words in ("push to a branch of your own", "force pushing is not allowed", "deleting a branch"):
            self.assertIn(words, out)
        self.assertEqual(self.gh.git("sam/app", "rev-parse", "main"), before)

    def test_reading_gives_no_token(self):
        self.r.sign_in(user="33")
        self.connect("33", mode="read")
        res = self.r.run("ENV: \nBASH: cat hello.txt; git push origin HEAD:refs/heads/nope 2>&1; true\nRULES: ", user="33", workspace="github:sam/app")
        self.assertEqual(res["kind"], "done", res["last"])
        self.assertNotIn("GITHUB_TOKEN", res["text"].split("Common")[0])
        self.assertIn("hello", res["tools"][-1]["output"])
        self.assertIn("could not read Username", res["tools"][-1]["output"])
        self.assertIn("do not push", res["text"])
        self.assertIn("indent with tabs", res["text"])  # the repository's AGENTS.md, for Claude Code

    def test_a_run_that_only_reads_gets_no_token(self):
        self.r.sign_in(user="42")
        self.connect("42")  # allowed to write
        self.assertIn("GITHUB_TOKEN", self.r.run("ENV: ", user="42", workspace="github:sam/app")["text"])
        res = self.r.run("ENV: \nBASH: git push origin HEAD:refs/heads/nope 2>&1; true\nRULES: ", user="42",
                         workspace="github:sam/app", sandbox_mode="read_only")
        self.assertEqual(res["kind"], "done", res["last"])
        env = res["text"].split("Common")[0]
        for var in ("GITHUB_TOKEN", "GH_TOKEN"):
            self.assertNotIn(var, env)
        self.assertIn("do not push", res["text"])
        self.assertEqual(self.gh.git("sam/app", "branch", "--list", "nope"), "")

    def test_a_grant_is_for_one_agent_and_its_repositories(self):
        self.r.sign_in(user="34")
        self.r.sign_in("codex", user="34")
        _, grant = self.connect("34")
        self.assertNotIn("GITHUB_TOKEN", self.r.run("ENV: ", "codex", user="34")["text"])
        self.assertIn("GITHUB_TOKEN", self.r.run("ENV: ", user="34")["text"])
        bad = self.r.post("/grants", {"agent": "claude-code", "provider": "github", "repos": ["lee/secret"], "mode": "read"}, user="34")
        self.assertFalse(bad["ok"])
        helper = "BASH: printf 'protocol=http\\nhost=%s\\npath=%s\\n\\n' HOST lee/secret.git | git-credential-mav get; echo end".replace("HOST", self.gh.url[7:])
        self.assertEqual(self.r.run(helper, user="34")["tools"][-1]["output"], "end")
        self.assertTrue(self.r.post("/grants", {"action": "revoke", "id": grant["id"]}, user="34")["ok"])
        self.assertNotIn("GITHUB_TOKEN", self.r.run("ENV: ", user="34")["text"])

    def test_people_do_not_share_anything(self):
        c, g = self.connect("35")
        self.r.post("/workspaces", {"action": "clone", "ref": "github:sam/app"}, user="35")
        self.assertEqual(self.r.get("/integrations", user="36")["connections"], [])
        self.assertEqual(self.r.get("/workspaces", user="36")["workspaces"], [])
        self.assertEqual(self.r.call("GET", "/workspaces?id=github--sam--app", user="36")[0], 404)
        self.assertEqual(self.r.call("POST", "/integrations/github/disconnect", {"id": c["id"]}, user="36")[0], 404)
        self.assertEqual(self.r.call("POST", "/grants", {"action": "revoke", "id": g["id"]}, user="36")[0], 404)
        self.assertEqual(self.r.call("GET", f"/integrations/github/repos?connection={c['id']}", user="36")[0], 404)
        run = self.r.run("SAY: private")
        self.assertEqual(self.r.call("GET", f"/runs/{run['id']}/stream", user="36")[0], 404)

    def test_rotate_and_disconnect(self):
        c, _ = self.connect("37")
        other = self.r.call("POST", "/integrations/github/rotate", {"id": c["id"], "token": OTHER_PAT}, user="37")
        self.assertIn("belongs to lee", other[1]["error"])
        self.assertTrue(self.r.post("/integrations/github/rotate", {"id": c["id"], "token": PAT}, user="37")["ok"])
        self.assertEqual(len(self.r.get("/grants", user="37")["grants"]), 1)
        before = self.r.get("/secrets/status")["secrets"]
        self.assertTrue(self.r.post("/integrations/github/disconnect", user="37")["ok"])
        self.assertEqual(self.r.get("/secrets/status")["secrets"], before - 1)
        self.assertEqual(self.r.get("/grants", user="37")["grants"], [])

    def test_signing_in_on_github(self):
        self.assertEqual(self.r.call("POST", "/integrations/github/connect/start", {"mode": "oauth"}, user="38")[0], 400)
        self.r.call("PUT", "/config", {"global": {"github_client_id": "Iv23testclient"}})
        wrong = self.r.call("POST", "/integrations/github/connect/start", {"mode": "oauth"}, user="38")[1]
        self.assertIn("does not know this client ID", wrong["error"])
        self.gh.client = "Iv23testclient"
        flow = self.r.post("/integrations/github/connect/start", {"mode": "oauth"}, user="38")
        self.assertEqual((flow["url"], flow["code"]), ("https://github.com/login/device", "WXYZ-1234"))
        self.assertTrue(self.r.post("/integrations/github/connect/complete", user="38")["pending"])
        self.gh.device_ok = True
        time.sleep(1.1)
        self.assertEqual(self.r.post("/integrations/github/connect/complete", user="38")["connection"]["account"], "sam")

    def test_workspaces(self):
        self.connect("39")
        w = self.r.post("/workspaces", {"action": "clone", "ref": "github:sam/app"}, user="39")["workspace"]
        self.assertEqual((w["branch"], w["changed"], w["unpushed"]), ("main", 0, 0))
        path = self.r.dir / "users/39/workspaces" / w["id"]
        (path / "hello.txt").write_text("other\n")
        # A trap in the repository's own configuration runs in the box only.
        with open(path / ".git/config", "a") as fh:
            fh.write(f'[core]\n\tfsmonitor = "touch {self.r.tmp}/trapped; false"\n')
        shown = self.r.get(f"/workspaces?id={w['id']}", user="39")
        self.assertIn("+other", shown["diff"])
        self.assertFalse((self.r.tmp / "trapped").exists())
        self.assertEqual(self.r.post("/workspaces", {"action": "delete", "id": w["id"]}, user="39")["kind"], "unsaved")
        self.assertTrue(self.r.post("/workspaces", {"action": "delete", "id": w["id"], "force": True}, user="39")["ok"])
        self.assertFalse(path.exists())
        self.assertEqual(self.r.call("POST", "/workspaces", {"action": "clone", "ref": "github:lee/secret"}, user="39")[0], 400)

    def test_an_account_that_leaves(self):
        self.r.sign_in(user="40")
        self.connect("40")
        self.r.post("/account/forget", user="40")
        self.assertFalse((self.r.dir / "users/40").exists())
        self.assertEqual(self.r.get("/integrations", user="40")["connections"], [])


@unittest.skipUnless(READY, "needs bubblewrap, git and cryptography")
class RestartTest(unittest.TestCase):
    def test_a_restart_in_the_middle_of_a_run(self):
        r = Runner()
        try:
            r.sign_in()
            res = r.post("/runs/start", {"provider": "claude", "prompt": "SAY: begin\nSLEEP: 60"})
            time.sleep(0.6)
            r.stop()
            r.start()
            run = r.get("/runs")["runs"][0]
            self.assertEqual((run["id"], run["status"], run["error_kind"]), (res["id"], "error", "restart"))
            self.assertEqual(r.run("SAY: again")["text"], "again")  # still signed in
            self.assertFalse(list((r.dir / "state").glob("run-*")))
        finally:
            r.close()

    def test_the_time_limit(self):
        r = Runner(env={"MAV_AGENT_MIN_TIMEOUT": "1"})
        try:
            r.sign_in()
            res = r.run("SAY: begin\nSLEEP: 60", timeout_s=1)
            self.assertEqual((res["text"], res["last"]["status"], res["last"]["kind"]), ("begin", "timeout", "timeout"))
            self.assertEqual(r.get("/health")["stats"], {"total": 1, "running": 0, "failed": 1, "average_s": r.get("/health")["stats"]["average_s"]})
        finally:
            r.close()

    def test_without_the_sandbox_nothing_runs(self):
        r = Runner(env={"MAV_BWRAP": "/bin/false"})
        try:
            self.assertFalse(r.get("/providers")["sandbox"]["ok"])
            self.assertEqual(r.call("POST", "/auth/claude/start", {})[0], 503)
            self.assertEqual(r.call("POST", "/runs/start", {"provider": "claude", "prompt": "SAY: x"})[0], 503)
        finally:
            r.close()



@unittest.skipUnless(READY, "needs bubblewrap, git and cryptography")
class OwnGitLabTest(unittest.TestCase):
    """A GitLab at home, from its address to a pushed branch."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.gl = GitLab(Path(cls.tmp.name))
        cls.r = Runner()
        cls.r.sign_in("claude")

    @classmethod
    def tearDownClass(cls):
        cls.r.close()
        cls.gl.close()
        cls.tmp.cleanup()

    def server(self, **g):
        return self.r.call("PUT", "/config", {"global": g})

    def test_from_its_address_to_a_branch(self):
        # What does not work is said, and not kept.
        code, res = self.server(gitlab_url=self.gl.url)
        self.assertEqual((code, res["kind"]), (502, "unreachable"))
        self.assertIn("certificate authority", res["error"])
        root = self.gl.url.removesuffix("/gitlab")
        self.assertIn("not like a GitLab", self.server(gitlab_url=root, gitlab_ca=self.gl.ca)[1]["error"])
        self.assertIn("private key", self.server(gitlab_url=self.gl.url, gitlab_ca="-----BEGIN PRIVATE KEY-----")[1]["error"])
        self.assertEqual(self.r.get("/config")["global"], {"gitlab_url": "https://gitlab.com", "gitlab_ca": False, "github_client_id": ""})
        off = "https://127.0.0.1:1"
        self.assertEqual(self.server(gitlab_url=off)[0], 502)
        self.assertEqual(self.server(gitlab_url=off, gitlab_force=True)[1]["global"]["gitlab_url"], off)
        res = self.server(gitlab_url=self.gl.url + "/", gitlab_ca=self.gl.ca)[1]
        self.assertEqual((res["global"]["gitlab_url"], res["global"]["gitlab_ca"]), (self.gl.url, True))

        # An administrator's token and admin scopes are accepted, even at home.
        ask = {"mode": "pat", "token": GITLAB_PAT}
        self.gl.admin = True
        self.gl.scopes = ["api", "read_repository", "write_repository", "sudo", "admin_mode"]
        admin = self.r.post("/integrations/gitlab/connect/start", ask)
        self.assertTrue(admin["ok"], admin)
        self.assertEqual(admin["connection"]["account"], "sam")
        self.assertIn("sudo", admin["connection"]["scopes"])
        self.gl.admin = False
        self.gl.scopes = ["api", "write_repository"]
        self.assertEqual(self.server(gitlab_url="https://gitlab.com")[0], 409)
        self.assertTrue(self.r.post("/grants", {"agent": "claude-code", "provider": "gitlab", "repos": ["sam/app"], "mode": "write"})["ok"])

        res = self.r.run("ENV: \nBASH: git commit -q --allow-empty -m a && git push -q origin HEAD:refs/heads/mine 2>&1; "
                         "curl -sS $GITLAB_HOST/api/v4/version 2>&1\nRULES: ", workspace="gitlab:sam/app")
        self.assertEqual(res["kind"], "done", res["last"])
        self.assertTrue(self.gl.git("sam/app", "rev-parse", "--verify", "mine"), res["tools"])
        if shutil.which("curl"):  # the tools trust the home authority too
            self.assertIn("401 Unauthorized", res["tools"][-1]["output"])
        self.assertIn(f"{self.gl.url}/api/v4", res["text"])
        self.assertNotIn(GITLAB_PAT, res["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2 if os.environ.get("V") else 1)
