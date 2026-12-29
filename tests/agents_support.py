"""What the tests of the agents share: the runner itself, in its own process,
with two pretend CLIs (they speak the same JSON lines as the real ones, inside
the real sandbox) and a pretend GitHub with real Git repositories."""

import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "runner"
TOKEN = "runner-token-for-tests"
PAT = "github_pat_TESTTOKEN0123456789abcdef"
GITLAB_PAT = "glpat-SamsOwnToken0123456789"
OTHER_PAT = "github_pat_OTHERTOKEN0123456789abc"
CLASSIC_PAT = "ghp_CLASSICTOKEN0123456789abcdef"

# Both CLIs in one: the prompt says what to do, so that a test reads alone.
FAKE_CLI = r'''#!/usr/bin/python3
import json, os, re, subprocess, sys, time
ME = "%s"
HOME = os.environ["HOME"]
CRED = HOME + ("/.claude/.credentials.json" if ME == "claude" else "/.codex/auth.json")
args = sys.argv[1:]
def out(**e): print(json.dumps(e), flush=True)
def signed(): return os.path.exists(CRED)

if args[:2] == ["auth", "login"]:
    print("Opening browser to sign in...\nIf the browser didn't open, visit:\nhttps://claude.ai/oauth/authorize?code=true&state=abc", flush=True)
    code = input("Paste code here if prompted > ").strip()
    if code != "good-code#abc":
        print("Couldn't log in: That code wasn't accepted.", file=sys.stderr); sys.exit(1)
    open(CRED, "w").write("sk-ant-oat01-SECRETSECRETSECRET"); os.chmod(CRED, 0o600); print("Login successful."); sys.exit(0)
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": signed(), "authMethod": "claude.ai", "email": "me@example.com", "subscriptionType": "max"})); sys.exit(0 if signed() else 1)
if args[:1] == ["login"] and "--device-auth" in args:
    print("Open this link:\n\x1b[94mhttps://auth.openai.com/codex/device\x1b[0m\nEnter this one-time code\n   \x1b[94mABCD-12345\x1b[0m\n", flush=True)
    for _ in range(200):
        time.sleep(0.1)
        if os.path.exists(HOME + "/approved"):
            open(CRED, "w").write("{}"); print("Successfully logged in"); sys.exit(0)
    sys.exit(1)
if args[:2] == ["login", "status"]:
    print("Logged in using ChatGPT" if signed() else "Not logged in", file=sys.stderr); sys.exit(0 if signed() else 1)
if args[:2] in (["auth", "logout"], ["logout"]) or args[:1] == ["logout"]:
    os.path.exists(CRED) and os.unlink(CRED); sys.exit(0)
if args[:1] == ["sandbox"]: sys.exit(0)
if args[:2] == ["debug", "models"]:
    print(json.dumps({"models": [{"slug": "gpt-test", "display_name": "GPT Test", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}]}]})); sys.exit(0)

prompt = sys.stdin.read()
model = args[args.index("--model") + 1] if "--model" in args else next((a[7:-1] for a in args if a.startswith('model="')), "test-model")
resume = args[args.index("--resume") + 1] if "--resume" in args else args[args.index("resume") + 1] if "resume" in args else ""
session = resume or "11111111-2222-3333-4444-555555555555"

def say(text, cut=5):
    if ME == "claude":
        out(type="stream_event", event={"type": "content_block_start", "content_block": {"type": "text"}})
        for i in range(0, len(text), cut):
            out(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": text[i:i + cut]}})
        out(type="assistant", message={"content": [{"type": "text", "text": text}]})
    else:
        out(type="item.completed", item={"id": "m1", "type": "agent_message", "text": text})
def bash(cmd):
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True); text = p.stdout + p.stderr
    if ME == "claude":
        out(type="assistant", message={"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": cmd}}]})
        out(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "t1", "content": text, "is_error": p.returncode != 0}]})
    else:
        out(type="item.started", item={"id": "t1", "type": "command_execution", "command": cmd, "status": "in_progress"})
        out(type="item.completed", item={"id": "t1", "type": "command_execution", "command": cmd, "aggregated_output": text, "exit_code": p.returncode, "status": "completed"})
def fail(text):
    if ME == "claude": out(type="result", subtype="success", is_error=True, result=text)
    else: out(type="turn.failed", error={"message": text})
    sys.exit(1)

out(**({"type": "system", "subtype": "init", "session_id": session, "model": model} if ME == "claude" else {"type": "thread.started", "thread_id": session}))
for line in prompt.splitlines():
    do, _, rest = line.partition(":"); rest = rest.strip()
    if do == "SAY": say(rest)
    elif do == "BASH": bash(rest)
    elif do == "SLEEP": time.sleep(float(rest))
    elif do == "FAIL": fail(rest)
    elif do == "FAILMODEL" and rest.split()[0] == model: fail("The model is not supported: usage limit reached")
    elif do == "ENV": say(json.dumps({k: v for k, v in os.environ.items()}), 7)
    elif do == "ARGS": say(json.dumps(args))
    elif do == "RULES": say(open(HOME + ("/.claude/CLAUDE.md" if ME == "claude" else "/.codex/AGENTS.md")).read())
    elif do == "FLOOD": [say("x" * 1000, 1000) for _ in range(int(rest))]
if ME == "claude": out(type="result", subtype="success", is_error=False, result="ok", usage={"output_tokens": 3})
else: out(type="turn.completed", usage={"output_tokens": 3})
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sandbox_works() -> bool:
    """bubblewrap and its namespaces: missing on some machines, never in CI."""
    if not shutil.which("bwrap") or not shutil.which("git"):
        return False
    try:
        __import__("cryptography")
    except ImportError:
        return False
    return subprocess.run(["bwrap", "--unshare-user", "--unshare-pid", "--ro-bind", "/", "/", "--proc", "/proc", "true"],
                          capture_output=True).returncode == 0


class GitHub:
    """github.com and its API, as small as the runner needs. Repositories are
    real bare ones, served by git's own HTTP program."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.tokens = {PAT: ("sam", ["sam/app"], True), OTHER_PAT: ("lee", ["lee/secret"], True), CLASSIC_PAT: ("sam", ["sam/app"], True)}
        self.expires = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(time.time() + 30 * 86400))
        self.device_ok = False
        self.client = ""  # the client ID of the GitHub App
        self.hits: list[str] = []
        for repo in ("sam/app", "lee/secret"):
            self._create(repo)
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, data, headers=()):
                raw = json.dumps(data).encode()
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _any(self):
                gh.hits.append(f"{self.command} {self.path}")
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if gh.prefix:
                    if not self.path.startswith(f"{gh.prefix}/"):
                        return self._json(404, {"error": "another application"})
                    self.path = self.path.removeprefix(gh.prefix)
                if ".git/" in self.path:
                    return self._git(body)
                if self.path.startswith("/login/"):  # documented with a form, not JSON
                    asked = dict(urllib.parse.parse_qsl(body.decode()))
                    if self.headers.get("Content-Type") != "application/x-www-form-urlencoded" or asked.get("client_id") != gh.client:
                        return self._json(404, {"error": "Not Found"})
                if self.path == "/login/device/code":
                    return self._json(200, {"device_code": "dev", "user_code": "WXYZ-1234", "verification_uri": "https://github.com/login/device",
                                            "interval": 1, "expires_in": 900})
                if self.path == "/login/oauth/access_token":
                    return self._json(200, {"access_token": "ghu_DEVICETOKEN0123456789", "refresh_token": "ghr_REFRESH0123456789", "expires_in": 28800,
                                            "refresh_token_expires_in": 15552000} if gh.device_ok else {"error": "authorization_pending"})
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if self.path.startswith("/api/v4/"):
                    return self._json(*gh.gitlab(self.path.removeprefix("/api/v4").partition("?")[0], token))
                if token.startswith("ghu_"):
                    token = PAT
                if token not in gh.tokens:
                    return self._json(401, {"message": "Bad credentials"})
                login, repos, _ = gh.tokens[token]
                path = self.path.partition("?")[0].removeprefix("/api")
                if path == "/user":
                    return self._json(200, {"login": login, "id": 5, "name": login.title()},
                                      [("github-authentication-token-expiration", gh.expires)] if gh.expires else [])
                if path == "/user/repos":
                    return self._json(200, [{"full_name": r, "default_branch": "main", "permissions": {"push": True}} for r in repos])
                if path == "/repos/sam/app/logs" and "sam/app" in repos:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", "6")
                    self.end_headers()
                    return self.wfile.write(b"built\n")
                if path == "/repos/sam/app/pulls" and self.command == "POST":
                    return self._json(422, {"message": "Validation Failed", "errors": [{"message": "No commits between main and x"}]})
                if path.removeprefix("/repos/") in repos:
                    return self._json(200, {"default_branch": "main"})
                return self._json(404, {"message": "Not Found"})

            def _git(self, body):
                import base64

                raw = self.headers.get("Authorization", "").removeprefix("Basic ")
                token = base64.b64decode(raw).decode().partition(":")[2] if raw else ""
                path, _, query = self.path.partition("?")
                repo = path.split(".git/")[0].strip("/")
                if token not in gh.tokens or repo not in gh.tokens[token][1]:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="git"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_PROJECT_ROOT": str(gh.folder), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "QUERY_STRING": query,
                       "REQUEST_METHOD": self.command, "CONTENT_TYPE": self.headers.get("Content-Type", ""), "REMOTE_USER": "x",
                       "CONTENT_LENGTH": str(len(body)), "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                       "GIT_PROTOCOL": self.headers.get("Git-Protocol", "")}
                res = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True).stdout
                head, _, data = res.partition(b"\r\n\r\n")
                headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n") if ": " in line)
                self.send_response(int(headers.pop("Status", "200").split()[0]))
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return None

            do_GET = do_POST = _any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}{self.prefix}"
        self.ca = self._tls() if self.prefix else ""
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    prefix = ""

    def gitlab(self, path: str, token: str) -> tuple[int, dict]:
        return 404, {"message": "404 Not Found"}

    def git(self, repo: str, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.folder / f"{repo}.git"), *args], capture_output=True, text=True).stdout.strip()

    def _create(self, repo: str) -> None:
        bare, work = self.folder / f"{repo}.git", self.folder / "work"
        env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        subprocess.run(["git", "config", "http.receivepack", "true"], cwd=bare, check=True)
        subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True, capture_output=True, env=env)
        (work / "AGENTS.md").write_text("Repository rule: indent with tabs.\n")
        (work / "hello.txt").write_text("hello\n")
        subprocess.run("git checkout -q -B main && git add -A && git commit -qm first && git push -q origin main", shell=True, cwd=work, env=env, check=True)
        shutil.rmtree(work)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class GitLab(GitHub):
    """A GitLab somebody hosts at home: under a path, with a certificate
    signed by their own authority (`ca`)."""

    prefix = "/gitlab"

    def __init__(self, folder: Path):
        super().__init__(folder)
        self.tokens = {GITLAB_PAT: ("sam", ["sam/app"], True)}
        self.admin = False
        self.scopes = ["api", "write_repository"]

    def _tls(self) -> str:
        at = self.folder / "tls"
        at.mkdir()
        (at / "san").write_text("subjectAltName=IP:127.0.0.1\n")
        for cmd in ("req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 2 -subj /CN=HomeCA",
                    "req -newkey rsa:2048 -nodes -keyout srv.key -out srv.csr -subj /CN=gitlab",
                    "x509 -req -in srv.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out srv.pem -days 2 -extfile san"):
            subprocess.run(["openssl", *cmd.split()], cwd=at, check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(at / "srv.pem", at / "srv.key")
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.url = self.url.replace("http://", "https://")
        return (at / "ca.pem").read_text()

    def gitlab(self, path: str, token: str) -> tuple[int, dict]:
        if token not in self.tokens:
            return 401, {"message": "401 Unauthorized"}
        login, repos, _ = self.tokens[token]
        if path == "/user":
            return 200, {"username": login, "name": login.title(), "commit_email": f"{login}@home.example", **({"is_admin": True} if self.admin else {})}
        if path == "/personal_access_tokens/self":
            return 200, {"scopes": self.scopes, "expires_at": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 30 * 86400))}
        if path == "/projects":
            return 200, [{"path_with_namespace": r, "default_branch": "main"} for r in repos]
        if urllib.parse.unquote(path.removeprefix("/projects/")) in repos:
            return 200, {"default_branch": "main"}
        return 404, {"message": "404 Project Not Found"}


class Runner:
    """The runner, in its own process, with both CLIs "installed"."""

    def __init__(self, github: str = "", installed: bool = True, env: dict | None = None):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "agents"
        for p, binary in (("claude", "claude"), ("codex", self._codex_binary())) if installed else ():
            path = self.dir / "cli" / p / "9.9.9" / binary
            path.parent.mkdir(parents=True)
            path.write_text(FAKE_CLI % p)
            path.chmod(0o755)
            (self.dir / "cli" / p / "current").write_text("9.9.9")
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = {**os.environ, "MAV_RUNNER_TOKEN": TOKEN, "MAV_RUNNER_PORT": str(self.port), "MAV_AGENTS_DIR": str(self.dir),
                    "MAV_RUNNER_ROOT_OK": "1", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", **(env or {})}
        if github:
            self.env.update(MAV_GITHUB_API=f"{github}/api", MAV_GITHUB_URL=github, MAV_GIT_INSECURE="1")
        self.log = open(self.tmp / "log", "wb")
        self.start()

    @staticmethod
    def _codex_binary() -> str:
        import platform

        triple = "aarch64" if platform.machine().lower() in ("aarch64", "arm64") else "x86_64"
        return f"vendor/{triple}-unknown-linux-musl/bin/codex"

    def start(self) -> None:
        self.proc = subprocess.Popen([sys.executable, str(RUNNER / "agent_runner.py")], env=self.env, stdout=self.log, stderr=self.log)
        for _ in range(100):
            try:
                if self.call("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError((self.tmp / "log").read_text())

    def call(self, method: str, path: str, body: dict | None = None, user: str = "7", owner: bool | None = None, token: str = TOKEN):
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={
            "X-Mav-Runner-Token": token, "X-Mav-User": user, "Content-Type": "application/json", "X-Mav-Name": "Sam",
            **({"X-Mav-Owner": "1"} if (user == "7" if owner is None else owner) else {})})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=60) as r:
                raw = r.read()
                return r.status, json.loads(raw) if "json" in r.headers["Content-Type"] else raw.decode()
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def get(self, path: str, **kw):
        return self.call("GET", path, **kw)[1]

    def post(self, path: str, body: dict | None = None, **kw):
        return self.call("POST", path, body or {}, **kw)[1]

    def sign_in(self, provider: str = "claude", user: str = "7") -> dict:
        flow = self.post(f"/auth/{provider}/start", user=user)
        if provider == "claude":
            return self.post("/auth/claude/complete", {"flow_id": flow["flow_id"], "code": "good-code#abc"}, user=user)
        (self.dir / "users" / user / "codex" / "approved").write_text("")
        for _ in range(100):
            st = self.post("/auth/codex/complete", {"flow_id": flow["flow_id"]}, user=user)
            if st["status"] == "connected":
                return st
            time.sleep(0.1)
        raise RuntimeError(st)

    def run(self, prompt: str, provider: str = "claude", user: str = "7", **extra) -> dict:
        """One run to its end: {text, events, last}."""
        res = self.post("/runs/start", {"provider": provider, "prompt": prompt, **extra}, user=user)
        if not res.get("ok"):
            return res
        return self.follow(res["id"], user)

    def follow(self, rid: str, user: str = "7") -> dict:
        events = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:]))
                  for b in self.get(f"/runs/{rid}/stream", user=user).split("\n\n") if b.startswith("event: ")]
        return {"id": rid, "events": events, "last": events[-1][1], "kind": events[-1][0], "ok": True,
                "text": "".join(d["delta"] for e, d in events if e == "delta"), "tools": [d for e, d in events if e == "tool"]}

    def stop(self) -> None:
        self.proc.terminate()
        self.proc.wait(10)

    def close(self) -> None:
        self.stop()
        self.log.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
