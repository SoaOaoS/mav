#!/usr/bin/env python3
"""mav_api — backend of the Mav web app.

Small HTTP server (stdlib) that serves the app, exposes Mav's state (routines,
memory, watch items, helpers, health), lets the owner configure the model,
helpers and connections, and runs the chat through opencode sessions with SSE
streaming. Every /api call needs a session cookie (mav_auth), except the
public routes listed there.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import shutil
import tempfile
import threading
import sys
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import mav_core
import mav_engine
import mav_routines
import mav_store
import mav_chat
import mav_stream
import mav_projects
import mav_voice
import mav_helpers
import mav_media
import mav_agents
import mav_ext

# The server is split by area (mav_core, mav_engine, mav_routines, mav_store,
# mav_chat, mav_stream, mav_media); this module is its entry point and HTTP
# handler. Every other name lives in exactly one of those modules, and
# `mav_api.<name>` still reaches it, for reading and assigning alike (tests
# and tools set mav_api.JOBS_FILE, mav_api.send_push…), so the split changes
# no behaviour.
_PARTS = (mav_core, mav_engine, mav_routines, mav_store, mav_chat, mav_stream, mav_media, mav_projects, mav_voice)
_OWNER = {name: part for part in _PARTS for name in part.__all__}


class _Facade(types.ModuleType):
    def __getattr__(self, name):
        part = _OWNER.get(name)
        if part is None:
            raise AttributeError(f"module 'mav_api' has no attribute {name!r}")
        return getattr(part, name)

    def __setattr__(self, name, value):
        part = _OWNER.get(name)
        if part is not None:
            setattr(part, name, value)
        else:
            super().__setattr__(name, value)


sys.modules[__name__].__class__ = _Facade


def _int(value, default: int = 0) -> int:
    """A number from a query string or a JSON body; `default` when it is
    missing or not a number (a bad value is not a server error)."""
    try:
        return int(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


class _ExtEngine:
    """The engine as the VS Code extension needs it (mav_ext): chats that run
    in a workspace's own folder, and one-shot inline edits."""

    def create_session(self, title: str, agent: str, directory: str, model: str = "") -> str:
        res = mav_core.http_json(f"{mav_core.OPENCODE_URL}/session", method="POST",
                                 body={"title": mav_chat.PREFIX + title[:80]},
                                 headers={"x-opencode-directory": directory}, timeout=10)
        sid = res["id"]
        agent = agent if agent in mav_engine.valid_agents() else ""
        mav_chat.set_session_meta(sid, user=mav_core.uid(), titled=True, title_locked=True,
                                  **({"agent": agent} if agent else {}))
        if model:
            mav_chat.set_session_model(sid, model)
        return sid

    def ask(self, prompt: str, agent: str, directory: str = "", timeout: float = mav_ext.INLINE_TIMEOUT_S) -> str:
        """One answer in a throwaway chat: no memory, no routing, nothing listed."""
        if mav_store.budget_blocked():
            raise mav_ext.ExtError(429, "The monthly budget is used up.")
        headers = {"x-opencode-directory": directory} if directory else {}
        tmp = mav_core.http_json(f"{mav_core.OPENCODE_URL}/session", method="POST",
                                 body={"title": "mav-internal"}, headers=headers, timeout=10)["id"]
        try:
            body = {"parts": [{"type": "text", "text": prompt}], **mav_chat._model_body()}
            if agent in mav_engine.valid_agents():
                body["agent"] = agent
            res = mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/{tmp}/message", method="POST",
                                     body=body, headers=headers, timeout=timeout)
            mav_store.record_usage("inline", [res or {}])
            return mav_chat._part_text((res or {}).get("parts") or []).strip()
        finally:
            mav_chat.delete_session(tmp)


_EXT: dict = {}


def ext_api() -> mav_ext.ExtApi:
    """Tokens and workspaces of the VS Code extension, under BOT_DIR (built
    again when BOT_DIR changes, as tests do)."""
    root = Path(mav_core.BOT_DIR)
    if _EXT.get("root") != root:
        _EXT["root"] = root
        _EXT["api"] = mav_ext.ExtApi(root, engine=_ExtEngine(), meta_get=mav_chat.session_meta,
                                     meta_set=mav_chat.set_session_meta)
    return _EXT["api"]


def _session_directory(sid: str) -> str:
    try:
        return ext_api().session_directory(sid)
    except Exception:  # noqa: BLE001 — never break an engine call over this
        return ""


# Chats of a VS Code workspace run in that workspace's folder (mav_ext).
mav_core.session_directory = _session_directory


class ThreadedHTTPServer(ThreadingHTTPServer):
    """HTTP/1.1 server with keep-alive and a large listen backlog.

    By default http.server stays on HTTP/1.0 (one connection per request) and
    accepts only 5 pending connections — on a cold load, a browser opens
    several in parallel and can get refused/timed out. So we enable keep-alive
    and widen the backlog.
    """

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128
    protocol_version = "HTTP/1.1"


# What a family member may call. Everything else is the owner's: the model,
# connections, helpers, backup, updates, email, interests, usage, channels…
MEMBER_GET = frozenset({
    "/api/auth/state", "/api/health", "/api/status", "/api/version", "/api/agents",
    "/api/briefing", "/api/onboarding", "/api/jobs", "/api/job-templates", "/api/job-results",
    "/api/proactivity", "/api/memory", "/api/watch", "/api/notifications", "/api/notification",
    "/api/sessions", "/api/session", "/api/session/export", "/api/search", "/api/runs",
    "/api/stream", "/api/push/key", "/api/asset", "/api/chart", "/api/download", "/api/media",
    "/api/media/find", "/api/media/get", "/api/media/by-name", "/api/channels", "/api/calendar",
    "/api/models", "/api/sessions/export", "/api/projects", "/api/voice", "/api/helpers",
})
MEMBER_POST = frozenset({
    "/api/onboarding", "/api/onboarding/profile", "/api/onboarding/routines", "/api/briefing",
    "/api/briefing/run", "/api/ask", "/api/session/new", "/api/session/rename", "/api/session/agent",
    "/api/session/pin", "/api/session/delete", "/api/session/abort", "/api/session/interrupt",
    "/api/session/summary", "/api/run/stop", "/api/job/toggle", "/api/job/run", "/api/job/save",
    "/api/job/template", "/api/job/snooze", "/api/job/delete", "/api/routine/detect",
    "/api/proactivity", "/api/watch/add", "/api/watch/remove", "/api/upload", "/api/push/subscribe",
    "/api/push/unsubscribe", "/api/push/test", "/api/push/ack",
    "/api/session/revert", "/api/session/fork", "/api/session/compact", "/api/session/model",
    "/api/run/start", "/api/projects/save", "/api/projects/delete", "/api/session/project",
    "/api/voice/speech", "/api/voice/transcribe", "/api/voice/call", "/api/helpers/stop",
})
MEMBER_POST_PREFIXES = ("/api/auth/", "/api/memory/")
# Everyone signs in to the agents with their own account; what is the owner's
# (AGENTS.md, installing, the lists of models) is refused by the runner.
AGENTS_API = "/api/agents/cli"

# Calls about one chat, and where they carry its id: only its owner may.
SESSION_GET = {"/api/session": "id", "/api/session/export": "id", "/api/stream": "session",
               "/api/helpers": "session"}
SESSION_POST = {"/api/session/rename": "id", "/api/session/agent": "id", "/api/session/pin": "id",
                "/api/session/delete": "id", "/api/session/abort": "id",
                "/api/session/interrupt": "id", "/api/session/summary": "id",
                "/api/run/stop": "id", "/api/ask": "session",
                "/api/session/revert": "id", "/api/session/fork": "id",
                "/api/session/compact": "id", "/api/session/model": "id",
                "/api/run/start": "session", "/api/session/project": "id",
                "/api/voice/call": "session", "/api/helpers/stop": "session"}


# The largest request body read into memory (JSON with base64 uploads); a
# backup restore has its own, larger limit (mav_backup.MAX_UPLOAD).
MAX_BODY = int(os.environ.get("MAV_MAX_BODY", str(64 * 1024 * 1024)))

# Who may embed or script the pages: only Mav itself (fonts from Google;
# images from anywhere, as answers can show them).
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; img-src 'self' data: blob: https:; media-src 'self' data: blob:; "
       "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "mav-api/0.2"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code: int, payload, ctype="application/json", headers=None):
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload, ensure_ascii=False, default=mav_core._json_default).encode()
        else:
            data = payload if isinstance(payload, bytes) else str(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if "Cache-Control" not in (headers or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Frame-Options", "DENY")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    # ---- sign-in -------------------------------------------------------
    def _bearer(self) -> int | None:
        """The account of a VS Code extension token (Authorization: Bearer
        mavx_…), checked once per request; None without a valid one."""
        if not hasattr(self, "_bearer_uid"):
            ip = self.client_address[0] if self.client_address else ""
            self._bearer_uid = ext_api().bearer_uid(self.headers, ip)
        return self._bearer_uid

    def _guard(self, path: str) -> bool:
        """False (and a 401 sent) when this API call needs a session."""
        # An extension token opens the API only, never the app's pages.
        if path.startswith("/api/") and self.headers.get("Authorization") and self._bearer() is not None:
            return True
        if mav_core.AUTH.allowed(path, self.headers.get("Cookie", "")):
            return True
        # A refused request may leave a body unread: never reuse this connection.
        self.close_connection = True
        self._send(401, {"error": "sign in required", "auth": True})
        return False

    def _cross_site(self, path: str) -> bool:
        """True (and a 403 sent) for a browser request made from another site.

        The session cookie is SameSite=Lax, which still rides along a
        top-level GET from another site: enough to start an answer through
        /api/stream. Browsers say where a request comes from (Sec-Fetch-Site,
        Origin); webhooks and scripts send neither and are not affected."""
        if path.startswith("/api/hooks/"):
            return False
        site = self.headers.get("Sec-Fetch-Site", "")
        origin = self.headers.get("Origin", "")
        foreign = site in ("cross-site", "same-site")
        if not foreign and origin and origin != "null":
            host = urllib.parse.urlparse(origin).netloc
            foreign = host != self.headers.get("Host", "")
        if foreign:
            self.close_connection = True
            self._send(403, {"error": "cross-site request refused"})
        return foreign

    def _who(self) -> int:
        """The account this request is for (the owner when sign-in is off)."""
        if self.headers.get("Authorization") and self._bearer() is not None:
            return self._bearer()
        uid = mav_core.AUTH.current(self.headers.get("Cookie", ""))
        return mav_core.DEFAULT_CHAT_ID if uid is None else uid

    def _permitted(self, method: str, path: str, params: dict) -> bool:
        """False (and a 403/404 sent) when the current user may not do this."""
        if not path.startswith("/api/"):
            return True
        if not mav_core.is_owner():
            allowed = (path in MEMBER_GET) if method == "GET" else (
                path in MEMBER_POST or path.startswith(MEMBER_POST_PREFIXES))
            allowed = allowed or path == AGENTS_API or path.startswith(AGENTS_API + "/")
            if not allowed:
                self._send(403, {"error": "Only the owner of this Mav can do that."})
                return False
        key = (SESSION_GET if method == "GET" else SESSION_POST).get(path)
        if key and not mav_chat.can_access(str(params.get(key) or "")):
            # Someone else's chat looks like one that does not exist.
            self._send(404, {"error": "not found"})
            return False
        return True

    def _secure(self) -> bool:
        return bool(getattr(self.server, "is_tls", False)) or (
            self.headers.get("X-Forwarded-Proto", "") == "https"
        )

    def _auth_post(self, path: str, payload: dict):
        who = self.client_address[0] if self.client_address else "?"
        cookie = self.headers.get("Cookie", "")
        if path == "/api/auth/logout":
            return self._send(200, {"ok": True}, headers={
                "Set-Cookie": mav_core.AUTH.set_cookie("", self._secure(), clear=True)})
        if path == "/api/auth/setup":
            if mav_core.AUTH.configured():
                return self._send(409, {"error": "A password is already set. Sign in instead."})
            try:
                mav_core.AUTH.set_password(payload.get("password", ""))
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(200, {"ok": True}, headers={
                "Set-Cookie": mav_core.AUTH.set_cookie(mav_core.AUTH.issue(), self._secure())})
        if path == "/api/auth/login":
            wait = mav_core.AUTH.throttled(who)
            if wait:
                return self._send(429, {"error": f"Too many attempts. Try again in {int(wait) + 1} s."})
            uid = mav_core.AUTH.login(str(payload.get("name") or ""), str(payload.get("password") or ""))
            if uid is None:
                mav_core.AUTH.failed(who)
                return self._send(401, {"error": "Wrong name or password." if mav_core.AUTH.state("")["named"]
                                        else "Wrong password."})
            mav_core.AUTH.succeeded(who)
            return self._send(200, {"ok": True}, headers={
                "Set-Cookie": mav_core.AUTH.set_cookie(mav_core.AUTH.issue(uid), self._secure())})
        if path == "/api/auth/password":
            uid = mav_core.AUTH.user_of(mav_core.AUTH.cookie_token(cookie))
            if mav_core.AUTH.configured() and uid is None:
                return self._send(401, {"error": "sign in required", "auth": True})
            if mav_core.AUTH.configured():
                wait = mav_core.AUTH.throttled(who)
                if wait:
                    return self._send(429, {"error": f"Too many attempts. Try again in {int(wait) + 1} s."})
                if not mav_core.AUTH.check_password(str(payload.get("current") or ""), uid):
                    mav_core.AUTH.failed(who)
                    return self._send(400, {"error": "The current password is wrong."})
            try:
                mav_core.AUTH.set_password(str(payload.get("password") or ""), uid)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            # Every other device is signed out; this one gets a fresh session.
            return self._send(200, {"ok": True}, headers={
                "Set-Cookie": mav_core.AUTH.set_cookie(mav_core.AUTH.issue(uid), self._secure())})
        return self._send(404, {"error": "not found"})

    def _family_post(self, path: str, payload: dict):
        """The owner manages the family: add, rename, reset, remove."""
        auth = mav_core.AUTH
        uid = _int(payload.get("id"))
        try:
            if path == "/api/family/add":
                return self._send(200, {"ok": True, "member": auth.add_member(
                    str(payload.get("name") or ""), str(payload.get("password") or ""))})
            if path == "/api/family/rename":
                return self._send(200, {"ok": True, "name": auth.rename(uid, str(payload.get("name") or ""))})
            if path == "/api/family/password":
                if uid == mav_core.DEFAULT_CHAT_ID:
                    return self._send(400, {"error": "Change your own password under Password."})
                auth.set_password(str(payload.get("password") or ""), uid)
                return self._send(200, {"ok": True})
            if path == "/api/family/remove":
                if not auth.remove_member(uid):
                    return self._send(404, {"error": "No such member."})
                return self._send(200, {"ok": True, "removed": mav_store.forget_account(uid)})
        except ValueError as exc:
            return self._send(400, {"error": str(exc)})
        return self._send(404, {"error": "not found"})

    def _restore(self):
        """Replace everything with an uploaded backup (raw .tar.gz body).

        Needs a session *and* the password again (X-Mav-Password): a restore
        rewrites the API keys, the helpers and the password itself.
        """
        # A refusal leaves the upload unread: never reuse this connection.
        self.close_connection = True
        if not self._guard("/api/backup/restore"):
            return
        if not mav_core.is_owner():
            return self._send(403, {"error": "Only the owner of this Mav can do that."})
        who = self.client_address[0] if self.client_address else "?"
        if mav_core.AUTH.configured():
            wait = mav_core.AUTH.throttled(who)
            if wait:
                return self._send(429, {"error": f"Too many attempts. Try again in {int(wait) + 1} s."})
            if not mav_core.AUTH.check_password(self.headers.get("X-Mav-Password", "")):
                mav_core.AUTH.failed(who)
                return self._send(403, {"error": "Wrong password."})
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = 0
        if n <= 0 or n > mav_core.mav_backup.MAX_UPLOAD:
            return self._send(413 if n > 0 else 400, {"error": "Send a Mav backup (.tar.gz)."})
        data = self.rfile.read(n)
        try:
            res = mav_core.mav_backup.restore(mav_store.backup_places(), data)
        except mav_core.mav_backup.BackupError as exc:
            return self._send(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": f"Restore failed: {exc}"})
        res["restart"] = mav_engine.restart_engine()
        return self._send(200, res)

    def _agent_memory(self):
        """The assistant's memory tools (dashboard/tools/mav_memory.py): a
        token instead of a session, and the memory of whoever is talking to
        it right now, never anyone else's."""
        self.close_connection = True
        import hmac  # noqa: PLC0415

        got = self.headers.get("X-Mav-Agent-Token", "")
        if not got or not hmac.compare_digest(got.encode(), mav_engine.agent_token().encode()):
            return self._send(403, {"ok": False, "error": "forbidden"})
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            size = 0
        if size > 64 * 1024:
            return self._send(413, {"ok": False, "error": "Too large."})
        payload = self._body()
        who = mav_stream.asking_user()
        if who is None:
            return self._send(409, {"ok": False, "error": "Could not tell whose conversation this is: try again "
                                    "in a moment, or say it in the answer instead."})
        try:
            with mav_core.as_user(who):
                res = mav_store.agent_memory(payload)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "error": f"Memory unavailable: {exc}"}
        return self._send(200 if res.get("ok") else 400, res)

    def _agent_git(self):
        """The assistant's Git tools (dashboard/tools/mav_git.py): the same
        GitHub/GitLab accounts as the coding agents, for whoever is talking."""
        self.close_connection = True
        import hmac  # noqa: PLC0415

        got = self.headers.get("X-Mav-Agent-Token", "")
        if not got or not hmac.compare_digest(got.encode(), mav_engine.agent_token().encode()):
            return self._send(403, {"ok": False, "error": "forbidden"})
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            size = 0
        if size > 256 * 1024:
            return self._send(413, {"ok": False, "error": "Too large."})
        payload = self._body()
        who = mav_stream.asking_user()
        if who is None:
            return self._send(409, {"ok": False, "error": "Could not tell whose conversation this is: try again "
                                    "in a moment, or say it in the answer instead."})
        try:
            with mav_core.as_user(who):
                res = mav_agents.agent_git(payload)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "error": f"Git unavailable: {exc}"}
        return self._send(200 if res.get("ok") else 400, res)

    def _sse_open(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _params(self) -> dict:
        _, _, query = self.path.partition("?")
        out = {}
        if query:
            for pair in query.split("&"):
                if not pair:
                    continue
                k, _, v = pair.partition("=")
                out[urllib.parse.unquote_plus(k)] = urllib.parse.unquote_plus(v)
        return out

    def do_GET(self):
        path, _, _ = self.path.partition("?")
        p = self._params()
        if not self._guard(path):
            return
        # The one GET that acts: starting an answer.
        if path == "/api/stream" and p.get("prompt") and self._cross_site(path):
            return
        with mav_core.as_user(self._who()):
            if self._permitted("GET", path, p):
                self._get(path, p)

    def _get(self, path: str, p: dict):
        try:
            if path.startswith("/api/ext/"):
                return self._ext("GET", path, p, {})
            if path == AGENTS_API or path.startswith(AGENTS_API + "/"):
                return self._agents("GET", path, p, {})
            if path == "/api/auth/state":
                return self._send(200, mav_core.AUTH.state(self.headers.get("Cookie", "")))
            if path == "/api/projects":
                return self._send(200, mav_projects.list_projects())
            if path == "/api/voice":
                # The owner sets Mav's voice up; everyone may use it.
                st = mav_voice.status(str(p.get("warm") or "")[:20], str(p.get("lang") or "")[:20])
                return self._send(200, {**mav_voice.get_settings(), "status": st} if mav_core.is_owner() else st)
            if path == "/api/voice/piper":
                return self._send(200, mav_voice.piper_state())
            if path == "/api/helpers":
                return self._send(200, {"helpers": mav_helpers.helpers_of(str(p.get("session") or ""))})
            if path == "/api/health":
                return self._send(200, {"ok": True, "ts": int(time.time())})
            if path == "/api/briefing":
                return self._send(200, mav_routines.get_briefing())
            if path == "/api/onboarding":
                return self._send(200, mav_routines.get_onboarding())
            if path == "/api/usage":
                if mav_core.USAGE is None:
                    return self._send(200, {"available": False})
                days = max(1, min(_int(p.get("days"), 30), 400))
                return self._send(200, {"available": True, **mav_core.USAGE.summary(days),
                                        "speed": mav_core.USAGE.speed_summary(days)})
            if path == "/api/status":
                return self._send(200, mav_engine.get_status())
            if path == "/api/jobs":
                return self._send(200, mav_routines.get_jobs())
            if path == "/api/job-templates":
                return self._send(200, mav_routines.job_templates(p.get("lang", "en")))
            if path == "/api/job-results":
                return self._send(200, mav_routines.get_job_results())
            if path == "/api/proactivity":
                return self._send(200, mav_routines.get_proactivity())
            if path == "/api/drafts":
                return self._send(200, mav_store.get_drafts(p.get("status", "pending")))
            if path == "/api/actions":
                return self._send(200, mav_store.get_actions())
            if path == "/api/events":
                return self._send(200, mav_routines.get_events(max(1, min(_int(p.get("limit"), 30), 500))))
            if path == "/api/mail/status":
                return self._send(200, mav_store.mail_config())
            if path == "/api/memory":
                return self._send(200, mav_store.get_memory())
            if path == "/api/watch":
                return self._send(200, mav_routines.get_watch())
            if path == "/api/interests":
                return self._send(200, mav_store.get_interests())
            if path == "/api/notifications":
                return self._send(200, mav_store.get_notifications())
            if path == "/api/notification":
                return self._send(200, mav_store.get_notification(_int(p.get("id"))))
            if path == "/api/agents":
                return self._send(200, mav_engine.get_agents())
            if path == "/api/connections":
                return self._send(200, {"connections": mav_engine.get_connections()})
            if path == "/api/config":
                return self._send(200, mav_engine.config_snapshot())
            if path == "/api/config/agents":
                return self._send(200, mav_engine.read_agents())
            if path == "/api/config/mcp":
                return self._send(200, mav_engine.read_mcp())
            if path == "/api/config/engine":
                return self._send(200, mav_engine.engine_status())
            if path == "/api/config/code":
                return self._send(200, mav_engine.code_state())
            if path == "/api/config/provider":
                return self._send(200, mav_engine.provider_snapshot())
            if path == "/api/config/mcp/catalog":
                return self._send(200, mav_engine.mcp_catalog())
            if path == "/api/config/mcp/status":
                return self._send(200, {"status": mav_engine.mcp_status()})
            if path == "/api/version":
                return self._send(200, mav_engine.version_info(p.get("refresh") == "1"))
            if path == "/api/update/status":
                return self._send(200, mav_engine.update_status())
            if path == "/api/config/agent-files":
                return self._send(200, mav_engine.list_agent_files())
            if path == "/api/config/agent-file":
                return self._send(200, mav_engine.read_agent_file(p.get("name", "")))
            if path == "/api/sessions":
                return self._send(200, {"sessions": mav_chat.list_sessions()})
            if path == "/api/session":
                sid = p.get("id", "")
                if not sid:
                    return self._send(400, {"error": "missing id"})
                run = mav_stream.get_run(sid)
                running = bool(run and run.status == "running")
                info = mav_chat.session_info(sid)
                msgs = mav_chat.session_messages(sid, revert_from=(info.get("revert") or {}).get("messageID", ""))
                if running:
                    # The answer in progress belongs to the live stream: sending
                    # it here too is what showed the last answer twice.
                    msgs = mav_chat._drop_open_turn(msgs)
                meta = mav_chat.session_meta(sid)
                return self._send(200, {
                    "id": sid,
                    "title": str(info.get("title", ""))[len(mav_chat.PREFIX):],
                    "agent": meta.get("agent", ""),
                    "model": meta.get("model", ""),
                    "cli_model": meta.get("cli_model") or {},
                    "cli_workspace": meta.get("cli_workspace", ""),
                    "messages": msgs,
                    "running": running,
                })
            if path == "/api/session/export":
                sid = p.get("id", "")
                md = mav_chat.export_session_markdown(sid)
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="mav-conversation.md"')
                data = md.encode()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/sessions/export":
                buf = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
                mav_chat.export_all(buf)
                size = buf.tell()
                buf.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 'attachment; filename="mav-chats-' + time.strftime("%Y%m%d") + '.zip"')
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                shutil.copyfileobj(buf, self.wfile)
                return
            if path == "/api/models":
                return self._send(200, mav_engine.model_choices(p.get("refresh") == "1"))
            if path == "/api/config/websearch":
                return self._send(200, mav_engine.websearch_state())
            if path == "/api/config/routing":
                if mav_core.USAGE is None:
                    return self._send(200, {"mode": "off", "small_model": ""})
                return self._send(200, {"mode": mav_core.USAGE.routing(), "small_model": mav_core.USAGE.small_model()})
            if path == "/api/metrics":
                return self._send(200, mav_engine.metrics_text(), "text/plain; version=0.0.4; charset=utf-8")
            if path == "/api/search":
                return self._send(200, mav_store.global_search(p.get("q", "")))
            if path == "/api/push/key":
                return self._send(200, {"key": mav_media.push_public_key()})
            if path == "/api/backup":
                buf = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)
                mav_core.mav_backup.create(mav_store.backup_places(), buf, include_chats=p.get("chats", "1") != "0")
                size = buf.tell()
                buf.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Disposition",
                                 'attachment; filename="mav-backup-' + time.strftime("%Y%m%d-%H%M") + '.tar.gz"')
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                shutil.copyfileobj(buf, self.wfile)
                return
            if path == "/api/backup/safety":
                return self._send(200, {"copies": mav_core.mav_backup.safety_copies(mav_store.backup_places())})
            if path == "/api/calendar":
                return self._send(200, mav_store.calendar_view())
            if path == "/api/webhook":
                return self._send(200, {"token": mav_routines.hook_token()})
            if path == "/api/family":
                return self._send(200, {"accounts": mav_core.AUTH.accounts(),
                                        "enabled": mav_core.AUTH.enabled and mav_core.AUTH.configured()})
            if path == "/api/channels":
                if mav_core.occhannels is None or not mav_core.is_owner():
                    return self._send(200, {"channels": [], "types": {}, "public_url": ""})
                return self._send(200, mav_core.occhannels.public_view())
            if path == "/api/asset":
                res = mav_media.serve_asset(p.get("path", ""))
                if not res:
                    return self._send(404, "asset not found", "text/plain")
                data, mime = res
                return self._send(200, data, mime)
            if path == "/api/chart":
                try:
                    return self._send(200, mav_media.chart_data(p.get("symbol", ""), p.get("range", "1mo")))
                except Exception:
                    return self._send(404, {"error": "chart unavailable"})
            if path == "/api/download":
                mav_media.sync_files_dir()
                res = mav_media.download_response(p.get("path", ""))
                if not res:
                    return self._send(404, "file not found", "text/plain")
                data, mime, fname = res
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="' + fname.replace('"', "") + '"',
                )
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/media":
                mav_media.sync_media_dir()
                return self._send(200, mav_media.list_media())
            if path == "/api/media/find":
                mav_media.sync_media_dir()
                return self._send(200, {"media": mav_media.find_media(p.get("q", ""))})
            if path == "/api/media/get":
                mid = p.get("id", "")
                hit = next((i for i in mav_media._media_load() if i.get("id") == mid), None)
                if not hit:
                    return self._send(404, "media not found", "text/plain")
                res = mav_media.serve_asset(hit["path"])
                if not res:
                    return self._send(404, "media not found", "text/plain")
                data, mime = res
                return self._send(200, data, mime)
            if path == "/api/media/by-name":
                name = p.get("name", "")
                hits = mav_media.find_media(name)
                if not hits:
                    return self._send(404, "media not found", "text/plain")
                res = mav_media.serve_asset(hits[0]["path"])
                if not res:
                    return self._send(404, "media not found", "text/plain")
                data, mime = res
                return self._send(200, data, mime)
            if path == "/api/runs":
                return self._send(200, {"runs": mav_stream.runs_view()})
            if path == "/api/stream":
                return self._stream(p)
            return self._static(path)
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})

    def _run_start(self, payload: dict):
        """Start an answer from a POST body, then read it with /api/stream.

        The prompt travels in the body, so a long message (a pasted document)
        is never cut by the size limit of an address."""
        sid = str(payload.get("session") or "")
        prompt = str(payload.get("prompt") or "").strip()
        if not sid or not prompt:
            return self._send(400, {"ok": False, "error": "A chat and a message are needed."})
        run = mav_stream.get_run(sid)
        if run is not None and run.status == "running":
            return self._send(409, {"ok": False, "error": "already running", "session": sid})
        files = [mav_media._guess_file(x if isinstance(x, dict) else {"url": x})
                 for x in payload.get("files") or [] if isinstance(x, (dict, str))]
        voice = bool(payload.get("voice"))
        via = mav_chat.via_of(payload.get("via") or ("voice" if voice else ""))
        if via == "task" and payload.get("task"):
            # A helper's report, told now: its text comes from the helper, once.
            prompt = mav_helpers.claim(sid, str(payload.get("task") or ""))
            if prompt is None:
                return self._send(409, {"ok": False, "error": "That report was already given.", "session": sid})
        mav_stream.start_run(prompt, sid, str(payload.get("agent") or ""), files, voice=voice, via=via,
                             cut=str(payload.get("cut") or "")[:400] if voice else "")
        return self._send(200, {"ok": True, "session": sid})

    def _stream(self, p: dict):
        """Start a new answer, or attach to the one already running.

        A reconnect (the tab came back, the phone woke up) passes no prompt and
        a `from` cursor: the events it missed are replayed from the run buffer,
        then the live stream continues. Leaving never aborts the generation —
        only an explicit stop does.
        """
        sid = p.get("session", "")
        from_seq = max(0, _int(p.get("from")))
        prompt = (p.get("prompt") or "").strip()
        run = mav_stream.get_run(sid) if sid else None

        if not prompt and not run:
            return self._send(400, {"error": "missing prompt"})
        if prompt and (run is None or run.status != "running"):
            files = []
            if p.get("files"):
                try:
                    raw = json.loads(p["files"])
                    for item in raw:
                        if isinstance(item, str):
                            files.append(mav_media._guess_file({"url": item}))
                        elif isinstance(item, dict):
                            files.append(mav_media._guess_file(item))
                except Exception:
                    pass
            run = mav_stream.start_run(prompt, sid, p.get("agent", ""), files)
        elif prompt and run.status == "running":
            # A message while this session already runs is queued by the client;
            # never silently replace a live generation.
            return self._send(409, {"error": "already running", "session": sid})

        self._sse_open()
        try:
            for chunk in run.follow(from_seq):
                self.wfile.write(chunk.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # The client left: the run keeps going. It will be reattachable.
            pass
        except Exception as exc:  # noqa: BLE001
            try:
                self.wfile.write(mav_stream._sse("error", {"message": str(exc)}).encode())
            except Exception:
                pass

    def _ext(self, method: str, path: str, params: dict, body: dict):
        """The VS Code extension's calls (mav_ext): owner only, like every
        path missing from MEMBER_GET/MEMBER_POST."""
        status, payload, ctype = ext_api().dispatch(method, path, params, body, owner=mav_core.uid())
        return self._send(status, payload, ctype)

    def do_DELETE(self):
        """Only the extension uses DELETE (a token, a workspace)."""
        path, _, _ = self.path.partition("?")
        p = self._params()
        self.close_connection = True
        if not self._guard(path) or self._cross_site(path):
            return
        with mav_core.as_user(self._who()):
            if not self._permitted("DELETE", path, p):
                return
            if not path.startswith("/api/ext/"):
                return self._send(405, {"error": "method not allowed"})
            try:
                return self._ext("DELETE", path, p, {})
            except Exception as exc:  # noqa: BLE001
                return self._send(500, {"error": str(exc)})

    def _agents(self, method: str, path: str, params: dict, payload: dict):
        """Claude Code and Codex (mav_agents): passed on to their runner."""
        rest = path[len(AGENTS_API):]
        rid = mav_agents.stream_path(rest)
        if rid and method == "GET":
            found = mav_agents.run_stream(rid, max(0, _int(params.get("from"))))
            try:
                first = next(found, "")  # a run that is not theirs: a 404, not a stream
            except mav_agents.occli.RunnerError as exc:
                return self._send(exc.status, {"ok": False, "error": str(exc)})
            self._sse_open()
            try:
                self.wfile.write(first.encode())
                for chunk in found:
                    self.wfile.write(chunk.encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError, mav_agents.occli.RunnerError):
                pass  # the page left, or the runner stopped: the page asks again
            return None
        status, answer = mav_agents.handle(method, rest, params, payload)
        return self._send(status, answer)

    def do_PUT(self):
        """Only the agents' settings use PUT (POST does the same)."""
        path, _, _ = self.path.partition("?")
        if not path.startswith(AGENTS_API + "/"):
            self.close_connection = True
            return self._send(405, {"error": "method not allowed"})
        return self.do_POST()

    def do_POST(self):
        path, _, _ = self.path.partition("?")
        if path == "/api/agent/memory":
            return self._agent_memory()
        if path == "/api/agent/git":
            return self._agent_git()
        if path == "/api/backup/restore":
            if self._cross_site(path):
                return
            with mav_core.as_user(self._who()):
                return self._restore()
        # Nothing is read from a request that is not allowed in.
        if not self._guard(path) or self._cross_site(path):
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
        except ValueError:
            size = 0
        if size > MAX_BODY:
            self.close_connection = True
            return self._send(413, {"error": "Too large."})
        payload = self._body()
        with mav_core.as_user(self._who()):
            if self._permitted("POST", path, payload):
                self._post(path, payload)

    def _post(self, path: str, payload: dict):
        try:
            if path.startswith("/api/ext/"):
                return self._ext("POST", path, self._params(), payload)
            if path.startswith(AGENTS_API + "/"):
                return self._agents(self.command, path, self._params(), payload)
            if self.command != "POST":
                return self._send(405, {"error": "method not allowed"})
            if path.startswith("/api/auth/"):
                return self._auth_post(path, payload)
            if path.startswith("/api/family/"):
                return self._family_post(path, payload)
            if path == "/api/onboarding":
                return self._send(200, mav_routines.set_onboarding(bool(payload.get("done", True))))
            if path == "/api/onboarding/profile":
                return self._send(200, mav_routines.onboarding_profile(payload))
            if path == "/api/onboarding/routines":
                res = mav_routines.onboarding_routines(payload)
                return self._send(200 if res.get("created") or res.get("ok") else 400, res)
            if path == "/api/briefing":
                return self._send(200, mav_routines.set_briefing(bool(payload.get("enabled")),
                                                    str(payload.get("time") or "")))
            if path == "/api/briefing/run":
                return self._send(200, mav_routines.run_briefing_now())
            if path == "/api/usage/budget":
                if mav_core.USAGE is None:
                    return self._send(400, {"error": "Usage tracking unavailable."})
                try:
                    b = mav_core.USAGE.set_budget(float(payload.get("monthly_usd") or 0),
                                         str(payload.get("action") or "warn"))
                except (TypeError, ValueError) as exc:
                    return self._send(400, {"error": str(exc)})
                return self._send(200, {"ok": True, "budget": b})
            if path == "/api/usage/fallback":
                res = mav_engine.fallback_set(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/usage/small-model":
                if mav_core.USAGE is None:
                    return self._send(400, {"error": "Usage tracking unavailable."})
                ref = str(payload.get("model") or "").strip()
                if ref and "/" not in ref:
                    return self._send(400, {"error": "Use provider/model, e.g. anthropic/claude-haiku-4-5."})
                mav_core.USAGE.set_small_model(ref)
                return self._send(200, {"ok": True, "small_model": ref})
            if path == "/api/ask":
                prompt = (payload.get("prompt") or "").strip()
                if not prompt:
                    return self._send(400, {"error": "missing prompt"})
                # A program asking (the command line, a script): tagged "api" unless it says.
                via = mav_chat.via_of(payload.get("via") or "api")
                return self._send(200, {"answer": mav_stream.ask(prompt, payload.get("agent", ""), payload.get("session", ""),
                                                                 payload.get("files"), via=via)})
            if path == "/api/session/new":
                res = mav_chat.create_session(payload.get("title", ""), payload.get("agent", ""))
                if payload.get("project"):
                    mav_projects.set_chat_project(res["id"], str(payload["project"]))
                    res["project"] = str(payload["project"])
                return self._send(200, res)
            if path == "/api/voice/save":
                res = mav_voice.save_settings(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/voice/speech":
                res = mav_voice.speech(str(payload.get("text") or ""), str(payload.get("lang") or ""),
                                       payload.get("rate") or 1.0)
                if isinstance(res, dict):
                    return self._send(400, {"ok": False, **res})
                return self._send(200, res[0], ctype=res[1])
            if path == "/api/voice/call":
                # The call checks in: where the person is, and the helpers' news.
                sid = str(payload.get("session") or "")
                if payload.get("end"):
                    return self._send(200, mav_helpers.hang_up(sid))
                return self._send(200, mav_helpers.call(sid, str(payload.get("phase") or ""),
                                                        bool(payload.get("heard"))))
            if path == "/api/helpers/stop":
                res = mav_helpers.stop(str(payload.get("session") or ""), str(payload.get("id") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/voice/piper/install":
                return self._send(200, mav_voice.piper_install())
            if path in ("/api/voice/piper/download", "/api/voice/piper/remove"):
                fn = mav_voice.piper_download if path.endswith("download") else mav_voice.piper_remove
                res = fn(str(payload.get("key") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/voice/piper/use":
                res = mav_voice.piper_use(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/voice/transcribe":
                try:
                    audio = base64.b64decode(str(payload.get("audio") or ""), validate=True)
                except (ValueError, TypeError):
                    return self._send(400, {"ok": False, "error": "That recording could not be read."})
                res = mav_voice.transcribe(audio, str(payload.get("mime") or ""), str(payload.get("lang") or ""))
                return self._send(400 if res.get("error") else 200, {"ok": not res.get("error"), **res})
            if path == "/api/projects/save":
                res = mav_projects.save_project(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/projects/delete":
                res = mav_projects.delete_project(str(payload.get("id") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/project":
                res = mav_projects.set_chat_project(str(payload.get("id") or ""), str(payload.get("project") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/rename":
                ok = mav_chat.rename_session(payload.get("id", ""), payload.get("title", ""))
                if ok:  # a title chosen by the user is never auto-replaced
                    mav_chat.set_session_meta(payload.get("id", ""), title_locked=True, titled=True)
                return self._send(200 if ok else 400, {"ok": ok})
            if path == "/api/session/agent":
                mav_chat.set_session_meta(payload.get("id", ""), agent=(payload.get("agent") or "").strip())
                return self._send(200, {"ok": True})
            if path == "/api/session/pin":
                mav_chat.set_session_meta(payload.get("id", ""), pinned=bool(payload.get("pinned")))
                return self._send(200, {"ok": True})
            if path == "/api/session/delete":
                ok = mav_chat.delete_session(payload.get("id", ""))
                return self._send(200 if ok else 400, {"ok": ok})
            if path == "/api/session/abort":
                mav_stream.abort_session(payload.get("id", ""))
                return self._send(200, {"ok": True})
            if path == "/api/session/interrupt":
                return self._send(200, mav_stream.interrupt_session(payload.get("id", "")))
            if path == "/api/run/stop":
                return self._send(200, mav_stream.stop_run(payload.get("id", "")))
            if path == "/api/run/start":
                return self._run_start(payload)
            if path == "/api/session/revert":
                sid = payload.get("id", "")
                mid = str(payload.get("message") or "") or mav_chat.last_user_message(sid)
                res = mav_chat.revert_to(sid, mid)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/fork":
                res = mav_chat.fork_session(payload.get("id", ""), str(payload.get("message") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/compact":
                res = mav_chat.compact_session(payload.get("id", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/model":
                res = mav_chat.set_session_model(payload.get("id", ""), str(payload.get("model") or ""),
                                                 None if payload.get("workspace") is None else str(payload["workspace"]))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/routing":
                if mav_core.USAGE is None:
                    return self._send(400, {"error": "Usage tracking unavailable."})
                mode = str(payload.get("mode") or "")
                if mode == "auto" and not mav_core.USAGE.small_model():
                    return self._send(400, {"error": "Choose a fast model first (Model for background work)."})
                try:
                    mav_core.USAGE.set_routing(mode)
                except ValueError as exc:
                    return self._send(400, {"error": str(exc)})
                return self._send(200, {"ok": True, "mode": mode})
            if path == "/api/config/websearch":
                res = mav_engine.websearch_set(bool(payload.get("enabled")))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/session/summary":
                sid = payload.get("id", "")
                s = mav_chat.summarize_session(sid)
                return self._send(200, {"summary": s})
            if path == "/api/job/toggle":
                ok = mav_routines.set_job_enabled(payload.get("name", ""), bool(payload.get("enabled")))
                return self._send(200 if ok else 404, {"ok": ok})
            if path == "/api/job/run":
                res = mav_routines.run_job_now(payload.get("name", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/job/save":
                res = mav_routines.save_job(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/job/template":
                res = mav_routines.template_to_job(payload.get("id", ""), name=payload.get("name", ""),
                                      lang=str(payload.get("lang") or "en"))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/job/snooze":
                until = _int(payload.get("until"))
                ok = mav_routines.snooze_job(payload.get("name", ""), until)
                return self._send(200 if ok else 404, {"ok": ok})
            if path == "/api/job/delete":
                ok = mav_routines.delete_job(payload.get("name", ""))
                return self._send(200 if ok else 404, {"ok": ok})
            if path == "/api/routine/detect":
                return self._send(200, mav_routines.detect_routine(payload.get("text", "")))
            if path == "/api/proactivity":
                res = mav_routines.set_proactivity(payload.get("level", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/add":
                res = mav_store.draft_action("add", payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/status":
                res = mav_store.draft_action("status", payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/delete":
                res = mav_store.draft_action("delete", payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/notify":
                res = mav_store.draft_notify(_int(payload.get("id")))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/edit":
                res = mav_store.draft_action("edit", payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/drafts/send":
                res = mav_store.send_draft(_int(payload.get("id")))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/mail/save":
                res = mav_store.mail_save(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/mail/test":
                return self._send(200, mav_store.mail_test(payload))
            if path == "/api/mail/forget":
                return self._send(200, mav_store.mail_forget())
            if path == "/api/mail/reply-draft":
                res = mav_store.mail_reply_draft(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/webhook/new":
                res = mav_routines.new_hook_token()
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/hooks/event":
                res = mav_routines.hook_event(
                    payload.get("kind", "custom"),
                    payload.get("payload") or payload,
                    str(payload.get("token") or ""),
                    signed_in=mav_core.AUTH.current(self.headers.get("Cookie", "")) is not None,
                )
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/actions/start":
                res = mav_routines.start_action(
                    payload.get("prompt", ""),
                    payload.get("name", ""),
                    payload.get("agent", ""),
                )
                return self._send(200 if res.get("ok") else 400, res)
            if path.startswith("/api/memory/"):
                res = mav_store.memory_action(path[len("/api/memory/"):], payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/provider":
                res = mav_engine.provider_save(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/provider/test":
                return self._send(200, mav_engine.provider_test(payload))
            if path == "/api/config/code":
                res = mav_engine.code_set(bool(payload.get("enabled")))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/mcp/install":
                res = mav_engine.install_from_catalog(payload.get("id", ""), payload.get("values") or {})
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/mcp/oauth/start":
                res = mav_engine.mcp_oauth_start(payload.get("name", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/mcp/oauth/callback":
                res = mav_engine.mcp_oauth_callback(payload.get("name", ""), payload.get("code", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/mcp/oauth/remove":
                res = mav_engine.mcp_oauth_remove(payload.get("name", ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/update":
                res = mav_engine.start_update()
                return self._send(200 if res.get("ok") else 500, res)
            if path == "/api/interests/add":
                res = mav_store.add_interest(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/interests/update":
                res = mav_store.update_interest(payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/interests/delete":
                return self._send(200, mav_store.delete_interest(str(payload.get("key") or "")))
            if path == "/api/interests/feedback":
                return self._send(200, mav_store.interest_feedback(
                    str(payload.get("key") or ""), bool(payload.get("positive"))))
            if path == "/api/interests/open":
                res = mav_store.interest_context(str(payload.get("key") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/interests/autonomy":
                res = mav_store.set_interests_autonomy(str(payload.get("level") or ""))
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/interests/apply":
                res = mav_store.selfinit_apply()
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/watch/add":
                ok = mav_routines.watch_add(payload.get("kind", ""), payload.get("target", ""))
                return self._send(200 if ok else 400, {"ok": ok})
            if path == "/api/watch/remove":
                ok = mav_routines.watch_remove(_int(payload.get("id")))
                return self._send(200, {"ok": ok})
            if path == "/api/upload":
                f = mav_chat.save_upload(payload.get("name", "fichier"), payload.get("data", ""), payload.get("mime", ""))
                return self._send(200, f)
            if path == "/api/push/subscribe":
                # Record the device for diagnostics (headless vs real phone).
                try:
                    payload["_ua"] = self.headers.get("User-Agent", "")[:200]
                except Exception:
                    pass
                ok = mav_media.push_subscribe(payload)
                return self._send(200, {"ok": ok})
            if path.startswith("/api/calendar/"):
                res = mav_store.calendar_action(path[len("/api/calendar/"):], payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path.startswith("/api/channels/"):
                res = mav_store.channels_action(path[len("/api/channels/"):], payload)
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/push/unsubscribe":
                ok = mav_media.push_unsubscribe(payload.get("endpoint", ""))
                return self._send(200, {"ok": ok})
            if path == "/api/push/test":
                n = mav_media.send_push("Mav", "This is a test notification.")
                return self._send(200, {"sent": n})
            if path == "/api/push/ack":
                # Service worker acknowledgement: proves the push actually
                # reached the device (delivery diagnostics).
                try:
                    mav_core.pg_exec(
                        "insert into notifications (ts, chat_id, topic, title, body, channels, delivered) "
                        "values (%s, %s, %s, %s, %s, %s, %s)",
                        (int(time.time()), mav_core.uid(), "push_ack",
                         str(payload.get("title", ""))[:200],
                         str(payload.get("body", ""))[:500],
                         ["ack"], True),
                    )
                except Exception:
                    pass
                return self._send(200, {"ok": True})
            if path == "/api/config/agents":
                text = payload.get("text")
                if not isinstance(text, str):
                    return self._send(400, {"error": "text required"})
                res = mav_engine.write_agents(text)
                return self._send(200 if res.get("ok") else 500, res)
            if path == "/api/config/mcp":
                res = mav_engine.write_mcp(payload.get("mcp"))
                return self._send(200 if res.get("ok") else 500, res)
            if path == "/api/config/restart":
                res = mav_engine.restart_engine()
                return self._send(200, res)
            if path == "/api/config/agent-file":
                res = mav_engine.write_agent_file(
                    (payload.get("name") or "").strip(),
                    payload.get("text", ""),
                )
                return self._send(200 if res.get("ok") else 400, res)
            if path == "/api/config/agent-file/delete":
                res = mav_engine.delete_agent_file((payload.get("name") or "").strip())
                return self._send(200 if res.get("ok") else 400, res)
            return self._send(404, {"error": "not found"})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": str(exc)})

    # What the web app is made of; nothing else in its folder is served
    # (the server's code, tools, keys, dotfiles).
    STATIC_TYPES = {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".webmanifest": "application/manifest+json",
        ".json": "application/json",
        ".ico": "image/x-icon",
        ".woff2": "font/woff2",
        ".crt": "application/x-x509-ca-cert",
        ".cer": "application/x-x509-ca-cert",
        ".pem": "application/x-pem-file",
    }

    def _static(self, path: str):
        if path == "/":
            path = "/index.html"
        rel = urllib.parse.unquote(path).lstrip("/")
        parts = rel.split("/")
        if parts[0] in ("server", "tools") or any(x.startswith(".") for x in parts):
            return self._send(404, "not found", "text/plain")
        if parts[0] == "certs" and rel not in ("certs/ca.crt", "certs/ca.cer"):
            return self._send(404, "not found", "text/plain")
        try:
            target = mav_core.inside(mav_core.STATIC_DIR, rel)
        except ValueError:
            return self._send(404, "not found", "text/plain")
        ctype = self.STATIC_TYPES.get(target.suffix)
        if not ctype or not target.is_file():
            return self._send(404, "not found", "text/plain")
        etag, raw, gz = _static_file(target)
        # Checked on every load (no-cache), but an unchanged file costs a
        # 304 and no body; text goes compressed. An update still shows at once.
        headers = {"Cache-Control": "no-cache", "ETag": etag, "Vary": "Accept-Encoding"}
        if etag in (self.headers.get("If-None-Match") or ""):
            self.send_response(304)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            return None
        if gz is not None and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            return self._send(200, gz, ctype, {**headers, "Content-Encoding": "gzip"})
        return self._send(200, raw, ctype, headers)


_STATIC_CACHE: dict = {}
_STATIC_LOCK = threading.Lock()


def _static_file(target: Path) -> tuple[str, bytes, bytes | None]:
    """(ETag, bytes, gzipped bytes or None) of a web app file, read and
    compressed once per version of the file."""
    st = target.stat()
    key = str(target)
    with _STATIC_LOCK:
        hit = _STATIC_CACHE.get(key)
        if hit and hit[0] == (st.st_mtime_ns, st.st_size):
            return hit[1]
    raw = target.read_bytes()
    gz = None
    if target.suffix in (".html", ".js", ".css", ".svg", ".json", ".webmanifest") and len(raw) > 1024:
        gz = gzip.compress(raw, compresslevel=6, mtime=0)
    entry = (f'"{st.st_mtime_ns:x}-{st.st_size:x}"', raw, gz)
    with _STATIC_LOCK:
        _STATIC_CACHE[key] = ((st.st_mtime_ns, st.st_size), entry)
    return entry


def main():
    import ssl

    # Fast-answer defaults and the assistant's memory tools, for installs made
    # before them: once, then the engine restarts to take them up.
    changed = []
    for what, step in (("model tuned for faster answers", lambda: mav_core.mav_provider.tune(mav_core._config_dir())),
                       ("memory tools set up", mav_engine.ensure_memory_tool),
                       ("git tools set up", mav_engine.ensure_git_tool),
                       ("engine set up for an assistant", mav_engine.ensure_engine_defaults)):
        try:
            if step():
                changed.append(what)
        except Exception as exc:  # noqa: BLE001
            print(f"[mav web] {what}: failed ({exc})", flush=True)
    try:
        mav_agents.sync_agents_base(0)
        mav_agents.sync_access()
    except Exception:  # noqa: BLE001
        pass
    if changed:
        print(f"[mav web] {', '.join(changed)}: restarting the engine", flush=True)
        # Beside the web app: a restart through systemctl can take seconds.
        threading.Thread(target=mav_engine.restart_engine, name="engine-restart", daemon=True).start()

    # The database is prepared beside the web app: the page never waits on it.
    threading.Thread(target=mav_store.prepare_database, name="schema", daemon=True).start()
    # Connections started as soon as the engine is, not on the first message.
    threading.Thread(target=mav_engine.keep_engine_warm, name="engine-warm", daemon=True).start()
    # Follow the engine's events from the start: the first answer streams too.
    mav_stream.ENGINE_EVENTS.start()
    # Piper speaks for Mav: installed now if it is not there yet.
    threading.Thread(target=mav_voice.prepare_at_start, name="piper-ready", daemon=True).start()

    srv = ThreadedHTTPServer((mav_core.BIND, mav_core.PORT), Handler)
    print(f"mav-api listening on http://{mav_core.BIND}:{mav_core.PORT} (static: {mav_core.STATIC_DIR})", flush=True)

    if mav_core.TLS_PORT and mav_core.TLS_CERT and mav_core.TLS_KEY:
        try:
            tsrv = ThreadedHTTPServer((mav_core.BIND, mav_core.TLS_PORT), Handler)
            tsrv.is_tls = True  # session cookies get the Secure flag
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(mav_core.TLS_CERT, mav_core.TLS_KEY)
            tsrv.socket = ctx.wrap_socket(tsrv.socket, server_side=True)
            threading.Thread(target=tsrv.serve_forever, daemon=True).start()
            print(f"mav-api listening on https://{mav_core.BIND}:{mav_core.TLS_PORT}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"TLS unavailable: {exc}", flush=True)

    srv.serve_forever()


if __name__ == "__main__":
    main()
