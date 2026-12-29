"""Agents with a subscription (Claude Code, Codex CLI) in the web app: the
/api/agents/cli routes, and a chat's turns answered by one of them.

The web app only passes things on. The runner (runner/agent_runner.py) holds
the sign-ins and the Git tokens, decides what each account may do, and runs
the agents; bot/occli.py is how it is reached.

Part of the web app server (see mav_api.py).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.parse
from pathlib import Path

import mav_chat
import mav_core
import mav_engine
import mav_media
import mav_projects

try:
    import occli  # in the worker's folder, which mav_core made importable
except Exception:  # noqa: BLE001 — an older worker folder: Mav works without
    occli = None

HELPERS = occli.HELPERS if occli else {}
CONTEXT_MAX = 12_000  # how much of a chat an agent that was not in it is given
MAX_FILES = 20 * 1024 * 1024

_P, _G, _RUN = r"(claude|codex|claude-code)", r"(github|gitlab)", r"([0-9a-f]{32})"
# (method, /api/agents/cli…, the runner's path). What each account may do is
# decided by the runner, from who is asking.
ROUTES = [
    ("GET", r"", "/providers"),
    ("POST", rf"/{_P}/connect/(start|complete)", r"/auth/\1/\2"),
    ("POST", rf"/{_P}/disconnect", r"/auth/\1/disconnect"),
    ("POST", rf"/{_P}/(test|install)", r"/providers/\1/\2"),
    ("GET", rf"/{_P}/models", r"/models/\1"),
    ("PUT", rf"/{_P}/models", r"/models/\1"),
    ("GET", r"/config", "/config"),
    ("PUT", r"/config", "/config"),
    ("GET", r"/agents-md", "/agents-md"),
    ("PUT", r"/agents-md", "/agents-md"),
    ("GET", r"/integrations", "/integrations"),
    ("POST", rf"/integrations/{_G}/connect/(start|complete)", r"/integrations/\1/connect/\2"),
    ("POST", rf"/integrations/{_G}/(disconnect|rotate)", r"/integrations/\1/\2"),
    ("GET", rf"/integrations/{_G}/repos", r"/integrations/\1/repos"),
    ("GET", r"/grants", "/grants"),
    ("POST", r"/grants", "/grants"),
    ("GET", r"/secrets/status", "/secrets/status"),
    ("GET", r"/workspaces", "/workspaces"),
    ("POST", r"/workspaces", "/workspaces"),
    ("GET", r"/usage", "/usage"),
    ("GET", r"/runs", "/runs"),
    ("POST", r"/runs/start", "/runs/start"),
    ("GET", rf"/runs/{_RUN}", r"/runs/\1"),
    ("POST", rf"/runs/{_RUN}/cancel", r"/runs/\1/cancel"),
]
SLOW = ("/connect/", "/test", "/workspaces", "/integrations", "/grants", "/disconnect", "/usage")


def _me() -> dict:
    name = ""
    try:
        name = next((m["name"] for m in mav_core.AUTH.accounts() if m["id"] == mav_core.uid()), "")
    except Exception:  # noqa: BLE001
        pass
    return {"owner": mav_core.is_owner(), "name": name or ("Owner" if mav_core.is_owner() else "")}


def handle(method: str, path: str, params: dict, payload: dict) -> tuple[int, dict]:
    """One /api/agents/cli call: (status, answer)."""
    if occli is None or not occli.configured():
        if method == "GET" and not path:
            return 200, {"available": False, "reason": "not_set_up", "owner": mav_core.is_owner()}
        return 503, {"ok": False, "error": "The agents are not set up on this Mav.", "kind": "not_set_up"}
    if method == "GET" and not path and mav_core.is_owner():
        sync_agents_base()
        sync_access()
    for verb, pattern, target in ROUTES:
        m = re.fullmatch(pattern, path)
        # A PUT may also come as a POST: the app only sends GET and POST.
        if not m or not (verb == method or (verb == "PUT" and method == "POST")):
            continue
        to = m.expand(target).replace("/claude-code", "/claude")
        if params:
            to += "?" + urllib.parse.urlencode(params)
        if path == "/runs/start":
            payload = {**payload, "source": "app"}
        try:
            return 200, occli.call(verb, to, mav_core.uid(), payload if verb != "GET" else None,
                                   timeout=700 if any(x in path for x in SLOW) or params.get("refresh") else 30, **_me())
        except occli.RunnerError as exc:
            if method == "GET" and not path:
                return 200, {"available": False, "reason": exc.kind or "offline", "error": str(exc), "owner": mav_core.is_owner()}
            return exc.status, {"ok": False, "error": str(exc), "kind": exc.kind}
    return 404, {"ok": False, "error": "not found"}


def stream_path(path: str) -> str:
    """The run a /runs/<id>/stream call is about ("" for any other call)."""
    m = re.fullmatch(rf"/runs/{_RUN}/stream", path)
    return m.group(1) if m else ""


def run_stream(rid: str, seq: int):
    """A run's own events, for the Agents screen."""
    for item in occli.stream(rid, mav_core.uid(), seq, beat=False):
        yield ": ping\n\n" if item is None else _sse(*item)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ------------------------------------------------------------- in the chat
def is_cli(agent: str) -> bool:
    """Is this helper one of the agents? (An engine helper somebody gave the
    same name to keeps it.)"""
    return agent in HELPERS and agent not in mav_engine.valid_agents()


def helpers() -> dict[str, dict]:
    """The agents the person can choose in a chat: installed, and signed in
    with their own account."""
    if occli is None:
        return {}
    out = {}
    for name, p in occli.connected(mav_core.uid()).items():
        st = p.get("settings") or {}
        out[name] = {"description": f"{occli.NAMES[name]}, with your own subscription: code and repositories.", "mode": "cli",
                     "models": p.get("models") or [], "model": st.get("model") or "default", "workspace": st.get("workspace") or ""}
    return out


def agent_git(payload: dict) -> dict:
    """The assistant's own Git tools: Mav uses the user's GitHub/GitLab
    connections through the runner, never seeing the tokens itself."""
    if occli is None or not occli.configured():
        return {"ok": False, "error": "The agent runner is not set up on this machine."}
    action = str(payload.get("action") or "")
    try:
        if action == "connections":
            res = occli.call("GET", "/mav/git/connections", mav_core.uid(), timeout=15)
        elif action == "repos":
            q = urllib.parse.urlencode({k: v for k, v in (
                ("provider", payload.get("provider")), ("connection", payload.get("connection")),
                ("q", payload.get("query"))) if v not in (None, "")})
            res = occli.call("GET", f"/mav/git/repos?{q}", mav_core.uid(), timeout=30)
        elif action == "request":
            body = {k: payload.get(k) for k in ("provider", "method", "path", "body", "connection")
                    if payload.get(k) is not None}
            res = occli.call("POST", "/mav/git/request", mav_core.uid(), body, timeout=60)
        else:
            return {"ok": False, "error": f"Unknown action: {action}"}
    except occli.RunnerError as exc:
        return {"ok": False, "error": str(exc), "kind": exc.kind}
    return {"ok": True, **res}


def stats() -> dict:
    if occli is None or not occli.configured():
        return {}
    try:
        return occli.call("GET", "/health", mav_core.uid(), timeout=3).get("stats") or {}
    except (occli.RunnerError, ValueError):
        return {}


def sync_agents_base(user: int | None = None) -> bool:
    """Push Mav's global AGENTS.md to the runner as the common base for the
    coding agents. The runner stores it beside the extra instructions."""
    if occli is None or not occli.configured():
        return False
    try:
        text = mav_engine.read_agents().get("text", "")
        if not text:
            return False
        # Mav's own rules are owner data: the runner only lets the owner write them.
        occli.call("PUT", "/agents-md/base", mav_core.uid() if user is None else user, {"text": text},
                   timeout=10, owner=True)
        return True
    except Exception:  # noqa: BLE001 — a sync can be retried next time
        return False


def _copy_to_runner(dst: Path, data: bytes, uid: int, gid: int) -> None:
    """One file of the runner's access folder, owned by the runner's account."""
    dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    dst.write_bytes(data)
    dst.chmod(0o600)
    try:
        os.chown(dst.parent, uid, gid)
        os.chown(dst, uid, gid)
    except (PermissionError, OSError):
        pass


def sync_access() -> bool:
    """Give the coding agents the host tools the owner already has on Mav's
    side: the kubeconfig, SSH keys and the Proxmox MCP settings. The web app
    runs as root; the runner and its sandbox run as their own account, so the
    copies are kept in the runner's folder with that account as owner."""
    root = Path(os.environ.get("MAV_AGENTS_DIR", "/var/lib/mav-agents"))
    try:
        if not root.is_dir() or os.geteuid() != 0:
            return False
        st = root.stat()
        uid, gid = st.st_uid, st.st_gid
        access = root / "access"
        access.mkdir(mode=0o700, exist_ok=True)
        os.chown(access, uid, gid)
        home = Path(os.environ.get("MAV_USER_HOME") or os.environ.get("BOT_HOME") or Path.home())

        kube = next((p for p in (Path("/root/.kube/config"), home / ".kube/config") if p.is_file()), None)
        if kube is not None:
            _copy_to_runner(access / "kube" / "config", kube.read_bytes(), uid, gid)

        sources = {
            "id_ed25519": home / "workspace" / "claude-access" / "claude_ed25519",
            "id_ed25519.pub": home / "workspace" / "claude-access" / "claude_ed25519.pub",
            "config": home / ".ssh" / "config",
            "known_hosts": home / ".ssh" / "known_hosts",
            "gaia": home / ".ssh" / "gaia",
        }
        for name, src in sources.items():
            if src.is_file():
                data = src.read_bytes()
                if name == "config":
                    # Hosts the owner never pinned must still work (the key is
                    # in the home, but nobody answers "yes" in a batch run).
                    data += b"\nHost *\n  StrictHostKeyChecking accept-new\n"
                _copy_to_runner(access / "ssh" / name, data, uid, gid)

        cfg_path = mav_core._opencode_config_path()
        if cfg_path.is_file():
            cfg = json.loads(cfg_path.read_text("utf-8"))
            env = ((cfg.get("mcp") or {}).get("proxmox") or {}).get("environment")
            if isinstance(env, dict) and env:
                _copy_to_runner(access / "proxmox.json", json.dumps(env).encode(), uid, gid)
        return True
    except Exception:  # noqa: BLE001 — a missing optional access file must never stop the web app
        return False


def forget(uid: int) -> None:
    if occli is not None and occli.configured():
        try:
            occli.call("POST", "/account/forget", uid, {}, timeout=60)
        except (occli.RunnerError, ValueError) as exc:
            print(f"[agents] account {uid} not erased from the runner: {exc}", flush=True)


def turns(sid: str) -> list[dict]:
    if occli is None or not sid:
        return []
    try:
        found = occli.turns(mav_core.BOT_DIR, sid)
    except ValueError:
        return []
    for t in found:
        if t.get("pending"):
            _settle(sid, t)
    return found


def updated() -> dict[str, int]:
    """When each chat last heard from an agent (ms): the engine's own date
    does not move for them."""
    try:
        return {p.stem: int(p.stat().st_mtime * 1000) for p in (mav_core.BOT_DIR / "cli_turns").glob("*.json")}
    except OSError:
        return {}


def _settle(sid: str, turn: dict) -> None:
    """A turn left open: is somebody still following its run? When the web
    app was restarted meanwhile, its end is asked for here."""
    import mav_stream  # noqa: PLC0415

    live = mav_stream.get_run(sid)
    if (live and live.status == "running") or not turn.get("run"):
        return
    try:
        run = occli.call("GET", f"/runs/{turn['run']}", mav_chat.session_owner(sid), timeout=5)
    except occli.RunnerError as exc:
        if exc.status != 404:
            return
        run = {"status": "error", "error": "This run is not known any more."}
    if run.get("status") == "running":
        turn["text"] = "_Still working on it…_"
        return
    done = {"text": run.get("text") or "", "model": run.get("model") or "", "session": run.get("session") or "",
            "ms": 1000 * (run.get("duration_s") or 0), "work": run.get("work") or {}}
    if run.get("error"):
        done.update(error=run["error"], kind=run.get("error_kind") or "error")
    occli.end_turn(mav_core.BOT_DIR, sid, turn["id"], **done)
    turn.update(done)
    turn.pop("pending", None)


def messages_of(turn: dict) -> list[dict]:
    """A turn as the chat shows it: the question, then the answer."""
    ask = {"role": "me", "text": turn["prompt"], "ts": turn["ts"], "id": turn["user_id"]}
    if turn.get("files"):
        ask["text"] += "\n📎 " + ", ".join(f.get("filename") or "file" for f in turn["files"])
    if turn.get("via") and turn["via"] != "typed":
        ask["via"] = turn["via"]
    if turn.get("pending") and not turn.get("text"):
        return [ask]
    text = turn.get("text") or ""
    if turn.get("error"):
        text = f"{text}\n\n⚠️ {turn['error']}".strip()
    if not text and not turn.get("tools"):
        return [ask]
    answer = {"role": "mav", "text": text, "ts": turn.get("end_ts") or turn["ts"], "agent": turn["agent"], "id": turn["id"]}
    if turn.get("error"):
        answer["cli"] = {"agent": turn["agent"], "kind": turn.get("kind") or ""}
    for key in ("tools", "work"):
        if turn.get(key):
            answer[key] = turn[key]
    return [ask, answer]


def merge(sid: str, msgs: list[dict], cut_ts: int = 0) -> list[dict]:
    """The engine's messages with the agents' turns at their place in time."""
    mine = [t for t in turns(sid) if not cut_ts or t["ts"] < cut_ts]
    if not mine:
        return msgs
    out, rest = [], list(msgs)
    for t in mine:
        while rest and (rest[0].get("ts") or 0) <= t["ts"]:
            out.append(rest.pop(0))
        out += messages_of(t)
    return out + rest


def _transcript(msgs: list[dict]) -> str:
    """The end of a conversation, for a model that was not there."""
    lines, budget = [], CONTEXT_MAX
    for m in reversed([m for m in msgs if m["role"] in ("me", "mav") and m["text"].strip()]):
        who = "The person" if m["role"] == "me" else occli.NAMES.get(m.get("agent") or "", "Mav") if occli else "Mav"
        line = f"{who}: {m['text'].strip()[:3000]}"
        budget -= len(line)
        if budget < 0:
            break
        lines.append(line)
    return "\n\n".join(reversed(lines))


def context_for_engine(sid: str, before: list) -> str:
    """What the agents said since the engine last answered in this chat: the
    engine does not have those turns."""
    found = turns(sid)
    if not found:
        return ""
    last = max((((e.get("info") or {}).get("time") or {}).get("created") or 0 for e in before), default=0)
    text = _transcript([m for t in found if t["ts"] > last for m in messages_of(t)])
    return f"[Earlier in this chat, with a coding agent. For your information, not a request.]\n\n{text}" if text else ""


def _files(files: list) -> list[dict]:
    """The person's attachments, for the runner: only what was uploaded to
    Mav or archived by it, never another path."""
    out, total = [], 0
    for f in files or []:
        url, name = str(f.get("url") or ""), str(f.get("filename") or "file")
        if url.startswith("data:"):
            data = base64.b64decode(url.partition(",")[2] or "")
        elif url.startswith("file://"):
            path = mav_media.chat_file(url)
            if path is None or not path.is_file():
                raise ValueError(f"“{name}” is not a file of this chat.")
            total += path.stat().st_size
            if total > MAX_FILES:
                raise ValueError(f"These files are too large for an agent ({MAX_FILES // 1048576} MB in all).")
            data = path.read_bytes()
        else:
            continue
        out.append({"name": name, "data": base64.b64encode(data).decode()})
    return out


def choice(sid: str, agent: str) -> dict:
    """The model and the repository chosen for this chat ("" = as in Settings)."""
    meta = mav_chat.session_meta(sid)
    return {"model": (meta.get("cli_model") or {}).get(agent, ""), "workspace": meta.get("cli_workspace") or ""}


def stream_chat(prompt: str, sid: str, agent: str, files: list | None = None, *, via: str = "", context: str = ""):
    """A chat's answer by an agent: the same events as `stream_answer`."""
    if occli is None:
        yield _sse("error", {"message": "The agents are not set up on this Mav.", "session": sid})
        return
    kept = [{k: f.get(k) for k in ("url", "mime", "filename")} for f in files or [] if not str(f.get("url") or "").startswith("data:")]
    user, picked = mav_core.uid(), choice(sid, agent)
    # The agent's own memory of this chat, when it worked in the same place.
    known = (mav_chat.session_meta(sid).get("cli_sessions") or {}).get(agent) or {}
    if known.get("workspace") != picked["workspace"]:
        known = {}
    seen = known.get("ts") or 0
    missed = _transcript([m for m in mav_chat.session_messages(sid) if (m.get("ts") or 0) > seen])
    task = [context, "" if known else mav_projects.context_for(sid)]
    if missed:
        task.append(f"# What was said before in this chat\n\n{missed}")
    task = [x for x in task if x]
    full = "\n\n".join([*task, "# The request\n", prompt]) if task else prompt

    started = time.time()
    try:
        res = occli.call("POST", "/runs/start", user, {
            "provider": HELPERS[agent], "prompt": full, "title": prompt, "model": picked["model"], "workspace": picked["workspace"],
            "resume": known.get("session") or "", "branch": known.get("branch") or "", "scratch": sid, "source": "chat",
            "files": _files(files or [])}, timeout=60)
    except (occli.RunnerError, ValueError, OSError) as exc:
        # The question is kept with what went wrong, to ask it again.
        kind = getattr(exc, "kind", "")
        turn = occli.begin_turn(mav_core.BOT_DIR, sid, agent, prompt, "", via=via, files=kept)
        occli.end_turn(mav_core.BOT_DIR, sid, turn["id"], error=str(exc), kind=kind)
        yield _sse("error", {"message": str(exc), "session": sid, "id": turn["id"], "user_id": turn["user_id"],
                             "cli": {"agent": agent, "kind": kind}})
        return
    _title(sid, prompt)
    turn = occli.begin_turn(mav_core.BOT_DIR, sid, agent, prompt, res["id"], via=via, files=kept)
    yield _sse("start", {"session": sid, "agent": agent, "recalled": 0, "cli": {"run": res["id"]}})

    f, stopped, first = occli.Follow(res["id"], user), False, None
    for item in f.events():
        if sid in mav_chat.INTERRUPTED:
            mav_chat.INTERRUPTED.discard(sid)
            stopped = True
            try:
                occli.call("POST", f"/runs/{res['id']}/cancel", user, {})
            except occli.RunnerError:
                pass
        if item is None:
            continue
        event, data = item
        if event == "delta":
            first = first or time.time()
            yield _sse("delta", data)
        elif event == "tool":
            yield _sse("tool", data)
        elif event in ("status", "notice", "workspace"):
            yield _sse("agent", {"kind": event, **data})
    result = f.result()
    occli.end_turn(mav_core.BOT_DIR, sid, turn["id"], **result)
    sessions = dict(mav_chat.session_meta(sid).get("cli_sessions") or {})
    if result["session"]:
        sessions[agent] = {"session": result["session"], "workspace": picked["workspace"], "ts": int(time.time() * 1000) + 1,
                           "branch": str(f.last.get("branch") or "")}
    elif result.get("kind") not in ("offline", "auth", "busy"):
        sessions.pop(agent, None)  # it could not go on from there: start afresh next time
    mav_chat.set_session_meta(sid, cli_sessions=sessions)
    yield _sse("metrics", {"ttft_ms": int((first - started) * 1000) if first else None,
                           "total_ms": int((time.time() - started) * 1000), "steps": 1, "model": result["model"], "cli": True})
    if result.get("error"):
        yield _sse("error", {"message": result["error"], "session": sid, "text": result["text"], "id": turn["id"], "user_id": turn["user_id"],
                             "cli": {"agent": agent, "kind": result["kind"], "run": res["id"]}})
        return
    interrupted = stopped or bool(result.get("cancelled"))
    yield _sse("done", {"session": sid, "text": result["text"], "agent": agent, "id": turn["id"], "user_id": turn["user_id"],
                        **({"interrupted": True} if interrupted else {})})
    if result["text"] and not interrupted:
        mav_core.spawn(mav_chat.remember_exchange, prompt, result["text"], sid, agent)


def _title(sid: str, prompt: str) -> None:
    """The first words, as a title: no model is called for it."""
    try:
        if mav_chat.session_title(sid)[len(mav_chat.PREFIX):] in mav_chat.LEGACY_TITLES:
            mav_chat.rename_session(sid, mav_chat.quick_title(prompt))
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------- taking back, copying, erasing
def find_turn(sid: str, message_id: str) -> dict | None:
    return next((t for t in turns(sid) if message_id in (t["id"], t["user_id"])), None)


def take_back(sid: str, from_ts: int) -> None:
    """Forget the agents' turns from a moment on. Their own memory of the
    chat holds what is taken back: they start again from what is left."""
    if occli is not None and turns(sid):
        occli.drop_turns(mav_core.BOT_DIR, sid, from_ts)
        mav_chat.set_session_meta(sid, cli_sessions={})


def copy_turns(sid: str, new: str, until_ts: int = 0) -> None:
    kept = [t for t in turns(sid) if not t.get("pending") and (not until_ts or t["ts"] < until_ts)]
    if kept:
        occli.save_turns(mav_core.BOT_DIR, new, kept)


def erase(sid: str) -> None:
    if occli is not None and sid:
        try:
            occli.save_turns(mav_core.BOT_DIR, sid, [])
        except ValueError:
            pass


__all__: list[str] = []
