"""The two command-line agents: installing them, signing in, their models, how
a run is started and how what they print becomes Mav's events.

They are the official programs, unmodified, and each person signs in to them
with their own subscription, on the provider's own page. The runner passes on
the address to open and the code to type; the credentials are written by the
CLI itself in that person's home, and the runner never reads them.

Part of the agent runner (see agent_runner.py).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import platform
import re
import secrets
import shutil
import signal
import subprocess
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import ar_core
import ar_sandbox
from ar_core import RunnerError, now

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[@-_]")
FLOW_TTL = 15 * 60
CHECK_EVERY = 600
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SANDBOX_MODES = ("read_only", "workspace_write", "full_auto")
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,99}")
REGISTRY = os.environ.get("MAV_NPM_REGISTRY", "https://registry.npmjs.org").rstrip("/")


def _clip(value, limit: int = 4000) -> str:
    if value in (None, "", {}, []):
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    value = value.strip()
    return value if len(value) <= limit else value[:limit].rstrip() + f"\n… ({len(value) - limit} more characters)"


def error_kind(text: str) -> str:
    """What a CLI's error message is about, so that the app can offer the way
    out: sign in again, another model, or Mav itself."""
    t = text.lower()
    if re.search(r"usage limit|limit reached|hit your .{0,20}limit|rate.?limit|quota|too many requests|\b429\b|out of credits", t):
        return "quota"
    if re.search(r"not logged in|log ?in (again|expired|reached)|login (expired|reached)|/login|sign.?in (again|has expired)"
                 r"|invalid api key|authentication|unauthorized|\b401\b|token (has )?expired|refresh token", t):
        return "auth"
    if re.search(r"model.{0,80}(not (found|exist|supported|available)|does not exist|unknown|invalid|no access)"
                 r"|(unknown|invalid|unsupported) model|issue with the selected model", t):
        return "model"
    if re.search(r"overloaded|unavailable|\b5\d\d\b|could not connect|connection|timed out|network", t):
        return "unavailable"
    return "error"


class Adapter:
    id = ""
    name = ""
    version = ""      # the version tested with Mav; the owner may take a newer one
    package = ""
    binary = ""       # inside the package
    credentials: tuple[str, ...] = ()  # relative to the home, removed on disconnect
    needs_code = False  # the person brings a code back from the sign-in page
    # What the flow shows is only passed on when it points at the provider.
    login_hosts: tuple[str, ...] = ()
    seeds: list[dict] = []

    # -- where it lives --------------------------------------------------
    @property
    def folder(self) -> Path:
        return ar_core.ROOT / "cli" / self.id

    def installed(self) -> str:
        """The version in use, "" when it is not installed."""
        try:
            version = (self.folder / "current").read_text().strip()
        except OSError:
            return ""
        return version if version and (self.folder / version / self.binary).is_file() else ""

    def program(self) -> tuple[str, list]:
        """(path inside the box, binds that put it there)."""
        version = self.installed()
        if not version:
            raise RunnerError(409, f"{self.name} is not installed yet.", kind="not_installed")
        return f"/opt/{self.id}/{self.binary}", [(self.folder / version, f"/opt/{self.id}", False)]

    def home(self, user: str) -> Path:
        home = ar_core.user_dir(user, self.id)
        ar_core.real_dir(home / self.config_dir)
        return home

    config_dir = ""

    # -- to override -----------------------------------------------------
    def dist(self, version: str) -> str:
        """The registry path of the native build for this machine."""
        raise NotImplementedError

    def environment(self) -> dict:
        return {}

    def login(self) -> list[str]:
        raise NotImplementedError

    def logout(self) -> list[str]:
        raise NotImplementedError

    def check(self, user: str) -> tuple[bool, str]:
        """(signed in with a subscription, what to call the account)."""
        raise NotImplementedError

    def read_login(self, text: str) -> dict:
        """{url, code} found in what the sign-in printed so far."""
        raise NotImplementedError

    def argv(self, opts: dict) -> list[str]:
        raise NotImplementedError

    def parser(self) -> "Parser":
        raise NotImplementedError

    def discover_models(self) -> list[dict]:
        return []

    def call(self, user: str, args: list[str], timeout: float = 40) -> tuple[int, str]:
        prog, binds = self.program()
        code, out, err = ar_sandbox.run([prog, *args], home=self.home(user), binds=binds,
                                        environment=self.environment(), timeout=timeout)
        return code, ANSI.sub("", out + err)

    def _url(self, text: str) -> str:
        for url in re.findall(r"https://[^\s\"'<>]+", text):
            host = url[8:].split("/")[0].lower()
            if any(host == h or host.endswith("." + h) for h in self.login_hosts):
                return url
        return ""


class Parser:
    """Turns a CLI's JSON lines into Mav's events: ("text", str) words of the
    answer, ("tool", {...}) a step, ("session", id), ("model", name)."""

    def __init__(self) -> None:
        self.text = ""
        self.error = ""
        self.finished = False
        self.usage: dict = {}
        self._started: dict[str, dict] = {}

    def feed(self, event: dict) -> list[tuple[str, object]]:
        raise NotImplementedError

    def _say(self, words: str) -> list:
        self.text += words
        return [("text", words)] if words else []

    def _paragraph(self) -> list:
        return self._say("\n\n") if self.text and not self.text.endswith("\n\n") else []

    def _tool(self, key: str, status: str, **fields) -> list:
        entry = self._started.setdefault(key, {"id": key, "start": int(time.time() * 1000)})
        entry.update({k: v for k, v in fields.items() if v not in (None, "")}, status=status)
        if status in ("completed", "error"):
            entry["end"] = int(time.time() * 1000)
        return [("tool", dict(entry))]


# ------------------------------------------------------------------- Claude
class ClaudeParser(Parser):
    NAMES = {"Bash": "bash", "Read": "read", "Edit": "edit", "MultiEdit": "edit", "Write": "write",
             "NotebookEdit": "edit", "Grep": "grep", "Glob": "glob", "WebFetch": "webfetch",
             "WebSearch": "websearch", "Task": "task", "Agent": "task"}

    def __init__(self) -> None:
        super().__init__()
        self._streamed = False

    def feed(self, event: dict) -> list:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            return [("session", str(event.get("session_id") or "")), ("model", str(event.get("model") or ""))]
        if event.get("parent_tool_use_id"):
            return []  # what a sub-agent says to the agent, not to the person
        if kind == "stream_event":
            ev = event.get("event") or {}
            if ev.get("type") == "content_block_start" and (ev.get("content_block") or {}).get("type") == "text":
                return self._paragraph()
            delta = ev.get("delta") or {}
            if ev.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                self._streamed = True
                return self._say(str(delta.get("text") or ""))
            return []
        if kind == "assistant":
            out: list = []
            for block in (event.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and not self._streamed:
                    out += self._paragraph() + self._say(str(block.get("text") or ""))
                elif block.get("type") == "text":
                    self._streamed = False
                elif block.get("type") == "tool_use":
                    out += self._use(block)
            return out
        if kind == "user":
            out = []
            content = (event.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") != "tool_result":
                    continue
                body = block.get("content")
                if isinstance(body, list):
                    body = "\n".join(str(b.get("text") or "") for b in body if isinstance(b, dict))
                bad = bool(block.get("is_error"))
                out += self._tool(str(block.get("tool_use_id") or ""), "error" if bad else "completed",
                                  **{"error" if bad else "output": _clip(body)})
            return out
        if kind == "result":
            self.finished = True
            self.usage = event.get("usage") or {}
            if event.get("is_error") or str(event.get("subtype") or "success") != "success":
                errors = event.get("errors")
                self.error = str(event.get("result") or (errors[0] if isinstance(errors, list) and errors else "")
                                 or event.get("subtype") or "error")
            elif not self.text:
                return self._say(str(event.get("result") or ""))
        return []

    def _use(self, block: dict) -> list:
        name, inp = str(block.get("name") or "tool"), block.get("input") or {}
        detail = str(inp.get("file_path") or inp.get("pattern") or inp.get("query") or inp.get("url")
                     or inp.get("subagent_type") or "")
        if name == "Bash":
            shown = str(inp.get("command") or "")
            title = str(inp.get("description") or shown)
        else:
            shown, title = _clip(inp), detail
        return self._tool(str(block.get("id") or name), "running", name=self.NAMES.get(name, name),
                          detail=detail[:120], title=title[:200], input=_clip(shown))


class Claude(Adapter):
    id, name = "claude", "Claude Code"
    version = os.environ.get("MAV_CLAUDE_CODE_VERSION", "2.1.358")
    binary = "claude"
    config_dir = ".claude"
    credentials = (".claude/.credentials.json",)
    needs_code = True
    login_hosts = ("claude.ai", "claude.com", "anthropic.com")
    seeds = [
        {"id": "default", "label": "Claude Code's default"},
        {"id": "opus", "label": "Claude Opus"},
        {"id": "sonnet", "label": "Claude Sonnet"},
        {"id": "haiku", "label": "Claude Haiku"},
    ]
    # In "workspace" mode: the tools of the trade, without asking. Anything
    # else is refused (nobody is there to answer a question). The box holds in
    # every mode; this list keeps a run to the work it was given.
    COMMANDS = ("git", "gh", "glab", "ls", "cat", "head", "tail", "find", "grep", "rg", "sed", "awk", "sort", "uniq",
                "wc", "diff", "mkdir", "touch", "cp", "mv", "rm", "echo", "printf", "pwd", "cd", "test", "which",
                "jq", "make", "cmake", "node", "npm", "npx", "pnpm", "yarn", "bun", "deno", "tsc", "python",
                "python3", "pip", "pip3", "uv", "pytest", "ruff", "mypy", "go", "gofmt", "cargo", "rustc", "java",
                "mvn", "gradle", "./gradlew", "./mvnw", "ruby", "bundle", "php", "composer", "dotnet", "bash",
                "sh", "shellcheck", "terraform", "tofu", "ansible-lint", "ansible-playbook", "helm", "kustomize")
    READ_COMMANDS = ("git log", "git diff", "git show", "git status", "git blame", "git branch", "ls", "cat", "head",
                     "tail", "grep", "rg", "wc")

    def dist(self, version: str) -> str:
        return f"@anthropic-ai/claude-code-linux-{_arch()}/{version}"

    latest = "@anthropic-ai/claude-code/latest"

    def environment(self) -> dict:
        return {"DISABLE_AUTOUPDATER": "1"}

    def login(self) -> list[str]:
        return ["auth", "login", "--claudeai"]

    def logout(self) -> list[str]:
        return ["auth", "logout"]

    def read_login(self, text: str) -> dict:
        return {"url": self._url(text), "code": ""}

    def check(self, user: str) -> tuple[bool, str]:
        code, out = self.call(user, ["auth", "status", "--json"])
        try:
            st = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except ValueError:
            return False, ""
        if code != 0 or not st.get("loggedIn"):
            return False, ""
        # The person's subscription, never an API key.
        if "api" in str(st.get("authMethod") or "").lower():
            return False, ""
        plan = str(st.get("subscriptionType") or "")
        return True, " · ".join(x for x in (str(st.get("email") or ""), plan.capitalize()) if x) or "Claude subscription"

    def argv(self, opts: dict) -> list[str]:
        settings = {"attribution": {"commit": "", "pr": ""}, "includeCoAuthoredBy": False}
        out = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--settings", json.dumps(settings)]
        if opts.get("model"):
            out += ["--model", opts["model"]]
        if opts.get("fallback_model"):
            out += ["--fallback-model", opts["fallback_model"]]
        if opts.get("effort"):
            out += ["--effort", opts["effort"]]
        if opts.get("resume"):
            out += ["--resume", opts["resume"]]
        mode = opts["sandbox_mode"]
        if mode == "full_auto":
            return out + ["--dangerously-skip-permissions"]
        allowed = ["Read", "Grep", "Glob", "WebSearch", "WebFetch", "TodoWrite", "Task"]
        if mode == "read_only":
            allowed += [f"Bash({c}:*)" for c in self.READ_COMMANDS]
            return out + ["--permission-mode", "dontAsk", "--allowedTools", ",".join(allowed)]
        allowed += ["Edit", "Write", "NotebookEdit"] + [f"Bash({c}:*)" for c in self.COMMANDS]
        return out + ["--permission-mode", "acceptEdits", "--allowedTools", ",".join(allowed)]

    def parser(self) -> Parser:
        return ClaudeParser()


# -------------------------------------------------------------------- Codex
class CodexParser(Parser):
    def feed(self, event: dict) -> list:
        kind = str(event.get("type") or "")
        if kind == "thread.started":
            return [("session", str(event.get("thread_id") or ""))]
        if kind == "turn.completed":
            self.finished, self.error = True, ""
            self.usage = event.get("usage") or {}
        elif kind == "turn.failed":
            self.finished = True
            self.error = str((event.get("error") or {}).get("message") or "The turn failed.")
        elif kind == "error":
            # Also sent while it reconnects: only the end of the turn decides.
            self.error = str(event.get("message") or "error")
        elif kind.startswith("item."):
            return self._item(event.get("item") or {}, kind)
        return []

    def _item(self, item: dict, kind: str) -> list:
        what, key = item.get("type"), str(item.get("id") or "item")
        if what == "agent_message":
            return self._paragraph() + self._say(str(item.get("text") or "")) if kind == "item.completed" else []
        failed = item.get("status") in ("failed", "declined")
        status = "running" if kind != "item.completed" else "error" if failed else "completed"
        if what == "command_execution":
            cmd = str(item.get("command") or "")
            code = item.get("exit_code")
            if status == "completed" and code not in (None, 0):
                status = "error"
            out = _clip(item.get("aggregated_output")) if status != "running" else ""
            return self._tool(key, status, name="bash", title=cmd[:200], input=_clip(cmd),
                              **({"error": out or f"Exit code {code}"} if status == "error" else {"output": out}))
        if what == "file_change":
            changes = [c for c in item.get("changes") or [] if isinstance(c, dict)]
            paths = [str(c.get("path") or "") for c in changes]
            return self._tool(key, status, name="edit", detail=(paths or [""])[0][:120], title=", ".join(paths)[:200],
                              input="\n".join(f"{c.get('kind')}: {c.get('path')}" for c in changes))
        if what == "mcp_tool_call":
            return self._tool(key, status, name=f"{item.get('server')}_{item.get('tool')}",
                              input=_clip(item.get("arguments")), output=_clip(item.get("result")),
                              error=_clip((item.get("error") or {}).get("message") if isinstance(item.get("error"), dict) else ""))
        if what == "web_search":
            return self._tool(key, status, name="websearch", detail=str(item.get("query") or "")[:60],
                              input=str(item.get("query") or ""))
        if what == "todo_list":
            todo = "\n".join(f"[{'x' if t.get('completed') else ' '}] {t.get('text')}" for t in item.get("items") or [])
            return self._tool(key, status, name="todo", title="Plan", output=todo)
        return []


class Codex(Adapter):
    id, name = "codex", "Codex CLI"
    version = os.environ.get("MAV_CODEX_VERSION", "0.180.0")
    config_dir = ".codex"
    credentials = (".codex/auth.json",)
    login_hosts = ("openai.com", "chatgpt.com")
    seeds = [{"id": "default", "label": "Codex's default"}]
    latest = "@openai/codex/latest"

    @property
    def binary(self) -> str:  # type: ignore[override]
        triple = {"x64": "x86_64", "arm64": "aarch64"}[_arch()]
        return f"vendor/{triple}-unknown-linux-musl/bin/codex"

    def dist(self, version: str) -> str:
        return f"@openai/codex/{version}-linux-{_arch()}"

    def environment(self) -> dict:
        return {"CODEX_HOME": f"{ar_sandbox.HOME}/.codex"}

    # The subscription only, its credentials in the person's home.
    BASE = ("-c", 'forced_login_method="chatgpt"', "-c", 'cli_auth_credentials_store="file"')

    def login(self) -> list[str]:
        return ["login", "--device-auth", *self.BASE]

    def logout(self) -> list[str]:
        return ["logout"]

    def read_login(self, text: str) -> dict:
        url = self._url(text)
        code = re.search(r"\b[A-Z0-9]{4}-[A-Z0-9]{4,6}\b", text)
        return {"url": url if code else "", "code": code.group(0) if code else ""}

    def check(self, user: str) -> tuple[bool, str]:
        code, out = self.call(user, ["login", "status"])
        ok = code == 0 and "logged in" in out.lower() and "api key" not in out.lower()
        return ok, "ChatGPT subscription" if ok else ""

    _nested: dict = {}

    def _own_sandbox(self) -> bool:
        """Can Codex make its own sandbox inside ours? (Some kernels refuse a
        box in a box.) When it cannot, ours is the only one: it holds the same
        limits, only the agent's own home is no longer protected from it."""
        version = self.installed()
        if version not in self._nested:
            prog, binds = self.program()
            code, _, _ = ar_sandbox.run([prog, "sandbox", "-c", 'sandbox_mode="read-only"', "--", "true"],
                                        binds=binds, environment={"CODEX_HOME": "/tmp"}, cwd="/", timeout=20)
            self._nested[version] = code == 0
        return self._nested[version]

    def argv(self, opts: dict) -> list[str]:
        def setting(key: str, value) -> list[str]:
            return ["-c", f"{key}={json.dumps(value)}"]

        mode = opts["sandbox_mode"]
        out = ["exec", *self.BASE, *setting("approval_policy", "never")]
        if mode == "full_auto" or not self._own_sandbox():
            out += setting("sandbox_mode", "danger-full-access")
        elif mode == "read_only":
            out += setting("sandbox_mode", "read-only")
        else:
            # Codex keeps .git read only unless told otherwise: it has to commit
            # on its branch, and reach the Git server.
            out += (setting("sandbox_mode", "workspace-write")
                    + setting("sandbox_workspace_write.network_access", True)
                    + (setting("sandbox_workspace_write.writable_roots", [f"{opts['cwd']}/.git"]) if opts.get("git") else []))
            out += setting("shell_environment_policy.ignore_default_excludes", True)
        if opts.get("model"):
            out += setting("model", opts["model"])
        if opts.get("effort"):
            out += setting("model_reasoning_effort", opts["effort"])
        # The common AGENTS.md may be longer than what Codex reads by default.
        out += setting("project_doc_max_bytes", 512 * 1024)
        out += ["--json", "--skip-git-repo-check"]
        return out + (["resume", opts["resume"], "-"] if opts.get("resume") else ["-"])

    def parser(self) -> Parser:
        return CodexParser()

    def discover_models(self) -> list[dict]:
        """The models this version of Codex knows, from Codex itself."""
        prog, binds = self.program()
        _, out, _ = ar_sandbox.run([prog, "debug", "models"], binds=binds, environment={"CODEX_HOME": "/tmp"},
                                   cwd="/", timeout=30)
        found = []
        for m in (json.loads(out) or {}).get("models") or []:
            if m.get("visibility") == "list" and MODEL_RE.fullmatch(str(m.get("slug") or "")):
                efforts = [e.get("effort") for e in m.get("supported_reasoning_levels") or [] if e.get("effort") in EFFORTS]
                found.append({"id": m["slug"], "label": str(m.get("display_name") or m["slug"])[:60], "efforts": efforts})
        return found


ADAPTERS: dict[str, Adapter] = {"claude": Claude(), "codex": Codex()}


def adapter(provider: str) -> Adapter:
    found = ADAPTERS.get(provider)
    if not found:
        raise RunnerError(404, "Unknown agent.")
    return found


def _arch() -> str:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    raise RunnerError(400, f"There is no build of the agents for this processor ({machine}).")


# --------------------------------------------------------------- installing
_installing: dict[str, dict] = {}
_install_lock = threading.Lock()


def install(provider: str, version: str = "") -> dict:
    """Fetch the official build from the npm registry (a plain archive: no
    Node needed), check it, unpack it, and switch to it. In the background:
    these archives weigh a hundred megabytes."""
    a = adapter(provider)
    if version and version != "latest" and not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise RunnerError(400, "Give a version like 1.2.3, or latest.")
    with _install_lock:
        if (_installing.get(provider) or {}).get("running"):
            return {"ok": True, "installing": True}
        _installing[provider] = {"running": True, "error": ""}

    def work() -> None:
        error = ""
        try:
            _install(a, version)
        except RunnerError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001
            error = f"Could not install {a.name}: {exc}"[:300]
        _installing[provider] = {"running": False, "error": error}

    threading.Thread(target=work, name=f"install-{provider}", daemon=True).start()
    return {"ok": True, "installing": True}


def _fetch(url: str, timeout: float = 60) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def _install(a: Adapter, version: str) -> None:
    version = version or a.version
    if version == "latest":
        version = str(json.loads(_fetch(f"{REGISTRY}/{a.latest}"))["version"])
    dist = json.loads(_fetch(f"{REGISTRY}/{a.dist(version)}"))["dist"]
    algo, _, expected = str(dist["integrity"]).partition("-")
    if algo != "sha512" or not str(dist["tarball"]).startswith(REGISTRY + "/"):
        raise RunnerError(502, "The registry's answer cannot be checked: nothing was installed.")
    data = _fetch(dist["tarball"], timeout=600)
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != expected:
        raise RunnerError(502, "The download does not match its checksum: nothing was installed.")
    folder = ar_core.private_dir(a.folder)
    tmp = folder / f".new-{secrets.token_hex(4)}"
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            tar.extractall(tmp, filter="data")
        if not (tmp / "package" / a.binary).is_file():
            raise RunnerError(502, "The archive does not hold the program: nothing was installed.")
        os.chmod(tmp / "package" / a.binary, 0o755)
        target = folder / version
        if target.exists() and a.installed() != version:
            shutil.rmtree(target)
        if not target.exists():
            os.rename(tmp / "package", target)
        previous = a.installed()
        ar_core.atomic_write(folder / "current", version)
        for old in folder.iterdir():  # keep the one before: a run may be using it
            if old.is_dir() and old.name not in (version, previous) and not old.name.startswith("."):
                shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _models_cache.clear()


# ------------------------------------------------------------------- models
_models_cache: dict[tuple, list] = {}


def catalog() -> dict:
    """models.json: a list the owner may edit, never hard-coded in the app."""
    path = ar_core.ROOT / "models.json"
    try:
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    data = {p: a.seeds for p, a in ADAPTERS.items()}
    ar_core.atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))
    return data


def models(provider: str) -> list[dict]:
    """The owner's list, then what the installed CLI says it knows."""
    a = adapter(provider)
    listed = [m for m in catalog().get(provider) or [] if isinstance(m, dict) and m.get("id")]
    key = (provider, a.installed())
    if key[1] and key not in _models_cache:
        try:
            _models_cache[key] = a.discover_models()
        except Exception:  # noqa: BLE001 — a list to pick from, not worth an error
            _models_cache[key] = []
    known = {m["id"] for m in listed}
    return listed + [m for m in _models_cache.get(key, []) if m["id"] not in known]


def save_models(provider: str, items) -> list[dict]:
    adapter(provider)
    clean = []
    for m in items if isinstance(items, list) else []:
        mid = str((m or {}).get("id") or "").strip() if isinstance(m, dict) else ""
        if not MODEL_RE.fullmatch(mid):
            raise RunnerError(400, f"“{mid[:40]}” is not a model name.")
        clean.append({"id": mid, "label": str(m.get("label") or mid)[:60]})
    if not any(m["id"] == "default" for m in clean):
        clean.insert(0, ADAPTERS[provider].seeds[0])
    data = {**catalog(), provider: clean[:60]}
    ar_core.atomic_write(ar_core.ROOT / "models.json", json.dumps(data, indent=2, ensure_ascii=False))
    return models(provider)


# ----------------------------------------------------------------- sign-in
def set_status(user: str, provider: str, status: str, account: str | None = None, error: str = "") -> None:
    t = now()
    ar_core.execute(
        "INSERT INTO agent_connections (user_id, provider, status, account_label, error, changed_at, connected_at, last_check_at) "
        "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id, provider) DO UPDATE SET "
        "changed_at=CASE WHEN status=excluded.status THEN changed_at ELSE excluded.changed_at END, "
        "connected_at=CASE WHEN excluded.status='connected' AND status!='connected' THEN excluded.connected_at ELSE connected_at END, "
        "status=excluded.status, error=excluded.error, last_check_at=excluded.last_check_at, "
        "account_label=COALESCE(?, account_label)",
        (user, provider, status, account or "", error, t, t if status == "connected" else None, t, account))


class Flow:
    """One sign-in in progress: the CLI's own command, waiting."""

    def __init__(self, user: str, a: Adapter):
        self.id = secrets.token_urlsafe(12)
        self.user, self.a = user, a
        self.started = time.time()
        self.output = ""
        self.url = self.code = ""
        self.ready = threading.Event()   # the address is known, or it ended
        self.ended = threading.Event()
        self.proc: subprocess.Popen | None = None
        prog, binds = a.program()
        self._cmd = ar_sandbox.command([prog, *a.login()], home=a.home(user), binds=binds)

    def start(self) -> None:
        threading.Thread(target=self._read, daemon=True).start()
        timer = threading.Timer(FLOW_TTL, self.stop)
        timer.daemon = True
        timer.start()

    def _read(self) -> None:
        # Started by the thread that follows it: the box ends with the thread
        # that made it (--die-with-parent), and a request's thread is short.
        self.proc = subprocess.Popen(
            self._cmd, env=ar_sandbox.env(self.a.environment()), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, start_new_session=True)
        fd = self.proc.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            self.output = (self.output + ANSI.sub("", chunk.decode("utf-8", "replace")))[-20000:]
            if not self.url:
                found = self.a.read_login(self.output)
                # The end of an address may still be on its way: it is whole
                # once something follows it.
                if found["url"] and re.search(re.escape(found["url"]) + r"\s", self.output):
                    self.url, self.code = found["url"], found["code"]
                    set_status(self.user, self.a.id, "pending_user")
                    self.ready.set()
        self.proc.wait()
        self._finish()

    def _finish(self) -> None:
        """The command ended: the CLI itself says whether it worked."""
        try:
            if FLOWS.get((self.user, self.a.id)) is not self:
                return  # taken over by a newer sign-in, or cancelled
            if self.proc.returncode == 0:
                set_status(self.user, self.a.id, "verifying")
                ok, account = self.a.check(self.user)
                if ok:
                    set_status(self.user, self.a.id, "connected", account)
                    return
            lines = [re.sub(r"\(?https?://\S+", "", x).strip() for x in self.output.splitlines()]
            lines = [x for x in lines if x]
            why = ar_core.Redactor().clean(lines[-1])[-240:] if lines else ""
            why = why.split("prompted > ")[-1]
            if time.time() - self.started >= FLOW_TTL:
                why = "The sign-in was not finished in time."
            set_status(self.user, self.a.id, "error", error=why or "The sign-in did not go through.")
        finally:
            if FLOWS.get((self.user, self.a.id)) is self:
                FLOWS.pop((self.user, self.a.id), None)
            self.ready.set()
            self.ended.set()

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.proc.pid, signal.SIGKILL)

    def view(self) -> dict:
        return {"flow_id": self.id, "url": self.url, "code": self.code, "needs_code": self.a.needs_code,
                "expires_at": int(self.started + FLOW_TTL)}


FLOWS: dict[tuple[str, str], Flow] = {}


def connect_start(user: str, provider: str) -> dict:
    a = adapter(provider)
    ar_sandbox.require()
    a.program()
    cancel_flow(user, provider)
    set_status(user, provider, "starting")
    flow = Flow(user, a)
    FLOWS[(user, provider)] = flow
    flow.start()
    flow.ready.wait(40)
    if not flow.url:
        flow.stop()
        flow.ended.wait(5)
        st = connection(user, provider)
        raise RunnerError(502, st.get("error") or f"{a.name} did not give a sign-in page. Try again in a moment.")
    return {"ok": True, "status": "pending_user", **flow.view()}


def connect_complete(user: str, provider: str, flow_id: str, code: str) -> dict:
    """Hand over the code the person brought back, or just ask how it goes."""
    flow = FLOWS.get((user, provider))
    if flow is None:
        return {"ok": True, **connection(user, provider)}
    if flow_id and flow_id != flow.id:
        raise RunnerError(409, "Another sign-in was started since: use its page.")
    code = (code or "").strip()
    if code:
        if not flow.a.needs_code:
            raise RunnerError(400, "Type the code on the provider's page, not here.")
        if not re.fullmatch(r"[A-Za-z0-9_\-.~#=+/%&]{4,2000}", code):
            raise RunnerError(400, "That does not look like the code: copy it whole.")
        set_status(user, provider, "verifying")
        try:
            flow.proc.stdin.write(code.encode() + b"\n")
            flow.proc.stdin.flush()
        except OSError as exc:
            raise RunnerError(409, "This sign-in is over: start again.") from exc
        flow.ended.wait(60)
    st = connection(user, provider)
    if code and st["status"] == "error":
        raise RunnerError(400, st["error"])
    return {"ok": True, **st}


def cancel_flow(user: str, provider: str) -> None:
    flow = FLOWS.pop((user, provider), None)
    if flow:
        flow.stop()
        flow.ended.wait(5)


def disconnect(user: str, provider: str) -> dict:
    """Sign out: the CLI's own way (it also revokes), then its files for sure.
    The workspaces and the history stay."""
    a = adapter(provider)
    cancel_flow(user, provider)
    with contextlib.suppress(RunnerError):
        a.call(user, a.logout(), timeout=30)
    home = a.home(user)  # its config folder is a real one (never a symlink)
    for rel in a.credentials:
        with contextlib.suppress(FileNotFoundError):
            (home / rel).unlink()
    set_status(user, provider, "disconnected", "")
    return {"ok": True, **connection(user, provider)}


def verify(user: str, provider: str) -> dict:
    a = adapter(provider)
    ok, account = a.check(user)
    known = connection(user, provider)["status"]
    if ok:
        set_status(user, provider, "connected", account)
    elif known in ("connected", "expired"):
        set_status(user, provider, "expired", error="The sign-in has expired.")
    return connection(user, provider)


def connection(user: str, provider: str) -> dict:
    r = ar_core.row("SELECT * FROM agent_connections WHERE user_id=? AND provider=?", (user, provider)) or {}
    return {"status": r.get("status") or "disconnected", "account": r.get("account_label") or "",
            "error": r.get("error") or "", "changed_at": r.get("changed_at"),
            "connected_at": r.get("connected_at"), "last_check_at": r.get("last_check_at")}


_checking: set = set()


def view(user: str, refresh: bool = False) -> list[dict]:
    """What the app shows of each agent. A sign-in checked long ago is checked
    again on the side; `refresh` waits for it."""
    out = []
    for p, a in ADAPTERS.items():
        version = a.installed()
        st = connection(user, p)
        if version and st["status"] == "connected":
            if refresh:
                st = verify(user, p)
            elif now() - (st["last_check_at"] or 0) > CHECK_EVERY and (user, p) not in _checking:
                _checking.add((user, p))

                def check(p=p):
                    try:
                        verify(user, p)
                    except Exception:  # noqa: BLE001 — a check on the side
                        pass
                    finally:
                        _checking.discard((user, p))

                threading.Thread(target=check, daemon=True).start()
        work = _installing.get(p) or {}
        flow = FLOWS.get((user, p))
        out.append({"id": p, "agent": ar_core.AGENT_OF[p], "name": a.name, "version": version,
                    "tested_version": a.version, "installing": bool(work.get("running")),
                    "install_error": work.get("error") or "", **st,
                    **({} if version else {"status": "not_installed"}),
                    **({"flow": flow.view()} if flow and flow.url else {})})
    return out
