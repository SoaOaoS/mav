#!/usr/bin/env python3
"""mav-agent-runner: runs Claude Code and Codex CLI for the people of a Mav,
with their own subscriptions.

A small HTTP service for the web app and the worker only: it listens on this
machine (127.0.0.1:4100), wants a shared token on every call, and is told by
Mav which account a call is for. It runs as its own Unix user and is the only
one to touch the agents' homes, the Git tokens and the workspaces.

  ar_core     folders, database, vault, redaction
  ar_sandbox  the box (bubblewrap) every command of an agent runs in
  ar_cli      the two CLIs: install, sign-in, models, their output
  ar_git      GitHub, GitLab, grants, workspaces
  ar_runs     settings, AGENTS.md, runs

    MAV_RUNNER_TOKEN=… MAV_AGENTS_DIR=/tmp/agents python3 runner/agent_runner.py
"""

from __future__ import annotations

import hmac
import json
import os
import re
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ar_cli
import ar_core
import ar_git
import ar_runs
import ar_sandbox
import ar_usage
from ar_core import RunnerError

# Taken out of the environment at once: nothing started from here inherits it.
TOKEN = os.environ.pop("MAV_RUNNER_TOKEN", "")
BIND = os.environ.get("MAV_RUNNER_BIND", "127.0.0.1")
PORT = int(os.environ.get("MAV_RUNNER_PORT", "4100"))
MAX_BODY = 40 * 1024 * 1024


class Call:
    """One request: who it is for, and what it carries."""

    def __init__(self, user: str, owner: bool, author: str, query: dict, body: dict):
        self.user, self.owner, self.author, self.query, self.body = user, owner, author, query, body

    def owner_only(self) -> None:
        if not self.owner:
            raise RunnerError(403, "Only the owner of this Mav can do that.")


def providers(c: Call) -> dict:
    refresh = c.query.get("refresh") == "1"
    out = {"available": True, "sandbox": {"ok": not ar_sandbox.problem(refresh), "error": ar_sandbox.problem()},
           "providers": ar_cli.view(c.user, refresh), "owner": c.owner}
    for p in out["providers"]:
        p["settings"] = ar_runs.settings(c.user, p["id"])
        if not p["version"] and not p["installing"]:
            p["settings"]["enabled"] = False
        if c.query.get("models") != "0":
            p["models"] = ar_cli.models(p["id"])
    if c.owner:  # the owner sees who is connected, and nothing more
        out["accounts"] = ar_core.rows("SELECT user_id AS user, provider, status, last_check_at FROM agent_connections "
                                       "WHERE status!='disconnected' ORDER BY user_id, provider")
    return out


def get_config(c: Call) -> dict:
    out = {"providers": {p: ar_runs.settings(c.user, p) for p in ar_core.PROVIDERS},
           "global": {"gitlab_url": ar_git.gitlab_url(), "gitlab_ca": bool(ar_git.ca_file()),
                      "github_client_id": ar_core.get_global("github_client_id") if c.owner else ""}, "owner": c.owner}
    return out


def put_config(c: Call) -> dict:
    b = c.body
    if isinstance(b.get("global"), dict):
        c.owner_only()
        g = b["global"]
        ar_git.set_gitlab(g.get("gitlab_url"), g.get("gitlab_ca"), g.get("gitlab_force") is True)
        if "github_client_id" in g:
            client = str(g["github_client_id"] or "").strip()
            if client and not re.fullmatch(r"[A-Za-z0-9._]{8,64}", client):
                raise RunnerError(400, "That is not a client ID.")
            ar_core.set_global("github_client_id", client)
    if b.get("provider"):
        everybody = b.get("scope") == "everybody"
        if everybody:
            c.owner_only()
        ar_runs.save_settings(c.user, str(b["provider"]), b.get("settings") or {}, everybody)
    return {"ok": True, **get_config(c)}


def put_agents_md(c: Call) -> dict:
    c.owner_only()
    text = c.body.get("extra") if "extra" in c.body else c.body.get("text")
    return {"ok": True, **ar_runs.save_agents_md(text, c.author)}


def put_agents_md_base(c: Call) -> dict:
    c.owner_only()
    return {"ok": True, **ar_runs.save_agents_md_base(c.body.get("text"))}


def put_models(c: Call, provider: str) -> dict:
    c.owner_only()
    return {"ok": True, "models": ar_cli.save_models(provider, c.body.get("models"))}


def install(c: Call, provider: str) -> dict:
    c.owner_only()
    return ar_cli.install(provider, str(c.body.get("version") or ""))


def post_workspace(c: Call) -> dict:
    action, b = str(c.body.get("action") or "clone"), c.body
    if action in ("clone", "update"):
        ref = str(b.get("ref") or "")
        if b.get("id"):
            w = ar_git.workspace(c.user, b["id"])
            ref = f"{w['provider']}:{w['repo']}"
        return {"ok": True, "workspace": ar_git.clone(c.user, *ar_git.parse_workspace(ref))}
    if action == "delete":
        return ar_git.delete_workspace(c.user, str(b.get("id") or ""), bool(b.get("force")))
    raise RunnerError(400, "Unknown action.")


def post_grant(c: Call) -> dict:
    if c.body.get("action") == "revoke":
        return ar_git.revoke(c.user, c.body.get("id"))
    return ar_git.grant(c.user, c.body)


def usage(c: Call) -> dict:
    return ar_usage.view(c.user, c.query.get("refresh") == "1")


def health(c: Call) -> dict:  # noqa: ARG001
    return {"ok": True, "sandbox": ar_sandbox.problem() or "ok", "stats": ar_runs.stats(),
            "versions": {p: a.installed() for p, a in ar_cli.ADAPTERS.items()}}


CLI, GIT, RID = r"(claude|codex)", r"(github|gitlab)", r"([0-9a-f]{32})"
ROUTES = [
    ("GET", r"/health", health),
    ("GET", r"/providers", providers),
    ("GET", r"/usage", usage),
    ("POST", rf"/providers/{CLI}/test", lambda c, p: ar_runs.test(c.user, p)),
    ("POST", rf"/providers/{CLI}/install", install),
    ("POST", rf"/auth/{CLI}/start", lambda c, p: ar_cli.connect_start(c.user, p)),
    ("POST", rf"/auth/{CLI}/complete", lambda c, p: ar_cli.connect_complete(
        c.user, p, str(c.body.get("flow_id") or ""), str(c.body.get("code") or ""))),
    ("POST", rf"/auth/{CLI}/disconnect", lambda c, p: ar_cli.disconnect(c.user, p)),
    ("GET", rf"/models/{CLI}", lambda c, p: {"models": ar_cli.models(p)}),
    ("PUT", rf"/models/{CLI}", put_models),
    ("GET", r"/config", get_config),
    ("PUT", r"/config", put_config),
    ("GET", r"/agents-md", lambda c: ar_runs.agents_md_version(c.query["version"]) if c.query.get("version", "").isdigit()
        else ar_runs.agents_md()),
    ("PUT", r"/agents-md", put_agents_md),
    ("PUT", r"/agents-md/base", put_agents_md_base),
    ("GET", r"/integrations", lambda c: ar_git.integrations(c.user, c.query.get("refresh") == "1")),
    ("POST", rf"/integrations/{GIT}/connect/start", lambda c, p: ar_git.connect_start(c.user, p, c.body)),
    ("POST", rf"/integrations/{GIT}/connect/complete", lambda c, p: ar_git.connect_complete(c.user, p)),
    ("POST", rf"/integrations/{GIT}/disconnect", lambda c, p: ar_git.disconnect(c.user, p, c.body.get("id"))),
    ("POST", rf"/integrations/{GIT}/rotate", lambda c, p: ar_git.rotate(c.user, p, c.body)),
    ("GET", rf"/integrations/{GIT}/repos", lambda c, p: {"repos": ar_git.repos(c.user, p, c.query.get("connection"), c.query.get("q", ""))}),
    ("GET", r"/grants", lambda c: {"grants": ar_git.grants(c.user)}),
    ("POST", r"/grants", post_grant),
    ("GET", r"/secrets/status", lambda c: ar_core.VAULT.status()),
    ("GET", r"/workspaces", lambda c: ar_git.show(c.user, c.query["id"]) if c.query.get("id")
        else {"workspaces": ar_git.workspaces(c.user)}),
    ("GET", r"/mav/git/connections", lambda c: ar_git.mav_connections(c.user)),
    ("GET", r"/mav/git/repos", lambda c: {"repos": ar_git.mav_repos(
        c.user, c.query.get("provider") or None, c.query.get("connection"), c.query.get("q", ""))}),
    ("POST", r"/mav/git/request", lambda c: ar_git.mav_request(c.user, c.body)),
    ("POST", r"/workspaces", post_workspace),
    ("GET", r"/runs", lambda c: {"runs": ar_runs.history(c.user, int(c.query.get("limit") or 20) if (c.query.get("limit") or "20").isdigit() else 20)}),
    ("POST", r"/runs/start", lambda c: ar_runs.start(c.user, c.body)),
    ("GET", rf"/runs/{RID}", lambda c, rid: ar_runs.detail(c.user, rid)),
    ("POST", rf"/runs/{RID}/cancel", lambda c, rid: ar_runs.cancel(c.user, rid)),
    ("POST", r"/account/forget", lambda c: ar_runs.forget(c.user)),
]


class Handler(BaseHTTPRequestHandler):
    server_version = "mav-agent-runner"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # requests are not logged; runs are, in the database
        pass

    def _send(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self) -> None:
        path, _, query = self.path.partition("?")
        given = self.headers.get("X-Mav-Runner-Token", "")
        if not TOKEN or not hmac.compare_digest(given.encode(), TOKEN.encode()):
            self.close_connection = True
            return self._send(403, {"ok": False, "error": "forbidden"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= MAX_BODY:
                self.close_connection = True
                raise RunnerError(413, "Too large.")
            body = json.loads(self.rfile.read(size) or b"{}") if size else {}
            call = Call(ar_core.check_user(self.headers.get("X-Mav-User")), self.headers.get("X-Mav-Owner") == "1",
                        urllib.parse.unquote(self.headers.get("X-Mav-Name", ""))[:80],
                        dict(urllib.parse.parse_qsl(query)), body if isinstance(body, dict) else {})
            m = re.fullmatch(rf"/runs/{RID}/stream", path)
            if m and self.command == "GET":
                return self._stream(call, m.group(1))
            for method, pattern, fn in ROUTES:
                m = re.fullmatch(pattern, path)
                if m and method == self.command:
                    return self._send(200, fn(call, *m.groups()))
            raise RunnerError(404, "not found")
        except RunnerError as exc:
            return self._send(exc.status, {"ok": False, "error": str(exc), **exc.extra})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except json.JSONDecodeError:
            return self._send(400, {"ok": False, "error": "Bad request."})
        except Exception as exc:  # noqa: BLE001
            print(f"[agent-runner] {self.command} {path}: {type(exc).__name__}: {ar_core.Redactor().clean(str(exc))}", flush=True)
            return self._send(500, {"ok": False, "error": "The agent runner had a problem: see its journal."})

    do_GET = do_POST = do_PUT = _handle

    def _stream(self, call: Call, rid: str) -> None:
        """A run's events (SSE), from `from` on, then as they happen."""
        seq = int(call.query["from"]) if call.query.get("from", "").isdigit() else 0
        beat = 1.0 if call.query.get("beat") == "1" else 15.0
        found = ar_runs.events(call.user, rid, seq, beat)
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for item in found:
            chunk = ": ping\n\n" if item is None else f"event: {item[0]}\ndata: {json.dumps(item[1], ensure_ascii=False)}\n\n"
            self.wfile.write(chunk.encode())
            self.wfile.flush()


def main() -> int:
    if not TOKEN:
        print("[agent-runner] MAV_RUNNER_TOKEN is not set", file=sys.stderr)
        return 2
    if os.geteuid() == 0 and os.environ.get("MAV_RUNNER_ROOT_OK") != "1":
        print("[agent-runner] never run this as root: use its own account (mavagent)", file=sys.stderr)
        return 2
    os.umask(0o077)
    ar_core.ensure_layout()
    ar_core.init_db()
    ar_runs.agents_md()
    ar_cli.catalog()
    threading.Thread(target=ar_sandbox.problem, daemon=True).start()
    server = ThreadingHTTPServer((BIND, PORT), Handler)
    server.daemon_threads = True
    print(f"[agent-runner] listening on {BIND}:{PORT}, state in {ar_core.ROOT}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
