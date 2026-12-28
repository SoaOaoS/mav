"""Answering: the engine's event stream, the run registry that keeps an
answer going when the page leaves, and the streamed answer itself.

Part of the web app server (see mav_api.py).
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import mav_core
import mav_engine
import mav_store
import mav_chat
import mav_projects
import mav_router
import mav_helpers
import mav_agents


RUN_TTL = int(os.environ.get("MAV_RUN_TTL", "180"))  # keep finished runs this long


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class Run:
    """One in-flight (or just-finished) answer, observable by any subscriber."""

    def __init__(self, sid: str, prompt: str, agent: str, files: list, *,
                 raw_session: bool = False, with_memory: bool = False, context: str = "",
                 voice: bool = False, via: str = "", helper: bool = False, cut: str = ""):
        self.sid = sid or ""
        self.context = context
        self.voice = voice
        self.via = via
        self.helper = helper
        self.cut = cut
        self.prompt = prompt
        self.agent = agent
        self.files = files or []
        self.raw_session = raw_session
        self.with_memory = with_memory
        self.events: list[tuple[str, dict]] = []
        self.text = ""
        self.agent_out = agent
        self.recalled = 0
        self.tools: list[dict] = []
        self.metrics: dict = {}
        self.route: dict = {}
        self.status = "running"  # running | done | error
        self.interrupted = False
        self.error: str | None = None
        self.started = time.time()
        self.updated = self.started
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self.user = mav_core.uid()

    # ---- producer side -------------------------------------------------
    def start(self) -> None:
        # Looked up here (not in __init__) so a caller/test can swap `_work`;
        # the answer is written as the person who asked for it.
        self._thread = mav_core.spawn(lambda: self._work())

    def _emit(self, event: str, data: dict) -> None:
        with self._cv:
            self.events.append((event, data))
            if event == "start":
                self.agent_out = data.get("agent") or self.agent_out
                self.recalled = int(data.get("recalled") or 0)
                self.route = data.get("route") or {}
            elif event == "delta":
                self.text += data.get("delta") or ""
            elif event == "reset":
                self.text = data.get("text") or ""
            elif event == "tool":
                name = data.get("name") or "tool"
                key = data.get("id") or name
                status = data.get("status") or "running"
                entry = next((t for t in self.tools if t.get("id", t.get("name")) == key), None)
                if not entry:
                    entry = {"id": key, "name": name, "status": status,
                             "detail": data.get("detail") or ""}
                    self.tools.append(entry)
                entry["status"] = status
                for k in ("title", "input", "output", "error", "start", "end"):
                    if data.get(k):
                        entry[k] = data[k]
            elif event == "done":
                if not self.text and data.get("text"):
                    self.text = data.get("text") or ""
                self.interrupted = bool(data.get("interrupted"))
                self.status = "done"
            elif event == "metrics":
                self.metrics = data
            elif event == "error":
                self.error = data.get("message") or "engine error"
                self.status = "error"
            self.updated = time.time()
            self._cv.notify_all()

    def _work(self) -> None:
        try:
            for chunk in stream_answer(
                self.prompt, self.sid, self.agent, self.files,
                raw_session=self.raw_session, with_memory=self.with_memory,
                context=self.context, voice=self.voice, via=self.via, helper=self.helper, cut=self.cut,
            ):
                event, data = _parse_sse(chunk)
                if event:
                    self._emit(event, data)
        except Exception as exc:  # noqa: BLE001
            self._emit("error", {"message": str(exc)[:300], "session": self.sid})
        finally:
            with self._cv:
                if self.status == "running":
                    self.status = "done"
                self.updated = time.time()
                self._cv.notify_all()

    # ---- consumer side -------------------------------------------------
    def snapshot(self) -> dict:
        with self._cv:
            return {
                "session": self.sid, "text": self.text, "tools": list(self.tools),
                "status": self.status, "interrupted": self.interrupted,
                "agent": self.agent_out, "recalled": self.recalled,
                "error": self.error, "seq": len(self.events), "metrics": self.metrics,
            }

    def follow(self, from_seq: int = 0):
        """Yield the events a client has not seen, then live events until done."""
        i = max(0, int(from_seq))
        while True:
            with self._cv:
                if i >= len(self.events) and self.status == "running":
                    self._cv.wait(timeout=20)
                pending = self.events[i:]
                i = len(self.events)
                done = self.status != "running"
            if pending:
                for event, data in pending:
                    yield _sse(event, data)
                continue
            if done:
                return
            yield ": ping\n\n"  # keep-alive so proxies do not drop the stream


def _parse_sse(block: str) -> tuple[str, dict]:
    event = ""
    data: list[str] = []
    for line in (block or "").split("\n"):
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    if not event:
        return "", {}
    try:
        return event, json.loads("\n".join(data) or "{}")
    except Exception:  # noqa: BLE001
        return event, {}


RUNS: dict[str, Run] = {}


_runs_lock = threading.Lock()


def _run_cleanup() -> None:
    now = time.time()
    with _runs_lock:
        for sid, run in list(RUNS.items()):
            if run.status != "running" and now - run.updated > RUN_TTL:
                RUNS.pop(sid, None)


def start_run(prompt: str, sid: str, agent: str = "", files: list | None = None, *,
              raw_session: bool = False, with_memory: bool = False,
              context: str = "", voice: bool = False, via: str = "", helper: bool = False,
              cut: str = "") -> Run:
    """Start (or restart) the answer for a session and return its Run.
    `voice`: the person talks out loud, and the answer is read to them.
    `via`: how the message came (mav_chat.VIAS). `helper`: a helper's own
    chat (mav_helpers.py). `cut`: on a call, what Mav was saying when the
    person talked over it."""
    _run_cleanup()
    run = Run(sid, prompt, agent, files or [], raw_session=raw_session,
              with_memory=with_memory, context=context, voice=voice, via=via, helper=helper, cut=cut)
    with _runs_lock:
        RUNS[sid] = run
    run.start()
    return run


def asking_user() -> int | None:
    """Whose conversation is calling a tool right now (the memory tools act
    in that person's memory only). The answers running through the app say
    it; otherwise the engine's busy chats do. Several people at once, or
    nobody: None, and the tool says it could not tell."""
    with _runs_lock:
        busy = [(r.user, getattr(r, "agent_out", "")) for r in RUNS.values() if r.status == "running"]
    # Not the coding agents' answers: they do not have Mav's memory tools.
    # (Asked outside the lock: it may have to list the engine's helpers.)
    users = {user for user, agent in busy if not mav_agents.is_cli(agent)}
    if len(users) == 1:
        return users.pop()
    if users:
        return None
    try:
        busy = mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/status", timeout=5) or {}
    except Exception:  # noqa: BLE001
        return None
    sids = [sid for sid, st in (busy.items() if isinstance(busy, dict) else [])
            if (st or {}).get("type") in ("busy", "retry")]
    owners = {mav_chat.session_owner(sid) for sid in sids}
    return owners.pop() if len(owners) == 1 else None


def get_run(sid: str) -> Run | None:
    _run_cleanup()
    with _runs_lock:
        return RUNS.get(sid)


def runs_view() -> list[dict]:
    _run_cleanup()
    me = mav_core.uid()
    with _runs_lock:
        runs = [r for r in RUNS.values() if r.user == me]
    out = []
    for r in runs:
        out.append({
            "session": r.sid, "status": r.status, "agent": r.agent_out,
            "started": r.started, "updated": r.updated,
            "interrupted": r.interrupted, "error": r.error,
            "text_len": len(r.text), "tools": len(r.tools),
        })
    out.sort(key=lambda x: x["updated"], reverse=True)
    return out


def stop_run(sid: str) -> dict:
    """Ask a run to stop; the partial answer is kept, not discarded."""
    if not sid:
        return {"ok": False, "error": "missing id"}
    request_interrupt(sid)
    abort_session(sid)
    return {"ok": True}


def request_interrupt(sid: str) -> bool:
    if not sid:
        return False
    mav_chat.INTERRUPTED.add(sid)
    return True


def ensure_session(sid: str = "", agent: str = "") -> str:
    if sid:
        return sid
    sessions = mav_chat.list_sessions()
    if sessions:
        return sessions[0]["id"]
    return mav_chat.create_session(agent=agent)["id"]


def abort_session(sid: str) -> None:
    try:
        mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/{sid}/abort", method="POST")
    except Exception:
        pass


def interrupt_session(sid: str) -> dict:
    """Stop the current answer and let a queued message take over.

    Marks the session so the running stream aborts the engine itself (and does
    not remember the partial answer), then aborts immediately for responsiveness.
    """
    if not sid:
        return {"ok": False, "error": "missing id"}
    request_interrupt(sid)
    abort_session(sid)
    return {"ok": True}


class EngineEvents:
    """One connection to the engine's /event stream, shared by every answer.

    It wakes the answers whose chat moved (`wait`), and for the chats being
    answered right now (`watch`) it keeps a mirror of the turn built from the
    events themselves: message infos, whole parts and the text deltas. The
    engine (opencode 1.x) gives a text being written only as
    `message.part.delta` events — reading the messages back shows it empty
    until it is finished — so the mirror is what makes an answer appear word
    by word, without downloading the chat again on every token.

    A mirror that may have missed something (the stream dropped, a delta for
    a part never seen) says so, and the answer falls back to reading the
    messages from the engine.
    """

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.connected = False
        self._lock = threading.Lock()
        self._marks: dict[str, int] = {}
        self._cv = threading.Condition(self._lock)
        self._thread: threading.Thread | None = None
        self._watch: dict[str, dict] = {}

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="engine-events", daemon=True)
            self._thread.start()

    def wait_connected(self, timeout: float) -> bool:
        """Wait (a little) for the event stream. A chat watched before it is
        up is marked as having missed events, and its words then come from
        the engine's copy only: the whole answer at once, at the end. That
        was the first answer after every start of Mav."""
        end = time.time() + timeout
        while not self.connected and time.time() < end:
            time.sleep(0.02)
        return self.connected

    @staticmethod
    def session_of(event: dict) -> str:
        props = event.get("properties") or {}
        return (
            props.get("sessionID")
            or (props.get("info") or {}).get("sessionID")
            or (props.get("part") or {}).get("sessionID")
            or ""
        )

    def _bump(self, sid: str) -> None:
        with self._cv:
            self._marks[sid] = self._marks.get(sid, 0) + 1
            self._cv.notify_all()

    def mark(self, sid: str) -> int:
        with self._lock:
            return self._marks.get(sid, 0)

    def wait(self, sid: str, seen: int, timeout: float) -> int:
        """Block until something happens in `sid` (or timeout); new mark."""
        with self._cv:
            if self._marks.get(sid, 0) == seen:
                self._cv.wait(timeout)
            return self._marks.get(sid, 0)

    # ---- the mirror of the turns being answered ------------------------
    def watch(self, sid: str) -> None:
        """Start mirroring `sid` (call it before sending the prompt)."""
        with self._lock:
            self._watch[sid] = {"msgs": {}, "gap": not self.connected, "parts": False,
                                "since": int(time.time() * 1000) - 2000}

    def unwatch(self, sid: str) -> None:
        with self._lock:
            self._watch.pop(sid, None)

    def snapshot(self, sid: str) -> tuple[list[dict], bool]:
        """(entries, usable): the turn's messages as GET .../message would
        list them, and whether the mirror can be trusted for this turn (it
        has seen parts, and nothing was missed)."""
        with self._lock:
            w = self._watch.get(sid)
            if w is None:
                return [], False
            since = w["since"]
            entries = []
            for m in w["msgs"].values():
                info = m["info"]
                if not info:
                    continue
                created = (info.get("time") or {}).get("created")
                if isinstance(created, (int, float)) and created < since:
                    continue  # an older message touched during this turn
                entries.append({"info": dict(info), "parts": [dict(p) for p in m["parts"].values()]})
            return entries, bool(w["parts"]) and not w["gap"]

    def _mirror(self, sid: str, etype: str, props: dict) -> None:
        with self._lock:
            w = self._watch.get(sid)
            if w is None:
                return
            msgs = w["msgs"]
            if etype == "message.updated":
                info = props.get("info") or {}
                if info.get("id"):
                    msgs.setdefault(info["id"], {"info": {}, "parts": {}})["info"] = info
            elif etype == "message.part.updated":
                part = props.get("part") or {}
                mid, pid = part.get("messageID"), part.get("id")
                if mid and pid:
                    msgs.setdefault(mid, {"info": {}, "parts": {}})["parts"][pid] = part
                    w["parts"] = True
            elif etype == "message.part.delta":
                m = msgs.get(props.get("messageID") or "")
                part = m["parts"].get(props.get("partID") or "") if m else None
                field = props.get("field") or "text"
                if part is None or not isinstance(part.get(field, ""), str):
                    w["gap"] = True  # words for a part we never saw begin
                else:
                    part[field] = (part.get(field) or "") + str(props.get("delta") or "")
            elif etype == "message.removed":
                msgs.pop(props.get("messageID") or "", None)
            elif etype == "message.part.removed":
                m = msgs.get(props.get("messageID") or "")
                if m:
                    m["parts"].pop(props.get("partID") or "", None)

    def _lost(self) -> None:
        """The stream dropped: every mirror may now be missing events."""
        with self._lock:
            for w in self._watch.values():
                w["gap"] = True

    def _loop(self) -> None:
        backoff = 1.0
        # /global/event carries every folder's events (a VS Code workspace runs
        # its chats in its own folder, mav_ext), each wrapped as {directory,
        # payload}; an engine without it only has /event, for its own folder.
        path = "/global/event"
        while True:
            try:
                req = urllib.request.Request(
                    f"{self.base_url}{path}", headers={"Accept": "text/event-stream"}
                )
                try:
                    r = urllib.request.urlopen(req, timeout=60)
                except urllib.error.HTTPError as exc:
                    if exc.code == 404 and path != "/event":
                        path = "/event"
                        continue
                    raise
                with r:
                    self.connected = True
                    backoff = 1.0
                    data: list[str] = []
                    for raw in r:
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        if line.startswith("data:"):
                            data.append(line[5:].strip())
                            continue
                        if line or not data:
                            continue
                        try:
                            event = json.loads("\n".join(data))
                        except Exception:  # noqa: BLE001
                            event = {}
                        data = []
                        if not isinstance(event, dict):
                            continue
                        if isinstance(event.get("payload"), dict):
                            event = event["payload"]
                        sid = self.session_of(event)
                        if sid:
                            self._mirror(sid, str(event.get("type") or ""), event.get("properties") or {})
                            self._bump(sid)
            except Exception:  # noqa: BLE001
                pass
            self.connected = False
            self._lost()
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)


ENGINE_EVENTS = EngineEvents(mav_core.OPENCODE_URL)


# Does the engine honour ?limit= (newest N messages)? Checked once, lazily.
_limit_ok: dict = {"known": False, "ok": False}


# The newest messages read on every poll (several times a second while an
# answer streams). The texts of this turn are kept as they arrive, so the
# window only has to cover what changes between two polls.
MSG_WINDOW = 30


def _messages_url(sid: str, full: list | None = None) -> str:
    """Messages URL for polling, limited to the newest entries when supported."""
    base = f"{mav_core.OPENCODE_URL}/session/{sid}/message"
    if not _limit_ok["known"] and full:
        try:
            tail = mav_core.http_json(f"{base}?limit=1", timeout=8) or []
            if len(full) > 1:  # with a single message, first == last: no answer
                last_full = (full[-1].get("info") or {}).get("id")
                _limit_ok["ok"] = (
                    len(tail) == 1 and (tail[0].get("info") or {}).get("id") == last_full
                )
                _limit_ok["known"] = True
        except Exception:  # noqa: BLE001
            _limit_ok.update(known=True, ok=False)
    return f"{base}?limit={MSG_WINDOW}" if _limit_ok["ok"] else base


def _tool_detail(part: dict) -> str:
    """A human hint for a tool step: which helper, which page, which search."""
    state = part.get("state") or {}
    inp = state.get("input") or {}
    if part.get("tool") == "task":
        return str(inp.get("subagent_type") or inp.get("agent") or "")
    if inp.get("fact"):  # the memory tools: what was remembered or corrected
        return str(inp["fact"])[:120]
    if inp.get("url"):
        return urllib.parse.urlparse(str(inp["url"])).netloc or ""
    if inp.get("query"):
        return str(inp["query"])[:60]
    return ""


TOOL_TEXT_MAX = 4000


def _clip(value, limit: int = TOOL_TEXT_MAX) -> str:
    """A tool input/output as readable text, cut to a sane size."""
    if value in (None, "", {}, []):
        return ""
    if not isinstance(value, str):
        try:
            value = json.dumps(value, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            value = str(value)
    value = value.strip()
    if len(value) > limit:
        value = value[:limit].rstrip() + f"\n… ({len(value) - limit} more characters)"
    return value


def _tool_info(part: dict) -> dict:
    """Everything the web app shows about one tool call, in one dict.

    Optional keys (input, output, error, title, start, end) are only set when
    the engine reported them, so a step that has just started stays small.
    """
    state = part.get("state") or {}
    info = {
        "id": part.get("callID") or part.get("id") or part.get("tool") or "tool",
        "name": part.get("tool") or "tool",
        "status": state.get("status") or "running",
        "detail": _tool_detail(part),
    }
    extra = {
        "title": str(state.get("title") or "")[:200],
        "input": _clip(state.get("input")),
        "output": _clip(state.get("output")),
        "error": _clip(state.get("error"), 1500),
    }
    times = state.get("time") or {}
    for k in ("start", "end"):
        try:
            if times.get(k):
                extra[k] = int(times[k])
        except (TypeError, ValueError):
            pass
    info.update({k: v for k, v in extra.items() if v})
    return info


def stream_answer(
    prompt: str,
    sid: str,
    agent: str = "",
    files: list | None = None,
    raw_session: bool = False,
    with_memory: bool = False,
    context: str = "",
    *,
    voice: bool = False,
    via: str = "",
    helper: bool = False,
    cut: str = "",
    _fallback: str = "",
):
    """SSE answer, collected server-side: reliable and reasoning-free.

    The engine runs the request; the answer is followed through its event
    stream (EngineEvents' mirror: the words as they are written, the tools as
    they run), with a read of the session's messages as the safety net and
    as the fallback when there is no event stream. Only "text" parts make the
    answer (reasoning never appears); tool steps are sent as `tool` events.
    The end is the last message's `finish`, confirmed against the engine's
    own copy — never a stream signal, which can be lost.
    """
    sid = sid if raw_session else ensure_session(sid, agent)
    # How the message came: on a call (`voice`) unless said otherwise.
    via = mav_chat.via_of(via or ("voice" if voice else ""))
    # On a call, Mav keeps talking and slow work goes to helpers.
    helpers = voice and not raw_session and not helper and mav_helpers.enabled()
    # Consume any stale interrupt mark so it cannot kill this new answer.
    if not raw_session:
        mav_chat.INTERRUPTED.discard(sid)
    body: dict = {"parts": mav_chat._parts(prompt, files or [])}
    meta = {} if raw_session else mav_chat.session_meta(sid)
    # Explicit choice > the conversation's agent > the configured default.
    ag = agent or meta.get("agent") or mav_core.DEFAULT_AGENT
    if not raw_session and agent and agent != meta.get("agent"):
        mav_chat.set_session_meta(sid, agent=agent)

    def sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    if not helper and mav_agents.is_cli(ag):
        # Claude Code or Codex, with the person's subscription: not the engine.
        yield from mav_agents.stream_chat(prompt, sid, ag, files, via=via, context=context)
        return

    if ag:
        known = mav_engine.valid_agents()
        if known and ag not in known:
            if agent and agent != mav_core.DEFAULT_AGENT:
                yield sse("error", {"message": f"Unknown helper: {ag}. Restart the assistant if you just created it.", "session": sid})
                return
            ag = ""  # the default helper is not installed: let the engine pick
    if ag:
        body["agent"] = ag
    body.update(mav_chat._model_body(ref=meta.get("model", "")))
    # A person's chat (not one of Mav's own calls): every helper first says
    # back, in plain words, what is asked, then works (prompt_general.md).
    if helper:
        # A helper's chat: its own brief instead (prompt_helper.md).
        body["system"] = mav_chat.helper_prompt()
    elif not raw_session:
        # And, in a project's chat, what the project should keep in mind.
        # Talking out loud: how to say it, so it can be heard (prompt_voice.md),
        # and how to hand slow work to a helper (prompt_call_helpers.md).
        # How the message came, when not typed (prompt_via.md).
        system = "\n\n".join(x for x in (
            mav_chat.general_prompt(), mav_chat.voice_prompt() if voice else "",
            mav_chat.call_helpers_prompt() if helpers else "", mav_chat.via_prompt(via),
            mav_projects.context_for(sid)) if x)
        if system:
            body["system"] = system
    if helpers:
        body["tools"] = mav_helpers.tools_off()  # a second to answer: the slow tools are the helpers'

    # The model that takes over (Settings → Usage): when the budget is used
    # up, and when the main model fails (below, after the error).
    fallback = ""
    if not raw_session and not _fallback and mav_core.USAGE is not None:
        try:
            fallback = mav_core.USAGE.fallback_model()
        except Exception:  # noqa: BLE001
            fallback = ""
    forced: dict = {}
    if _fallback:
        forced = {"kind": "fallback", "why": "the main model failed", "model": _fallback}
    elif mav_store.budget_blocked():
        if fallback:
            forced = {"kind": "fallback", "why": "the monthly budget is used up", "model": fallback}
            fallback = ""
        else:
            b = mav_core.USAGE.budget()
            yield sse("error", {"message": (
                f"Your monthly budget (${b['monthly_usd']:.2f}) is used up. Raise it in "
                "Settings → Usage, or wait until next month."), "session": sid})
            return

    # Instant keyword title while the real one is generated after the answer.
    needs_title = False
    if not raw_session and not helper and prompt.strip():
        try:
            current = mav_chat.session_title(sid)[len(mav_chat.PREFIX):]
            if current in mav_chat.LEGACY_TITLES:
                mav_chat.rename_session(sid, mav_chat.quick_title(prompt))
                needs_title = True
            elif not meta.get("titled") and not meta.get("title_locked"):
                needs_title = True
        except Exception:
            pass

    # Start marker: any message older than our prompt is ignored. Only the
    # newest ones matter (polls read the same window), so a long chat is not
    # downloaded in full before every message once the engine takes a limit.
    marker = f"{mav_core.OPENCODE_URL}/session/{sid}/message"
    if _limit_ok["ok"]:
        marker += f"?limit={MSG_WINDOW}"
    try:
        before = mav_core.http_json(marker, timeout=12) or []
    except Exception:
        before = []
    before_ids = {(e.get("info") or {}).get("id") for e in before}

    # The fast model for a short question, the main one for real work
    # (mav_router), when the owner turned it on. A chat with its own model
    # and Mav's own calls are never rerouted.
    route: dict = {}
    if forced:
        route = forced
        body.update(mav_chat._model_body(ref=forced["model"]))
    elif not raw_session and not helper and not meta.get("model"):
        route = route_for(prompt, files or [], before, spoken=voice)
        if route.get("model"):
            body.update(mav_chat._model_body(ref=route["model"]))

    # Memory: injected at the start of a conversation only (afterwards the
    # conversation itself is the context). Synthetic, so it is not displayed.
    recalled = 0
    if (not raw_session and not before) or with_memory:
        ctx = mav_chat.memory_context(prompt)
        if ctx:
            recalled = ctx.count("] Q:") + ctx.count("\n- ")
            body["parts"].insert(0, {"type": "text", "text": ctx, "synthetic": True})

    # What a coding agent said in this chat since (mav_agents): the engine
    # does not have it.
    if not raw_session and (said := mav_agents.context_for_engine(sid, before)):
        body["parts"].insert(0, {"type": "text", "text": said, "synthetic": True})

    # Extra hidden context from the caller (e.g. the daily briefing's data).
    if context:
        body["parts"].insert(0, {"type": "text", "text": context, "synthetic": True})
    # Talked over on a call: what Mav was saying when the person cut in.
    if cut and voice:
        body["parts"].insert(0, {"type": "text", "synthetic": True,
                                 "text": f"[interrupted] They cut you off while you were saying: \"{cut[:300]}\""})
    # How the message came, first, hidden (a reloaded chat shows it as a label).
    if not raw_session and (tag := mav_chat.via_part(via)):
        body["parts"].insert(0, tag)

    # Mirror this chat's events from now on: the prompt's first words may
    # come back before the request returns.
    ENGINE_EVENTS.start()
    ENGINE_EVENTS.wait_connected(2.0)
    ENGINE_EVENTS.watch(sid)
    try:
        t_sent = time.time()  # speed is measured from here (2.1: time to first word)
        try:
            mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/{sid}/prompt_async", method="POST", body=body)
        except Exception as exc:  # noqa: BLE001
            yield sse("error", {"message": f"Could not start: {exc}", "session": sid})
            return

        yield sse("start", {"session": sid, "agent": ag, "recalled": recalled, **({"route": route} if route else {})})
        t_first: float | None = None

        # No wall-clock cap: a long task may legitimately run for an hour. We only
        # stop when the engine stops making progress (`MAV_STREAM_IDLE` seconds).
        idle_limit = int(os.environ.get("MAV_STREAM_IDLE", "240"))
        last_progress = time.time()
        last_sig = None
        last_text = ""
        last_sent = ""
        accepted = False
        finished_text = None
        engine_error = None
        tools_state: dict = {}
        interrupted = False
        # Text of every assistant entry of this turn, by id, in order: a window of
        # the newest messages can scroll an early step out, its text stays here.
        texts: dict[str, str] = {}
        turn_info: dict[str, dict] = {}  # tokens and cost of every step
        url = _messages_url(sid, before)
        mark = ENGINE_EVENTS.mark(sid)
        heard = False
        pause = 0.15
        # With the event stream, the answer is read from its mirror; the
        # engine's own copy is read only every `verify_every` seconds, when the
        # mirror cannot be trusted, and once more to confirm the end.
        verify_every = float(os.environ.get("MAV_STREAM_VERIFY", "10"))
        last_poll = 0.0
        force_poll = False
        tool_cache: dict = {}
        turn_user = ""  # the engine's ids of this turn: the question, the answer

        while time.time() - last_progress < idle_limit:
            # Stop requested from another request (interrupt-and-reprocess): abort
            # the engine, keep whatever text we already have.
            if sid in mav_chat.INTERRUPTED:
                mav_chat.INTERRUPTED.discard(sid)
                interrupted = True
                try:
                    mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/{sid}/abort", method="POST", timeout=8)
                except Exception:  # noqa: BLE001
                    pass
                break

            # Wait for the engine to say something about this chat. With the event
            # stream that is instant; a slow safety poll still runs in case an event
            # is missed. Without it, poll with a backoff (0.15 s → 1.2 s).
            if not force_poll:
                if ENGINE_EVENTS.connected:
                    # Long safety poll once this chat's events are seen flowing; short
                    # until then, in case this engine version names them differently.
                    new_mark = ENGINE_EVENTS.wait(sid, mark, 1.5 if heard else 0.4)
                    if new_mark != mark:
                        heard = True
                        time.sleep(0.03)  # let a burst of tokens land in one read
                        new_mark = ENGINE_EVENTS.mark(sid)
                    mark = new_mark
                else:
                    time.sleep(pause)
                    pause = min(pause * 1.4, 1.2)
            entries, from_events = None, False
            if not force_poll and ENGINE_EVENTS.connected and time.time() - last_poll < verify_every:
                mirrored, usable = ENGINE_EVENTS.snapshot(sid)
                if usable:
                    entries, from_events = mirrored, True
            force_poll = False
            if entries is None:
                try:
                    entries = mav_core.http_json(url, timeout=12) or []
                except Exception:
                    continue
                last_poll = time.time()
            if not entries:
                continue

            new_assistant = [
                e for e in entries
                if (e.get("info") or {}).get("id") not in before_ids
                and (e.get("info") or {}).get("role") == "assistant"
                and (e.get("info") or {}).get("summary") is not True  # a compaction's own summary
            ]
            if not new_assistant:
                continue
            accepted = True
            if not turn_user:
                for e in entries:
                    info_ = e.get("info") or {}
                    if (info_.get("role") == "user" and info_.get("id") not in before_ids
                            and mav_chat._part_text(e.get("parts") or [])):
                        turn_user = info_.get("id") or ""
                        break
            for e in new_assistant:
                turn_info[(e.get("info") or {}).get("id") or ""] = e.get("info") or {}

            # Visible answer only: "text" parts, never reasoning.
            for e in new_assistant:
                texts[(e.get("info") or {}).get("id") or ""] = mav_chat._part_text(e.get("parts") or [])
            text = "\n\n".join(t for t in texts.values() if t).strip()
            # A source can be behind what was already shown (the engine's own copy
            # of a text being written stays empty until it is finished): never
            # take back words the person has already read.
            if len(text) < len(last_sent) and last_sent.startswith(text):
                text = last_sent

            last = new_assistant[-1]
            linfo = last.get("info") or {}
            # Progress signature: message count, finish state, visible answer
            # length, and current tool state (running/completed).
            tool_sig = tuple(
                (p.get("id"), (p.get("state") or {}).get("status"))
                for e in new_assistant
                for p in (e.get("parts") or [])
                if p.get("type") == "tool"
            )
            sig = (len(texts), linfo.get("finish"), len(text), tool_sig)
            if sig != last_sig:
                last_sig = sig
                last_progress = time.time()
                pause = 0.15

            # Surface tool/MCP activity so the web app can show it live — with the
            # helper's name when the assistant delegates, and where in the answer
            # it happened (`at`, as in a reloaded chat: mav_chat.flow).
            window = {(e.get("info") or {}).get("id") for e in new_assistant}
            flowed = "\n\n".join(t for k, t in texts.items() if k not in window and t)  # scrolled out of the window
            for e in new_assistant:
                flowed, steps = mav_chat.flow(flowed, e.get("parts") or [])
                at = {s["id"]: s["at"] for s in steps}
                for part in (e.get("parts") or []):
                    if part.get("type") != "tool":
                        continue
                    key = part.get("callID") or part.get("id")
                    if not key:
                        continue
                    # A finished step does not change any more: its (possibly
                    # long) input and output are formatted once.
                    state = part.get("state") or {}
                    status = state.get("status")
                    cheap = (status, (state.get("time") or {}).get("end"),
                             len(str(state.get("output") or "")), len(str(state.get("error") or "")))
                    hit = tool_cache.get(key)
                    if hit and hit[0] == cheap and status in ("completed", "error"):
                        info = hit[1]
                    else:
                        info = _tool_info(part)
                        tool_cache[key] = (cheap, info)
                    tool = {**info, "at": at.get(info["id"], len(flowed))}
                    sig_ = (tool["status"], len(tool.get("input", "")),
                            len(tool.get("output", "")), tool.get("end"))
                    if tools_state.get(key) != sig_:
                        tools_state[key] = sig_
                        yield sse("tool", tool)

            if text != last_text:
                last_text = text
                delta = text[len(last_sent):] if text.startswith(last_sent) else text
                if not text.startswith(last_sent):
                    yield sse("reset", {"text": text})
                    delta = ""
                last_sent = text
                if delta:
                    if t_first is None:
                        t_first = time.time()
                    yield sse("delta", {"delta": delta})

            if linfo.get("error"):
                err = linfo.get("error") or {}
                engine_error = (
                    (err.get("data") or {}).get("message") or err.get("name") or "engine error"
                )

            last_has_text = bool(mav_chat._part_text(last.get("parts") or []))
            finish = linfo.get("finish")
            # "tool-calls" = the model continues with tools; "None" = in progress.
            # Any other finish ("stop", "length", "error"…) is terminal.
            if finish is not None and finish != "tool-calls":
                if from_events:  # confirm with the engine's own copy first
                    force_poll = True
                    continue
                finished_text = text or last_text
                break
            # Terminal error with no usable answer. A request the provider refused
            # (an attachment it does not take, a payload too large…) ends with an
            # error and a completion time but no finish: stop there and say so,
            # instead of waiting for the idle limit with nothing on screen.
            completed = bool((linfo.get("time") or {}).get("completed"))
            if engine_error and (completed or (finish is not None and not last_has_text)):
                if from_events:
                    force_poll = True
                    continue
                break

        # The figures of a finished answer, looked up in the pages it read
        # (no model), before the metrics so "metrics" still comes last.
        if accepted and not interrupted and (finished_text or (last_text and not engine_error)):
            read: list[str] = []
            for e in new_assistant:
                read.extend(mav_chat.reading_outputs(e.get("parts") or []))
            check = mav_chat.check_figures(finished_text or last_text, read) if read else None
            if check:
                yield sse("check", check)

        if turn_info:
            source = "routine" if raw_session else "background" if helper else "chat"
            mav_store.record_usage(source, list(turn_info.values()))
            metrics = mav_store.answer_metrics(t_sent, t_first, time.time(), list(turn_info.values()))
            if route:
                metrics["route"] = route.get("kind")
                metrics["route_why"] = route.get("why")
                metrics["model"] = route.get("model") or mav_core.DEFAULT_MODEL
            mav_store.record_speed(source, metrics)
            yield sse("metrics", metrics)

        # Interrupted on purpose: whatever text was shown stays, but this is not a
        # finished exchange, so it is not remembered as the answer.
        if interrupted:
            yield sse("done", {"session": sid, "text": last_text, "agent": ag, "interrupted": True})
            return
        if not accepted and not finished_text:
            yield sse("error", {"message": "The request could not be started.", "session": sid})
            return
        if engine_error and not finished_text:
            if fallback and not last_text:
                # The main model failed before writing anything: take this
                # turn back and ask the fallback model, in the same stream.
                if turn_user:
                    try:
                        mav_core.http_json(f"{mav_core.OPENCODE_URL}/session/{sid}/revert", method="POST",
                                           body={"messageID": turn_user}, timeout=15)
                    except Exception:  # noqa: BLE001
                        pass
                ENGINE_EVENTS.unwatch(sid)
                yield from stream_answer(prompt, sid, agent, files, raw_session, with_memory, context,
                                         voice=voice, via=via, helper=helper, cut=cut, _fallback=fallback)
                return
            yield sse("error", {"message": str(engine_error), "session": sid})
            return

        final = finished_text or last_text
        # On a call: the helpers Mav handed work to start now.
        started = mav_helpers.from_answer(sid, final, ag) if helpers and final else []
        yield sse("done", {"session": sid, "text": final, "agent": ag,
                           "id": next(iter(texts), ""), "user_id": turn_user,
                           **({"helpers": started} if started else {})})

        if not raw_session and not helper and final:
            # Cheap, local work right away; model calls (title, learned facts) go
            # through one queue that waits for the engine to be idle, so they never
            # slow down the answer the person is waiting for.
            mav_core.spawn(mav_chat.remember_exchange, prompt, final, sid, ag)
            mav_core.spawn(mav_chat.learn_interests, prompt)
            mav_chat.schedule_after_answer(sid, prompt, final, needs_title)
    finally:
        ENGINE_EVENTS.unwatch(sid)


def route_for(prompt: str, files: list, before: list, spoken: bool = False) -> dict:
    """{kind, why, model} when Mav picks the model for this message; {} when
    routing is off or there is no fast model to pick. On a call (`spoken`)
    the fast model talks, whatever is asked: slow work goes to helpers."""
    usage = mav_core.USAGE
    if usage is None:
        return {}
    try:
        if usage.routing() != "auto":
            return {}
        fast = usage.small_model()
    except Exception:  # noqa: BLE001
        return {}
    main = mav_core.DEFAULT_MODEL
    if not fast or "/" not in fast or fast == main:
        return {}
    if spoken and mav_helpers.enabled() and not files:
        return {"kind": mav_router.FAST, "why": "a call", "model": fast}
    turns = sum(1 for e in before if (e.get("info") or {}).get("role") == "assistant")
    kind, why = mav_router.choose(prompt, files, turns)
    return {"kind": kind, "why": why, "model": fast if kind == mav_router.FAST else ""}


def ask(
    prompt: str,
    agent: str = "",
    sid: str = "",
    files: list | None = None,
    raw_session: bool = False,
    with_memory: bool = False,
    context: str = "",
    via: str = "",
) -> str:
    """Blocking version (routines, summaries, fallback, /api/ask)."""
    last = ""
    for chunk in stream_answer(prompt, sid, agent, files, raw_session=raw_session,
                               with_memory=with_memory, context=context, via=via):
        if chunk.startswith("event: reset"):
            try:
                last = json.loads(chunk.split("data: ", 1)[1]).get("text") or ""
            except Exception:
                pass
            continue
        if not chunk.startswith("event: delta"):
            if chunk.startswith("event: done"):
                try:
                    return json.loads(chunk.split("data: ", 1)[1]).get("text") or last
                except Exception:
                    return last
            if chunk.startswith("event: error"):
                try:
                    return f"Error: {json.loads(chunk.split('data: ', 1)[1]).get('message')}"
                except Exception:
                    return "Engine error."
            continue
        try:
            last += json.loads(chunk.split("data: ", 1)[1]).get("delta", "")
        except Exception:
            pass
    return last


__all__ = ['route_for', 'asking_user', 'ENGINE_EVENTS', 'EngineEvents', 'MSG_WINDOW', 'RUNS', 'RUN_TTL', 'Run', 'TOOL_TEXT_MAX', '_clip', '_limit_ok', '_messages_url', '_parse_sse', '_run_cleanup', '_runs_lock', '_sse', '_tool_detail', '_tool_info', 'abort_session', 'ask', 'ensure_session', 'get_run', 'interrupt_session', 'request_interrupt', 'runs_view', 'start_run', 'stop_run', 'stream_answer']
