"""Runs: one task given to one agent, from its settings to its last word.

Part of the agent runner (see agent_runner.py).
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import ar_cli
import ar_core
import ar_git
import ar_sandbox
import ar_usage
from ar_core import PROVIDERS, RunnerError, now

MAX_RUNS = int(os.environ.get("MAV_AGENT_MAX_RUNS", "4"))
MAX_RUNS_PER_USER = int(os.environ.get("MAV_AGENT_MAX_RUNS_PER_USER", "2"))
MIN_TIMEOUT = int(os.environ.get("MAV_AGENT_MIN_TIMEOUT", "30"))
KEEP_LOGS = 200  # runs whose log is kept, per person
AGENTS_MD_MAX = 256 * 1024
MAX_PROMPT = 400_000
MAX_FILES = 20 * 1024 * 1024

DEFAULTS = {"enabled": True, "model": "default", "fallback_model": "", "reasoning_effort": "medium",
            "sandbox_mode": "workspace_write", "timeout_s": 300, "max_output_mb": 10, "workspace": ""}


# --------------------------------------------------------------- settings
def _clean_settings(provider: str, data: dict) -> dict:
    out: dict = {}
    for key, value in (data or {}).items():
        if key == "enabled":
            out[key] = bool(value)
        elif key in ("model", "fallback_model"):
            value = str(value or "").strip()
            if value and not ar_cli.MODEL_RE.fullmatch(value):
                raise RunnerError(400, f"“{value[:40]}” is not a model name.")
            out[key] = value or ("default" if key == "model" else "")
        elif key == "reasoning_effort":
            if value not in ("", *ar_cli.EFFORTS):
                raise RunnerError(400, "Unknown reasoning effort.")
            out[key] = value
        elif key == "sandbox_mode":
            if value not in ar_cli.SANDBOX_MODES:
                raise RunnerError(400, "Unknown mode.")
            out[key] = value
        elif key in ("timeout_s", "max_output_mb"):
            low, high = (MIN_TIMEOUT, 4 * 3600) if key == "timeout_s" else (1, 100)
            try:
                out[key] = max(low, min(int(value), high))
            except (TypeError, ValueError) as exc:
                raise RunnerError(400, "Give a number.") from exc
        elif key == "workspace":
            out[key] = ":".join(ar_git.parse_workspace(value)) if value else ""
        else:
            raise RunnerError(400, f"Unknown setting: {str(key)[:40]}")
    ar_cli.adapter(provider)
    return out


def _stored(user: str, provider: str) -> dict:
    r = ar_core.row("SELECT settings FROM agent_settings WHERE user_id=? AND provider=?", (user, provider))
    return json.loads(r["settings"]) if r else {}


def settings(user: str, provider: str) -> dict:
    """The person's own choices, over the owner's for everybody, over Mav's."""
    return {**DEFAULTS, **_stored("*", provider), **_stored(user, provider)}


def save_settings(user: str, provider: str, data: dict, everybody: bool = False) -> dict:
    clean = _clean_settings(provider, data)
    who = "*" if everybody else user
    if everybody:
        clean.pop("workspace", None)  # a repository is somebody's
    merged = {**_stored(who, provider), **clean}
    ar_core.execute("INSERT INTO agent_settings (user_id, provider, settings, updated_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(user_id, provider) DO UPDATE SET settings=excluded.settings, updated_at=excluded.updated_at",
                    (who, provider, json.dumps(merged), now()))
    return settings(user, provider)


# --------------------------------------------------------------- AGENTS.md
FIRST_AGENTS_MD = """# Common instructions

Every agent (Claude Code, Codex) reads this before the repository's own rules.

- Answer in the language of the request.
- Read the repository's documentation before changing anything.
- Make the smallest change that does the job, in the style of the code around it.
- Run the project's tests after a change, and say plainly what was not checked.
"""


def _agents_base() -> str:
    """Mav's own global AGENTS.md, synced by the web app. Before the first
    sync (or in tests), the small built-in common text is the base."""
    path = ar_core.ROOT / "AGENTS.base.md"
    try:
        return path.read_text("utf-8")
    except OSError:
        return FIRST_AGENTS_MD


def _agents_extra() -> str:
    try:
        return (ar_core.ROOT / "AGENTS.md").read_text("utf-8")
    except OSError:
        return ""


def _agents_combined(base: str, extra: str) -> str:
    parts = [x.strip() for x in (base, extra) if x and x.strip()]
    return "\n\n".join(parts) + "\n" if parts else ""


def agents_md() -> dict:
    base, extra = _agents_base(), _agents_extra()
    extra_path = ar_core.ROOT / "AGENTS.md"
    base_path = ar_core.ROOT / "AGENTS.base.md"
    stamps = [x.stat().st_mtime for x in (extra_path, base_path) if x.is_file()]
    history = ar_core.ROOT / "AGENTS.md.history"
    versions = sorted((int(p.stem) for p in history.glob("*.md") if p.stem.isdigit()), reverse=True)
    return {"text": _agents_combined(base, extra), "base_text": base, "extra_text": extra,
            "updated_at": int(max(stamps)) if stamps else 0, "max_bytes": AGENTS_MD_MAX,
            "updated_by": ar_core.get_global("agents_md_by"), "versions": versions}


def agents_md_version(stamp) -> dict:
    path = ar_core.ROOT / "AGENTS.md.history" / f"{int(stamp)}.md"
    if not path.is_file():
        raise RunnerError(404, "That version is not kept any more.")
    extra = path.read_text("utf-8")
    return {"text": _agents_combined(_agents_base(), extra), "extra_text": extra, "base_text": _agents_base()}


def save_agents_md(text, author: str) -> dict:
    """Save the extra instructions; Mav's global AGENTS.md is the base."""
    if not isinstance(text, str):
        raise RunnerError(400, "Text required.")
    if len(text.encode()) > AGENTS_MD_MAX:
        raise RunnerError(413, f"Keep it under {AGENTS_MD_MAX // 1024} KB.")
    before = _agents_extra()
    if before != text:
        history = ar_core.private_dir(ar_core.ROOT / "AGENTS.md.history")
        ar_core.atomic_write(history / f"{int(time.time() * 1000)}.md", before)
        for old in sorted(history.glob("*.md"))[:-20]:
            old.unlink(missing_ok=True)
        ar_core.atomic_write(ar_core.ROOT / "AGENTS.md", text)
        ar_core.set_global("agents_md_by", author)
    return agents_md()


def save_agents_md_base(text) -> dict:
    """Mav's global AGENTS.md, pushed by the web app; the runner only stores it."""
    if not isinstance(text, str):
        raise RunnerError(400, "Text required.")
    if len(text.encode()) > AGENTS_MD_MAX:
        raise RunnerError(413, f"Keep it under {AGENTS_MD_MAX // 1024} KB.")
    path = ar_core.ROOT / "AGENTS.base.md"
    if _agents_base() != text:
        ar_core.atomic_write(path, text)
    # The old built-in default becomes empty once Mav has its own rules.
    extra = ar_core.ROOT / "AGENTS.md"
    try:
        if extra.is_file() and extra.read_text("utf-8") == FIRST_AGENTS_MD:
            extra.unlink()
    except OSError:
        pass
    return agents_md()


def _mcp_servers() -> dict:
    """The MCP tools the host makes available to an agent, when configured.

    The web app copies the Proxmox connection's environment into the runner's
    access folder; SSH needs only the keys copied into the agent's home.
    """
    servers: dict = {}
    prox = ar_sandbox.ACCESS / "proxmox.json"
    if prox.is_file():
        try:
            env = json.loads(prox.read_text("utf-8"))
        except (OSError, ValueError):
            env = {}
        if isinstance(env, dict) and env:
            servers["proxmox"] = {"command": "npx", "args": ["-y", "@bldg-7/proxmox-mcp"],
                                  "env": {str(k): str(v) for k, v in env.items()}}
    if (ar_sandbox.ACCESS / "ssh").is_dir():
        servers["ssh"] = {"command": "npx", "args": ["-y", "mcp-server-ssh"]}
    return servers


def _copy_access(home: Path) -> dict:
    """Put the host tools the owner allowed into this agent's home; return the
    environment that points at them (KUBECONFIG). The sandbox still decides
    what exists; this only makes those copies visible inside it."""
    src = ar_sandbox.ACCESS
    env: dict[str, str] = {}
    if not src.is_dir():
        return env
    kube = src / "kube" / "config"
    if kube.is_file():
        dst = home / ".kube" / "config"
        dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(kube, dst)
        dst.chmod(0o600)
        env["KUBECONFIG"] = f"{ar_sandbox.HOME}/.kube/config"
    ssh = src / "ssh"
    if ssh.is_dir():
        dst = home / ".ssh"
        dst.mkdir(mode=0o700, parents=True, exist_ok=True)
        for f in ssh.iterdir():
            if f.is_file():
                to = dst / f.name
                shutil.copyfile(f, to)
                to.chmod(0o600)
    return env


def _write_mcp(folder: Path, home: Path, provider: str) -> str:
    """Write the MCP configuration each CLI reads; return Claude's file (to
    pass with --mcp-config), or "" when there is nothing to add."""
    servers = _mcp_servers()
    if not servers:
        return ""
    if provider == "claude":
        path = folder / "mcp.json"
        ar_core.atomic_write(path, json.dumps({"mcpServers": servers}, ensure_ascii=False))
        return f"{ar_sandbox.RUN}/mcp.json"
    # Codex reads config.toml in its own home.
    lines: list[str] = []
    for name, srv in servers.items():
        lines += [f"[mcp_servers.{name}]", f"command = {json.dumps(srv['command'])}",
                  "args = [" + ", ".join(json.dumps(a) for a in srv["args"]) + "]"]
        if srv.get("env"):
            lines += ["env = { " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in srv["env"].items()) + " }"]
        lines.append("")
    cfg = home / ".codex" / "config.toml"
    cfg.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    ar_core.atomic_write(cfg, "\n".join(lines))
    return ""


def _instructions(provider: str, ws: dict | None, folder: Path | None, branch: str, mode: str, given: list[dict]) -> str:
    """What the agent reads first: the common file, then this run's facts. It
    goes in the agent's home, not in the repository: both CLIs read it there
    before the repository's own rules, and it never ends up in a commit."""
    parts = [agents_md()["text"].strip(), "# This run, started from Mav"]
    facts = ["- Nobody can answer a question while you work: decide, and say what you decided."]
    if mode == "read_only":
        facts.append("- Read only: you cannot change any file. Explain, or propose the change as a diff.")
    if ws:
        facts.append(f"- Repository: {ws['repo']} ({ar_git.base_url(ws['provider'])}). Branch: {branch or ws['default_branch']}.")
        mine = next((g for g in given if g["provider"] == ws["provider"] and ws["repo"] in g["repos"]), None)
        if mode != "read_only":
            facts.append("- Commit your work on this branch, never on the default branch. Commits are the person's: no mention "
                         "of a tool, no Co-Authored-By line.")
        if mine and mine["mode"] == "write" and mode != "read_only":
            var = "GITHUB_TOKEN" if ws["provider"] == "github" else "GITLAB_TOKEN"
            what = "pull request" if ws["provider"] == "github" else "merge request"
            tool = "gh" if ws["provider"] == "github" else "glab"
            api = "https://api.github.com" if ws["provider"] == "github" else f"{ar_git.gitlab_url()}/api/v4"
            facts.append(f"- You may push this branch and open a {what} (`{tool}` when it is installed, else the API, {api}, with "
                         f"${var}). Never force push, never delete a branch, never change CI variables, members, tokens or "
                         "runners. Never print a token.")
        else:
            facts.append("- You cannot write on the server: do not push. The person will see the diff.")
    for g in given:
        var = "GITHUB_TOKEN" if g["provider"] == "github" else "GITLAB_TOKEN"
        facts.append(f"- ${var} opens {', '.join(g['repos'])} on {g['url']}" + (
            "." if g["mode"] == "write" else ", to read only (issues, merge requests, code). It cannot change anything there."))
    parts.append("\n".join(facts))
    # Claude Code reads CLAUDE.md, Codex reads AGENTS.md: a repository that has
    # only one of them is understood by both.
    if ws and folder:
        own, other = ("CLAUDE.md", "AGENTS.md") if provider == "claude" else ("AGENTS.md", "CLAUDE.md")
        if not ar_core.read_untrusted(folder / own, 1):
            text = ar_core.read_untrusted(folder / other, 64 * 1024).strip()
            if text:
                parts.append(f"# The repository's own rules ({other})\n\n{text}")
    return "\n\n".join(p for p in parts if p) + "\n"


# --------------------------------------------------------------------- runs
class Run:
    def __init__(self, user: str, provider: str, opts: dict):
        self.id = secrets.token_hex(16)
        self.user, self.provider, self.opts = user, provider, opts
        self.status = "running"
        self.events: list[tuple[str, dict]] = []
        self.error = self.error_kind = ""
        self.session = self.branch = self.model = ""
        self.text = ""
        self.tools = 0
        self.exit_code: int | None = None
        self.usage: dict = {}  # tokens this run spent, as the CLI reported them
        self.started = time.time()
        self.stop_reason = ""
        self.proc: subprocess.Popen | None = None
        self.cv = threading.Condition()
        self.redactor = ar_core.Redactor()
        self.size = 0
        self.truncated = False
        self.log = ar_core.user_dir(user, "runs") / f"{self.id}.jsonl"

    # -- what people see -------------------------------------------------
    def emit(self, event: str, data: dict) -> None:
        data = self.redactor.deep(data)
        line = json.dumps([event, data], ensure_ascii=False)
        last = event in ("done", "error")
        with self.cv:
            self.size += len(line)
            if self.size > self.opts["max_output_mb"] * 1024 * 1024 and not last:
                if self.truncated:
                    return
                self.truncated = True
                event, data = "notice", {"text": "The output is longer than its limit: the rest is not shown."}
                line = json.dumps([event, data])
            self.events.append((event, data))
            with open(self.log, "a", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
                fh.write(line + "\n")
            self.cv.notify_all()

    def say(self, words: str) -> None:
        if words:
            self.text += words
            self.emit("delta", {"delta": words})

    def follow(self, seq: int = 0, beat: float = 15.0):
        """The events from `seq` on, then live ones; None now and then."""
        while True:
            with self.cv:
                if seq >= len(self.events) and self.status == "running":
                    self.cv.wait(beat)
                batch, over = self.events[seq:], self.status != "running"
            seq += len(batch)
            yield from batch
            if not batch:
                if over:
                    return
                yield None

    # -- stopping --------------------------------------------------------
    def stop(self, reason: str) -> None:
        with self.cv:
            if self.status != "running" or self.stop_reason:
                return
            self.stop_reason = reason
            proc = self.proc
        if proc:
            self._kill(proc)

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        """Ask, then insist. The box dies whole: its processes live in a
        namespace of their own, and end with its first one."""
        def signal_all(sig) -> None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, sig)

        signal_all(signal.SIGTERM)

        def insist() -> None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(3)
            signal_all(signal.SIGKILL)

        threading.Thread(target=insist, daemon=True).start()

    # -- the work --------------------------------------------------------
    def work(self) -> None:
        lock, outcome = None, ("error", "The run failed.", "error")
        folder = ar_core.ROOT / "state" / f"run-{self.id}"
        folder.mkdir(mode=0o700)
        try:
            ws = path = None
            if self.opts["workspace"]:
                gp, repo = ar_git.parse_workspace(self.opts["workspace"])
                wid = ar_git.ws_id(gp, repo)
            else:
                # No repository: a folder per conversation, so that two chats
                # never write over each other.
                path = ar_core.user_dir(self.user, "workspaces", "scratch", self.opts["scratch"])
                wid = f"scratch-{self.opts['scratch']}"
            lock = ar_git.ws_lock(self.user, wid)
            if not lock.acquire(blocking=False):
                lock = None
                raise RunnerError(409, "An agent is already working in this workspace: wait for it to finish, or stop it.", kind="busy")
            if self.opts["workspace"]:
                self.emit("status", {"text": f"Preparing {repo}…"})
                ar_git.ensure(self.user, gp, repo)
                ws, path = ar_git.workspace(self.user, wid), ar_git.ws_path(self.user, wid)
                if self.opts["sandbox_mode"] != "read_only" and not self.opts["resume"]:
                    self.branch = ar_git.new_branch(self.user, ws, self.opts["slug"])
                else:
                    want = self.opts["branch"]
                    if want and self.opts["resume"] and not ar_git.back_to(self.user, ws, want):
                        self.emit("notice", {"text": f"This chat worked on {want}, but the workspace has other work in progress: going on from there."})
                    self.branch = ar_git.state(self.user, wid)["branch"]
            given, notes = ar_git.for_run(self.user, self.provider, read_only=self.opts["sandbox_mode"] == "read_only")
            self.redactor = ar_core.Redactor([g["token"] for g in given])
            for note in notes:
                self.emit("notice", {"text": note})
            attempts = [self.opts["model"]]
            if self.provider == "codex" and self.opts["fallback_model"]:
                attempts.append(self.opts["fallback_model"])  # Claude Code has its own flag for it
            for i, model in enumerate(attempts):
                if self.stop_reason:
                    break
                self.opts["model"] = model
                self._once(folder, ws, path, wid, given, model)
                if not self.error or self.text or self.error_kind not in ("quota", "model", "unavailable"):
                    break
                if i + 1 < len(attempts):
                    self.emit("notice", {"text": f"{model or 'The default model'} did not answer ({self.error}). Trying {attempts[i + 1]}."})
                    self.error = self.error_kind = ""
            outcome = self._outcome(ws)
        except RunnerError as exc:
            outcome = ("error", str(exc), exc.extra.get("kind") or "error")
        except Exception as exc:  # noqa: BLE001
            outcome = ("error", f"The run failed: {exc}"[:300], "error")
        finally:
            if lock:
                lock.release()
            shutil.rmtree(folder, ignore_errors=True)
        # Said last: whoever hears it may start the next task at once.
        self._end(*(("cancelled", "", "") if self.stop_reason == "cancelled" else outcome))

    def _once(self, folder: Path, ws: dict | None, path: Path, wid: str, given: list[dict], model: str) -> None:
        a = ar_cli.adapter(self.provider)
        prog, binds = a.program()
        home, cwd, mode = a.home(self.user), ar_git.inside(wid), self.opts["sandbox_mode"]
        git_env = ar_git.write_setup(folder, given, ws["default_branch"] if ws else "", self._identity(ws, given), cwd)
        ar_core.atomic_write(folder / "instructions.md",
                             _instructions(self.provider, ws, path, self.branch, mode, given))
        # Where each CLI looks for the person's own instructions. Shown read
        # only over an empty file: the agent cannot change them.
        name = "CLAUDE.md" if self.provider == "claude" else "AGENTS.md"
        spot = home / a.config_dir / name
        if spot.is_symlink() or not spot.is_file():
            with contextlib.suppress(FileNotFoundError):
                spot.unlink()
            spot.touch(mode=0o600)
        prompt = self.opts["prompt"]
        if self.opts["files"]:
            at = ar_core.private_dir(folder / "attachments")
            for f in self.opts["files"]:
                (at / f["name"]).write_bytes(f["data"])
            prompt += "\n\nFiles given with this message:\n" + "\n".join(
                f"- {ar_sandbox.RUN}/attachments/{f['name']}" for f in self.opts["files"])
        argv = a.argv({**self.opts, "model": "" if model == "default" else model, "cwd": cwd, "git": bool(ws),
                       "effort": self.opts["reasoning_effort"]})
        access_env = _copy_access(home)
        mcp_config = _write_mcp(folder, home, self.provider)
        if mcp_config:
            argv += ["--mcp-config", mcp_config]
        binds = [*binds, (path, cwd, mode != "read_only"), (folder, ar_sandbox.RUN, False),
                 (folder / "instructions.md", f"{ar_sandbox.HOME}/{a.config_dir}/{name}", False)]
        parser = a.parser()
        with open(folder / "stderr", "w+b") as err:
            proc = subprocess.Popen(
                ar_sandbox.command([prog, *argv], home=home, binds=binds, cwd=cwd),
                env=ar_sandbox.env({**a.environment(), **git_env, **access_env}), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=err, start_new_session=True)
            with self.cv:
                self.proc = proc
                stopped = bool(self.stop_reason)
            if stopped:
                self._kill(proc)
            threading.Thread(target=self._give, args=(proc, prompt), daemon=True).start()
            for raw in proc.stdout:
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._take(parser.feed(event))
            self.exit_code = proc.wait()
            for key, value in (parser.usage or {}).items():
                if isinstance(value, (int, float)):
                    self.usage[key] = self.usage.get(key, 0) + value
            self.say(self.redactor.flush())
            err.seek(0)
            errors = err.read(20000).decode("utf-8", "replace")
        self.error = ""
        if parser.error or (self.exit_code != 0 and not parser.finished) or not (parser.finished or parser.text):
            lines = [x for x in ar_cli.ANSI.sub("", errors).splitlines() if x.strip() and not x.startswith("WARNING")]
            why = parser.error or (lines[-1] if lines else f"{a.name} stopped without an answer.")
            self.error = self.redactor.clean(why)[:500]
            self.error_kind = ar_cli.error_kind(why)

    @staticmethod
    def _give(proc: subprocess.Popen, prompt: str) -> None:
        with contextlib.suppress(OSError):
            proc.stdin.write(prompt.encode())
            proc.stdin.close()

    def _identity(self, ws: dict | None, given: list[dict]) -> dict:
        """Whose name the commits carry: the account that opens the repository."""
        if not ws:
            return {}
        mine = next((g for g in given if g["provider"] == ws["provider"]), None)
        if mine:
            return mine["identity"]
        named = {g["connection"] for g in ar_git.grants(self.user)}
        found = sorted(ar_git.connections(self.user, ws["provider"]), key=lambda c: c["id"] not in named)
        return json.loads(found[0]["metadata"]) if found else {}

    def _take(self, items: list) -> None:
        for kind, value in items:
            if kind == "text":
                self.say(self.redactor.feed(value))
            elif kind == "tool":
                self.say(self.redactor.flush())
                if value["status"] == "running":
                    self.tools += 1
                self.emit("tool", value)
            elif kind == "session" and value:
                self.session = value
            elif kind == "model" and value:
                self.model = value
                self.emit("model", {"model": value})

    def _outcome(self, ws: dict | None) -> tuple[str, str, str]:
        if ws and self.opts["sandbox_mode"] != "read_only":
            with contextlib.suppress(RunnerError):
                st = ar_git.state(self.user, ws["id"])
                self.branch = st["branch"] or self.branch
                self.opts["work"] = {"workspace": ws["id"], "repo": ws["repo"], **st}
                self.emit("workspace", self.opts["work"])
        if self.stop_reason == "timeout":
            minutes = max(1, round(self.opts["timeout_s"] / 60))
            return ("timeout", f"Stopped after {minutes} min, the limit set for this agent. What it did so far is kept.", "timeout")
        elif self.stop_reason:
            return ("cancelled", "", "")
        elif self.error:
            if self.error_kind == "auth":
                ar_cli.set_status(self.user, self.provider, "expired", error="The sign-in has expired.")
            return ("error", self.error, self.error_kind)
        else:
            return ("done", "", "")

    def _end(self, status: str, error: str, kind: str) -> None:
        if error:
            error = self.redactor.clean(error)
        result = {"text": self.text[-100_000:], "work": self.opts.get("work") or {}, "tools": self.tools}
        with contextlib.suppress(Exception):  # the counters must never fail a run
            ar_usage.record(self.user, self.provider, self.usage)
        ar_core.execute(
            "UPDATE agent_runs SET status=?, model=?, branch=?, session=?, finished_at=?, exit_code=?, error=?, error_kind=?, "
            "result=? WHERE id=?",
            (status, self.model or self.opts["model"], self.branch, self.session, now(), self.exit_code, error, kind,
             json.dumps(result), self.id))
        final = {"run": self.id, "status": status, "session": self.session, "model": self.model or self.opts["model"],
                 "branch": self.branch, "text": self.text, "duration_ms": int((time.time() - self.started) * 1000)}
        if status in ("done", "cancelled"):
            self.emit("done", {**final, "cancelled": status == "cancelled"})
        else:
            self.emit("error", {**final, "message": error, "kind": kind})
        with self.cv:
            self.error, self.error_kind, self.status = error, kind, status
            self.cv.notify_all()


RUNS: dict[str, Run] = {}
_lock = threading.Lock()


def _files(items) -> list[dict]:
    out, total = [], 0
    for i, f in enumerate(items if isinstance(items, list) else []):
        try:
            data = base64.b64decode(str(f.get("data") or ""), validate=True)
        except (ValueError, AttributeError) as exc:
            raise RunnerError(400, "A file could not be read.") from exc
        total += len(data)
        if total > MAX_FILES:
            raise RunnerError(413, f"The files are too large for an agent ({MAX_FILES // 1048576} MB in all).")
        name = re.sub(r"[^A-Za-z0-9._-]", "_", str(f.get("name") or "file")).lstrip(".")[-80:] or "file"
        out.append({"name": f"{i + 1}-{name}", "data": data})
    return out


def start(user: str, payload: dict) -> dict:
    provider = str(payload.get("provider") or "")
    provider = ar_core.PROVIDER_OF.get(provider, provider)
    a = ar_cli.adapter(provider)
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise RunnerError(400, "Give the agent something to do.")
    if len(prompt) > MAX_PROMPT:
        raise RunnerError(413, "That is too long for one task.")
    ar_sandbox.require()
    a.program()
    st = ar_cli.connection(user, provider)
    if st["status"] != "connected":
        raise RunnerError(409, f"{a.name} is not signed in for your account: connect it in Settings → Agents."
                          if st["status"] != "expired" else f"The {a.name} sign-in has expired: connect it again in Settings → Agents.", kind="auth")
    over = {k: payload[k] for k in DEFAULTS if k != "enabled" and payload.get(k) not in (None, "")}
    no_workspace = over.get("workspace") == "none"
    if no_workspace:
        over.pop("workspace")
    opts = {**settings(user, provider), **_clean_settings(provider, over)}
    if not opts["enabled"]:
        raise RunnerError(409, f"{a.name} is turned off in Settings → Agents.")
    if no_workspace:
        opts["workspace"] = ""
    resume = str(payload.get("resume") or "")
    scratch = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("scratch") or ""))[:60] or "default"
    summary = ar_core.Redactor().clean(re.sub(r"\s+", " ", str(payload.get("title") or prompt)))[:120]
    opts.update(prompt=prompt, branch=str(payload.get("branch") or ""), files=_files(payload.get("files")), scratch=scratch, slug=summary,
                resume=resume if re.fullmatch(r"[0-9a-fA-F-]{8,64}", resume) else "")
    with _lock:
        for rid, r in list(RUNS.items()):
            if r.status != "running" and time.time() - r.started > 600:
                RUNS.pop(rid)
        active = [r for r in RUNS.values() if r.status == "running"]
        if len(active) >= MAX_RUNS or sum(r.user == user for r in active) >= MAX_RUNS_PER_USER:
            raise RunnerError(429, "Enough agents are working already: wait for one to finish, or stop it.", kind="busy")
        run = Run(user, provider, opts)
        RUNS[run.id] = run
    ar_core.execute("INSERT INTO agent_runs (id, user_id, provider, model, source, status, workspace, prompt_summary, started_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)", (run.id, user, provider, opts["model"], str(payload.get("source") or "app")[:20],
                                                   "running", opts["workspace"], summary, now()))
    run.emit("start", {"run": run.id, "provider": provider, "model": opts["model"], "workspace": opts["workspace"],
                       "mode": opts["sandbox_mode"]})
    threading.Thread(target=run.work, name=f"run-{run.id[:8]}", daemon=True).start()
    timer = threading.Timer(opts["timeout_s"], run.stop, args=("timeout",))
    timer.daemon = True
    timer.start()
    _prune(user)
    return {"ok": True, "id": run.id}


def _prune(user: str) -> None:
    for r in ar_core.rows("SELECT id FROM agent_runs WHERE user_id=? ORDER BY started_at DESC LIMIT 100 OFFSET ?", (user, KEEP_LOGS)):
        (ar_core.user_dir(user, "runs") / f"{r['id']}.jsonl").unlink(missing_ok=True)
        ar_core.execute("DELETE FROM agent_runs WHERE id=?", (r["id"],))


def _row(user: str, rid: str) -> dict:
    found = ar_core.row("SELECT * FROM agent_runs WHERE id=? AND user_id=?", (str(rid), user))
    if not found:
        raise RunnerError(404, "That run does not exist any more.")
    return found


def _view(r: dict, full: bool = False) -> dict:
    out = {k: r[k] for k in ("id", "provider", "model", "source", "status", "workspace", "branch", "prompt_summary", "started_at",
                             "finished_at", "exit_code", "error", "error_kind")}
    out["duration_s"] = (r["finished_at"] or now()) - r["started_at"]
    result = json.loads(r["result"] or "{}")
    out["work"] = result.get("work") or {}
    if full:
        out.update(text=result.get("text") or "", session=r["session"])
    return out


def history(user: str, limit: int = 20) -> list[dict]:
    return [_view(r) for r in ar_core.rows("SELECT * FROM agent_runs WHERE user_id=? ORDER BY started_at DESC, rowid DESC LIMIT ?",
                                           (user, max(1, min(limit, 100))))]


def detail(user: str, rid: str) -> dict:
    return _view(_row(user, rid), full=True)


def events(user: str, rid: str, seq: int = 0, beat: float = 15.0):
    """The events of a run: live, or read back from its log."""
    _row(user, rid)
    run = RUNS.get(rid)
    if run is not None:
        return run.follow(max(0, seq), beat)
    try:
        lines = (ar_core.user_dir(user, "runs") / f"{rid}.jsonl").read_text("utf-8").splitlines()
    except OSError:
        lines = []
    return iter([tuple(json.loads(line)) for line in lines[max(0, seq):]])


def cancel(user: str, rid: str) -> dict:
    _row(user, rid)
    run = RUNS.get(rid)
    if run is not None:
        run.stop("cancelled")
    return {"ok": True}


def test(user: str, provider: str) -> dict:
    """A real, tiny question: the only proof that the subscription answers."""
    res = start(user, {"provider": provider, "prompt": "Reply with the single word: pong", "source": "test", "title": "Connection test",
                       "sandbox_mode": "read_only", "workspace": "none", "scratch": "test", "timeout_s": 90, "reasoning_effort": "low"})
    run = RUNS[res["id"]]
    for _ in run.follow():
        pass
    while run.status == "running":
        time.sleep(0.02)
    return {"ok": run.status == "done", "run": run.id, "answer": run.text.strip()[:200], "model": run.model,
            "error": run.error, "kind": run.error_kind, "duration_ms": int((time.time() - run.started) * 1000)}


def stats() -> dict:
    r = ar_core.row("SELECT COUNT(*) total, SUM(status='running') running, SUM(status IN ('error','timeout')) failed, "
                    "AVG(CASE WHEN finished_at IS NOT NULL THEN finished_at-started_at END) seconds FROM agent_runs WHERE source!='test'") or {}
    return {"total": r.get("total") or 0, "running": r.get("running") or 0, "failed": r.get("failed") or 0,
            "average_s": round(r.get("seconds") or 0, 1)}


def forget(user: str) -> dict:
    """An account removed from Mav: sign it out everywhere, erase the rest."""
    user = ar_core.check_user(user)
    for run in list(RUNS.values()):
        if run.user == user:
            run.stop("cancelled")
    for p in PROVIDERS:
        with contextlib.suppress(Exception):
            ar_cli.disconnect(user, p)
    for c in ar_git.connections(user):
        with contextlib.suppress(RunnerError):
            ar_git.disconnect(user, c["provider"], c["id"])
    with ar_core.db() as con:
        for table in ("agent_connections", "agent_settings", "agent_runs", "git_connections", "agent_grants", "workspaces"):
            con.execute(f"DELETE FROM {table} WHERE user_id=?", (user,))
    shutil.rmtree(ar_core.ROOT / "users" / user, ignore_errors=True)
    return {"ok": True}
