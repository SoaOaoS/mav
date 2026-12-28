"""The agents that come with a subscription (Claude Code, Codex CLI): how Mav
talks to the runner that runs them, and where a chat keeps what they said.

Used by the web app (dashboard/server/mav_agents.py) and by the worker (a
routine given to one of them). Neither runs a CLI nor sees a sign-in or a Git
token: that is the runner's work, in its own process and under its own Unix
account (runner/agent_runner.py). They share one token, MAV_RUNNER_TOKEN.

The engine (opencode) keeps the chats, and has no way to add an answer it did
not write. So the turns of these agents are kept beside it, one small file per
chat (BOT_DIR/cli_turns/<chat>.json), and shown at their place in time.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import ocfs

HELPERS = {"claude-code": "claude", "codex": "codex"}
NAMES = {"claude-code": "Claude Code", "codex": "Codex"}
# Never through a proxy: the token is for this one machine.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class RunnerError(Exception):
    """What the runner refused, in words for a person. `kind`: what to do
    about it (auth, busy, quota, not_installed, offline…)."""

    def __init__(self, message: str, status: int = 502, kind: str = "", data: dict | None = None):
        super().__init__(message)
        self.status, self.kind, self.data = status, kind, data or {}


def _url() -> str:
    return os.environ.get("MAV_RUNNER_URL", "http://127.0.0.1:4100").rstrip("/")


def configured() -> bool:
    return bool(os.environ.get("MAV_RUNNER_TOKEN"))


def _open(method: str, path: str, user: int, *, body: dict | None = None, owner: bool = False, name: str = "",
          timeout: float = 30):
    if not configured():
        raise RunnerError("The agent runner is not set up on this machine.", 503, "not_set_up")
    headers = {"X-Mav-Runner-Token": os.environ["MAV_RUNNER_TOKEN"], "X-Mav-User": str(user),
               "X-Mav-Name": urllib.parse.quote(name)}
    if owner:
        headers["X-Mav-Owner"] = "1"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    try:
        return _OPENER.open(urllib.request.Request(_url() + path, data=data, method=method, headers=headers), timeout=timeout)
    except urllib.error.HTTPError as exc:
        try:
            res = json.loads(exc.read() or b"{}")
        except ValueError:
            res = {}
        raise RunnerError(str(res.get("error") or f"The agent runner answered {exc.code}."), exc.code,
                          str(res.get("kind") or ""), res) from exc
    except OSError as exc:
        raise RunnerError("The agent runner is not running.", 503, "offline") from exc


def call(method: str, path: str, user: int, body: dict | None = None, **kw) -> dict:
    with _open(method, path, user, body=body, **kw) as r:
        return json.loads(r.read() or b"{}")


def stream(rid: str, user: int, seq: int = 0, beat: bool = True):
    """The events of a run, as they come: (event, data), and None at least
    every second (`beat`), to look up from it."""
    with _open("GET", f"/runs/{rid}/stream?from={seq}{'&beat=1' if beat else ''}", user, timeout=60) as r:
        event, data = "", ""
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
            elif not line:
                yield (event, json.loads(data)) if event else None
                event, data = "", ""


def connected(user: int, timeout: float = 3) -> dict[str, dict]:
    """The agents this person can use now: {helper: what the runner says}."""
    if not configured():
        return {}
    try:
        res = call("GET", "/providers", user, timeout=timeout)
    except (RunnerError, ValueError):
        return {}
    return {p["agent"]: p for p in res.get("providers") or []
            if p.get("status") == "connected" and (p.get("settings") or {}).get("enabled")}


# ------------------------------------------------------------ a chat's turns
def _file(bot_dir, sid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", sid or ""):
        raise ValueError("bad chat id")
    folder = os.path.realpath(os.path.join(bot_dir, "cli_turns"))
    full = os.path.realpath(os.path.join(folder, f"{sid}.json"))
    if not full.startswith(folder + os.sep):
        raise ValueError("bad chat id")
    return Path(full)


def turns(bot_dir, sid: str) -> list[dict]:
    try:
        data = json.loads(_file(bot_dir, sid).read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return [t for t in data if isinstance(t, dict) and t.get("id")] if isinstance(data, list) else []


def save_turns(bot_dir, sid: str, items: list[dict]) -> None:
    path = _file(bot_dir, sid)
    if items:
        path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        ocfs.write_json(path, items, mode=0o600, ensure_ascii=False)
    else:
        path.unlink(missing_ok=True)


def _change(bot_dir, sid: str, fn) -> None:
    path = _file(bot_dir, sid)
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with ocfs.locked(path):
        save_turns(bot_dir, sid, fn(turns(bot_dir, sid)))
        if os.geteuid() == 0:
            # With the installer the web app is root and the worker is not:
            # these private files belong to the owner of Mav's folder.
            own = Path(bot_dir).stat()
            for p in (path.parent, path, path.with_name(f".{path.name}.lock")):
                if p.exists():
                    os.chown(p, own.st_uid, own.st_gid)


def begin_turn(bot_dir, sid: str, agent: str, prompt: str, run: str, **more) -> dict:
    """The question is kept as soon as it is asked, before any answer."""
    tid = f"cli_{secrets.token_hex(8)}"
    turn = {"id": tid, "user_id": f"{tid}_u", "agent": agent, "ts": int(time.time() * 1000), "prompt": prompt, "run": run,
            "text": "", "tools": [], "pending": True, **{k: v for k, v in more.items() if v}}
    _change(bot_dir, sid, lambda all_: [*all_, turn])
    return turn


def end_turn(bot_dir, sid: str, tid: str, **fields) -> None:
    def fn(all_: list[dict]) -> list[dict]:
        for t in all_:
            if t["id"] == tid:
                t.update(fields, end_ts=int(time.time() * 1000))
                t.pop("pending", None)
        return all_

    _change(bot_dir, sid, fn)


def drop_turns(bot_dir, sid: str, from_ts: int) -> None:
    """Take back everything from a moment on."""
    if _file(bot_dir, sid).exists():
        _change(bot_dir, sid, lambda all_: [t for t in all_ if t["ts"] < from_ts])


# ------------------------------------------------------- one task, to its end
class Follow:
    """Follows a run and keeps what is worth keeping of it."""

    def __init__(self, rid: str, user: int):
        self.rid, self.user = rid, user
        self.text = ""
        self.tools: dict[str, dict] = {}
        self.last: dict = {}
        self.work: dict = {}
        self.error = self.kind = ""

    def events(self):
        """The run's events, with where each step happened in the text (`at`)."""
        seq = 0
        for attempt in range(4):
            try:
                for item in stream(self.rid, self.user, seq):
                    if item is None:
                        yield None
                        continue
                    seq += 1
                    yield self._take(*item)
                    if self.last:
                        return
            except (RunnerError, OSError, ValueError) as exc:
                self.error, self.kind = str(exc), getattr(exc, "kind", "") or "offline"
                if getattr(exc, "status", 0) == 404:
                    break
            if attempt < 3:  # the connection dropped: the run goes on, pick it up
                time.sleep(1 + attempt)
                yield None
        self.error = self.error or "The run ended without an answer."
        self.kind = self.kind or "error"
        self.last = {"status": "error"}
        yield "error", {"message": self.error, "kind": self.kind}

    def _take(self, event: str, data: dict) -> tuple[str, dict]:
        if event == "delta":
            self.text += data.get("delta") or ""
        elif event == "tool":
            known = self.tools.get(data["id"]) or {"at": len(self.text)}
            self.tools[data["id"]] = data = {**known, **data}
        elif event == "workspace":
            self.work = data
        elif event in ("done", "error"):
            self.last = data
            self.error, self.kind = str(data.get("message") or ""), str(data.get("kind") or "")
        return event, data

    def result(self) -> dict:
        """The fields of a finished turn."""
        out = {"text": self.text.strip(), "tools": list(self.tools.values())[-80:], "model": str(self.last.get("model") or ""),
               "session": str(self.last.get("session") or ""), "ms": self.last.get("duration_ms") or 0}
        if self.error:
            out.update(error=self.error, kind=self.kind)
        if self.work:
            out["work"] = self.work
        if self.last.get("cancelled"):
            out["cancelled"] = True
        return out


def run_task(bot_dir, sid: str, agent: str, prompt: str, user: int, *, context: str = "", title: str = "") -> dict:
    """A whole task without anybody watching (a routine): its turn is kept in
    the chat, its result returned."""
    try:
        res = call("POST", "/runs/start", user, {
            "provider": HELPERS[agent], "prompt": f"{context}\n\n---\n\n{prompt}" if context else prompt,
            "source": "routine", "title": title or prompt, "scratch": sid})
    except RunnerError as exc:
        turn = begin_turn(bot_dir, sid, agent, prompt, "")
        end_turn(bot_dir, sid, turn["id"], error=str(exc), kind=exc.kind)
        return {"text": "", "error": str(exc), "kind": exc.kind}
    turn = begin_turn(bot_dir, sid, agent, prompt, res["id"])
    f = Follow(res["id"], user)
    for _ in f.events():
        pass
    end_turn(bot_dir, sid, turn["id"], **f.result())
    return f.result()
