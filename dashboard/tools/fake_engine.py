#!/usr/bin/env python3
"""A tiny stand-in for `opencode serve`, for dashboard development and tests.

Implements just the endpoints Mav uses (sessions, messages, prompt_async,
agents, health). Answers are canned: they echo the prompt, mention the agent,
and title requests get a short title. No model, no network.

A prompt containing "research" (or every prompt with --multi-step) is answered
like a real delegating turn: a first step that calls a helper (finish
"tool-calls"), then the final answer written word by word — with live events
on GET /event, so reloads and reconnects mid-answer can be tested.

Events look like opencode 1.x's: `message.updated` (the message info),
`message.part.updated` (a whole part: a tool's new state, a finished text)
and `message.part.delta` (the words of a text being written). Like the real
engine, a text part being written reads as empty from GET .../message until
it is finished: only the events carry it. --legacy-events goes back to the
old engines' way (info-only events, texts readable as they grow), to test
the polling fallback.

    python3 dashboard/tools/fake_engine.py --port 4096
    OPENCODE_URL=http://127.0.0.1:4096 python3 dashboard/server/mav_api.py
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AGENTS = [
    {"name": "assistant", "mode": "primary", "description": "Your everyday assistant — answers directly, and calls in a helper when it helps"},
    {"name": "researcher", "mode": "all", "description": "Looks things up on the web, checks facts and compares options"},
    {"name": "writer", "mode": "all", "description": "Drafts and polishes emails, messages, posts and letters"},
    {"name": "planner", "mode": "all", "description": "Organises days, trips, projects and to-do lists"},
    {"name": "money", "mode": "all", "description": "Budgets, purchases, subscriptions and comparing offers"},
    {"name": "title", "mode": "primary", "hidden": True, "description": ""},
    {"name": "quick", "mode": "primary", "hidden": True, "description": "Mav's internal helper"},
]

SESSIONS: dict[str, dict] = {}
MESSAGES: dict[str, list] = {}
PROMPTS: list[dict] = []  # every prompt body received (inspected by tests)
LOCK = threading.Lock()
LISTENERS: list = []  # queues of the /event subscribers
DIRECTORY = os.getcwd()  # the engine's own folder (a session may run in another)
OPTS = {"multi": False, "word_delay": 0.05, "legacy": False}


def usage_info(body: dict, reply: str) -> dict:
    """Tokens and cost like the engine reports them ($3 / $15 per M tokens)."""
    sent = sum(len(p.get("text", "")) for p in body.get("parts", []) if p.get("type") == "text")
    tin, tout = sent // 4 + 10, len(reply) // 4 + 1
    return {
        "tokens": {"input": tin, "output": tout, "reasoning": 0, "cache": {"read": 0, "write": 0}},
        "cost": round((tin * 3 + tout * 15) / 1e6, 8),
        "providerID": "fake", "modelID": (body.get("model") or {}).get("modelID") or "fake-1",
    }


def publish(event: dict) -> None:
    with LOCK:
        for q in list(LISTENERS):
            q.append(event)


def now_ms() -> int:
    return int(time.time() * 1000)


def reply_for(body: dict) -> str:
    texts = [p.get("text", "") for p in body.get("parts", []) if p.get("type") == "text"]
    visible = [p.get("text", "") for p in body.get("parts", []) if p.get("type") == "text" and not p.get("synthetic")]
    prompt = visible[-1] if visible else ""
    if prompt.startswith("Write a title of 2 to 5 words"):
        user = prompt.split("User:", 1)[-1].strip().split()
        return " ".join(w.capitalize() for w in user[:3]) or "Short chat"
    if prompt.startswith("Two short tasks about the conversation"):
        user = prompt.split("User:", 1)[-1].split("Assistant:", 1)[0].strip()
        title = " ".join(w.capitalize() for w in user.split()[:3]) or "Short chat"
        facts = f"- User said: {user[:80]}" if " I " in f" {user} " else "NONE"
        return f"TITLE: {title}\nFACTS: {facts}" if facts == "NONE" else f"TITLE: {title}\nFACTS:\n{facts}"
    if prompt.startswith("Extract durable personal facts"):
        msg = prompt.split("Message:", 1)[-1].strip()
        return f"- User said: {msg[:80]}" if " I " in f" {msg} " else "NONE"
    memory = any("<memory>" in t for t in texts)
    briefing = any("<daily-briefing>" in t for t in texts)
    agent = body.get("agent") or "default"
    system = str(body.get("system") or "")
    if "You are a helper, working in the background" in system:
        # A helper's chat (mav_helpers.py): a report for Mav.
        return (f"Found it: three good options for {prompt[:80].strip().rstrip('?.! ')}.\n\n"
                "- Ichiran, 5 min away, open until 11 pm\n- Kodawari, 8 min away\n\nSources: two review sites."
                + ("\n\n(I received your memory.)" if memory else ""))
    if "This is a spoken conversation" in system:
        if "How this message reached you: task" in system:
            # A helper's report, told on the call.
            return "Okay, got it! The helper found three good options. Want the closest one?"
        if "helpers work, you keep talking" in system and "look up" in prompt.lower():
            # On a call: slow work goes to a helper, the talk goes on.
            return (f"Oh, good idea! I'll look into it, give me a minute.\n[[task: {prompt[:160].strip()}]]\n"
                    "Meanwhile, anything else?")
        # Asked for out loud (the app's voice mode): plain sentences.
        return (f"You asked me: {prompt[:120].strip().rstrip('?.! ')}. I'll keep it short, since you're listening. "
                "Here is the spoken answer, in two more sentences. That's all for now.")
    return (
        f"**{agent}** here. You said: _{prompt[:200]}_\n\n"
        "- point one\n- point two\n\n```python\nprint('hello')\n```"
        + ("\n\n(I received your memory.)" if memory else "")
        + ("\n\n(I received your briefing.)" if briefing else "")
    )


def idle(sid: str) -> None:
    publish({"type": "session.status", "properties": {"sessionID": sid, "status": {"type": "idle"}}})
    if not OPTS.get("no_idle_legacy"):
        publish({"type": "session.idle", "properties": {"sessionID": sid}})


def _touch(sid: str, entry: dict) -> None:
    publish({"type": "message.updated", "properties": {
        "sessionID": sid, "info": {**entry["info"], "sessionID": sid}}})


def _pid() -> str:
    return "prt_" + uuid.uuid4().hex[:20]


def _part(sid: str, entry: dict, part: dict) -> None:
    """A whole part, as `message.part.updated` carries it."""
    if OPTS["legacy"]:
        return
    part.setdefault("id", _pid())
    full = {**json.loads(json.dumps(part)), "messageID": entry["info"]["id"], "sessionID": sid}
    publish({"type": "message.part.updated", "properties": {"sessionID": sid, "part": full}})


def _delta(sid: str, entry: dict, part: dict, delta: str) -> None:
    if OPTS["legacy"]:
        return
    publish({"type": "message.part.delta", "properties": {
        "sessionID": sid, "messageID": entry["info"]["id"], "partID": part["id"],
        "field": "text", "delta": delta}})


def recap_for(body: dict) -> str:
    visible = [p.get("text", "") for p in body.get("parts", []) if p.get("type") == "text" and not p.get("synthetic")]
    asked = " ".join((visible[-1] if visible else "").split())[:80]
    return f"You'd like me to look into “{asked}”: I'll check a source first."


NEXT_STEPS = "[[next: Make it a weekly routine | Tell me more]]"


def add_multi_step(sid: str, body: dict) -> None:
    """A delegating turn: helper step, then the answer written word by word."""
    user = {
        "info": {"id": uuid.uuid4().hex, "role": "user", "time": {"created": now_ms()}},
        "parts": body.get("parts", []),
    }
    agent = body.get("agent") or "assistant"
    step = {
        "info": {"id": uuid.uuid4().hex, "role": "assistant", "finish": None,
                 "agent": agent, "time": {"created": now_ms()}},
        "parts": [
            # The helpers open with a recap of what is asked, before any tool.
            {"type": "text", "text": recap_for(body)},
            {"type": "tool", "id": uuid.uuid4().hex, "callID": "call_1", "tool": "task",
             "state": {"status": "running", "time": {"start": now_ms()},
                       "input": {"subagent_type": "researcher",
                                 "description": "Look it up",
                                 "prompt": "Find what the person asked about."}}},
        ],
    }
    for part in step["parts"]:
        part.setdefault("id", _pid())
    with LOCK:
        MESSAGES.setdefault(sid, []).extend([user, step])
    _touch(sid, step)
    for part in step["parts"]:
        _part(sid, step, part)
    time.sleep(0.6)
    with LOCK:
        task_state = step["parts"][1]["state"]
        task_state.update(status="completed", title="Look it up",
                          output="Found three sources; the short answer is below.")
        task_state["time"]["end"] = now_ms()
        start = now_ms()
        step["parts"].append(
            {"type": "tool", "id": _pid(), "callID": "call_2", "tool": "webfetch",
             "state": {"status": "completed", "title": "https://example.org/answer",
                       "input": {"url": "https://example.org/answer", "format": "markdown"},
                       "output": "# Answer\n\nThe page says hello. Lunch menu: 24,50 €.",
                       "time": {"start": start, "end": start + 420}}})
        step["info"]["finish"] = "tool-calls"
    _part(sid, step, step["parts"][1])
    _part(sid, step, step["parts"][2])
    _touch(sid, step)
    final = {
        "info": {"id": uuid.uuid4().hex, "role": "assistant", "finish": None,
                 "agent": agent, "time": {"created": now_ms()}},
        "parts": [{"type": "text", "text": "", "id": _pid()}],
    }
    with LOCK:
        MESSAGES[sid].append(final)
    _touch(sid, final)
    _part(sid, final, final["parts"][0])
    words = (reply_for(body) + "\n\nThe menu is 24,50 € and it opens at 11:30.\n\n" + NEXT_STEPS).split(" ")
    for i in range(len(words)):
        time.sleep(OPTS["word_delay"])
        if OPTS["legacy"]:
            with LOCK:
                final["parts"][0]["text"] = " ".join(words[: i + 1])
            _touch(sid, final)
        else:  # the real engine: the words travel as events only
            _delta(sid, final, final["parts"][0], (" " if i else "") + words[i])
    with LOCK:
        final["parts"][0]["text"] = " ".join(words)
        final["info"].update(usage_info(body, final["parts"][0]["text"]))
        final["info"]["finish"] = "stop"
        if sid in SESSIONS:
            SESSIONS[sid]["time"]["updated"] = now_ms()
    _part(sid, final, final["parts"][0])
    _touch(sid, final)
    idle(sid)


def add_exchange(sid: str, body: dict, delay: float) -> dict:
    user = {
        "info": {"id": uuid.uuid4().hex, "role": "user", "time": {"created": now_ms()}},
        "parts": body.get("parts", []),
    }
    with LOCK:
        MESSAGES.setdefault(sid, []).append(user)
    time.sleep(delay)
    reply = reply_for(body)
    answer = {
        "info": {
            "id": uuid.uuid4().hex, "role": "assistant", "finish": "stop",
            "agent": body.get("agent") or "general", "time": {"created": now_ms()},
            **usage_info(body, reply),
        },
        "parts": [{"type": "text", "text": reply, "id": _pid()}],
    }
    with LOCK:
        MESSAGES[sid].append(answer)
        if sid in SESSIONS:
            SESSIONS[sid]["time"]["updated"] = now_ms()
    _part(sid, answer, answer["parts"][0])
    _touch(sid, answer)
    idle(sid)
    return answer


MODEL_FILES = ("image/", "application/pdf", "text/plain")


def add_model_down(sid: str, body: dict) -> None:
    """A model whose provider is down (model id "broken"): the step ends with
    an API error and nothing written, as when a provider is unreachable."""
    add_refusal(sid, body, "", message="Provider unreachable: connection refused")


def add_refusal(sid: str, body: dict, mime: str, message: str = "") -> None:
    """What the engine does when the provider refuses the request: the step
    ends with an error and a completion time, but no finish."""
    user = {
        "info": {"id": uuid.uuid4().hex, "role": "user", "time": {"created": now_ms()}},
        "parts": body.get("parts", []),
    }
    answer = {
        "info": {"id": uuid.uuid4().hex, "role": "assistant", "agent": body.get("agent") or "assistant",
                 "time": {"created": now_ms()}},
        "parts": [],
    }
    with LOCK:
        MESSAGES.setdefault(sid, []).extend([user, answer])
    _touch(sid, answer)
    time.sleep(0.2)
    with LOCK:
        answer["info"]["time"]["completed"] = now_ms()
        answer["info"]["error"] = {"name": "APIError", "data": {
            "message": message or f"messages.0.content.1: media type {mime} is not supported", "isRetryable": False}}
    _touch(sid, answer)
    publish({"type": "session.error", "properties": {"sessionID": sid, "error": answer["info"]["error"]}})
    idle(sid)


def cleanup_revert(sid: str) -> None:
    """Like the engine: a message sent after a revert drops what was reverted."""
    rev = (SESSIONS.get(sid) or {}).pop("revert", None)
    if not rev:
        return
    with LOCK:
        msgs = MESSAGES.get(sid, [])
        ids = [m["info"]["id"] for m in msgs]
        if rev.get("messageID") in ids:
            del msgs[ids.index(rev["messageID"]):]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def parts(self):
        return [p for p in self.path.split("?")[0].split("/") if p]

    def do_GET(self):
        p = self.parts()
        if p == ["global", "health"]:
            return self.send(200, {"healthy": True, "version": "fake-1.0"})
        if p == ["agent"]:
            return self.send(200, AGENTS)
        if p == ["mcp"]:
            return self.send(200, {})
        if p == ["config", "providers"]:
            return self.send(200, {"providers": [{"id": "fake", "name": "Fake", "models": {
                "fake-1": {"name": "Fake One"}, "fake-mini": {"name": "Fake Mini"}}}],
                "default": {"fake": "fake-1"}})
        if p in (["event"], ["global", "event"]):  # live events of the multi-step answers + heartbeat
            # /global/event wraps each event with its folder, like opencode does.
            wrap = p == ["global", "event"]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            q: list = []
            with LOCK:
                LISTENERS.append(q)
            last_beat = 0.0
            try:
                while True:
                    while q:
                        ev = q.pop(0)
                        if wrap:
                            ev = {"directory": DIRECTORY, "payload": ev}
                        self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    if time.time() - last_beat > 10:
                        self.wfile.write(b'data: {"type":"server.heartbeat"}\n\n')
                        last_beat = time.time()
                    self.wfile.flush()
                    time.sleep(0.02)
            except Exception:  # noqa: BLE001
                return
            finally:
                with LOCK:
                    if q in LISTENERS:
                        LISTENERS.remove(q)
        if p == ["session"]:
            q = urllib.parse.parse_qs(self.path.partition("?")[2]).get("search", [""])[0].lower()
            return self.send(200, [x for x in SESSIONS.values() if q in x.get("title", "").lower()])
        if len(p) == 2 and p[0] == "session":
            s = SESSIONS.get(p[1])
            return self.send(200 if s else 404, s or {"error": "not found"})
        if len(p) == 3 and p[0] == "session" and p[2] == "message":
            with LOCK:
                msgs = json.loads(json.dumps(MESSAGES.get(p[1], [])))
            q = self.path.partition("?")[2]
            limit = next((int(v) for k, _, v in (x.partition("=") for x in q.split("&")) if k == "limit" and v.isdigit()), 0)
            return self.send(200, msgs[-limit:] if limit else msgs)
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        p = self.parts()
        body = self.body()
        if p == ["session"]:
            sid = "ses_" + uuid.uuid4().hex[:12]
            SESSIONS[sid] = {"id": sid, "title": body.get("title", "New session"), "time": {"created": now_ms(), "updated": now_ms()},
                             "directory": self.headers.get("x-opencode-directory") or DIRECTORY}
            MESSAGES[sid] = []
            return self.send(200, SESSIONS[sid])
        if len(p) == 3 and p[0] == "session" and p[1] in SESSIONS:
            sid = p[1]
            if p[2] in ("prompt_async", "message"):
                cleanup_revert(sid)
            if p[2] == "revert":
                SESSIONS[sid]["revert"] = {"messageID": body.get("messageID")}
                return self.send(200, SESSIONS[sid])
            if p[2] == "fork":
                new = "ses_" + uuid.uuid4().hex[:12]
                with LOCK:
                    msgs = MESSAGES.get(sid, [])
                    ids = [m["info"]["id"] for m in msgs]
                    upto = ids.index(body["messageID"]) if body.get("messageID") in ids else len(msgs)
                    MESSAGES[new] = json.loads(json.dumps(msgs[:upto]))
                SESSIONS[new] = {"id": new, "title": SESSIONS[sid]["title"] + " (fork #1)",
                                 "time": {"created": now_ms(), "updated": now_ms()}}
                return self.send(200, SESSIONS[new])
            if p[2] == "summarize":
                with LOCK:
                    MESSAGES[sid].append({"info": {"id": uuid.uuid4().hex, "role": "user", "time": {"created": now_ms()}},
                                          "parts": [{"type": "compaction", "id": _pid()}]})
                    MESSAGES[sid].append({"info": {"id": uuid.uuid4().hex, "role": "assistant", "summary": True,
                                                   "finish": "stop", "time": {"created": now_ms()}},
                                          "parts": [{"type": "text", "text": "Summary of the chat.", "id": _pid()}]})
                return self.send(200, True)
            if p[2] == "prompt_async":
                PROMPTS.append(body)
                visible = " ".join(x.get("text", "") for x in body.get("parts", []) if not x.get("synthetic"))
                multi = OPTS["multi"] or "research" in visible.lower()
                target, args = (add_multi_step, (sid, body)) if multi else (add_exchange, (sid, body, 1.0))
                refused = [x.get("mime", "") for x in body.get("parts", [])
                           if x.get("type") == "file" and not str(x.get("mime", "")).startswith(MODEL_FILES)]
                if refused:
                    target, args = add_refusal, (sid, body, refused[0])
                if (body.get("model") or {}).get("modelID") == "broken":
                    target, args = add_model_down, (sid, body)
                threading.Thread(target=target, args=args, daemon=True).start()
                return self.send(200, {})
            if p[2] == "message":
                PROMPTS.append(body)
                return self.send(200, add_exchange(sid, body, 0.2))
            if p[2] == "abort":
                return self.send(200, True)
        return self.send(404, {"error": "not found"})

    def do_PATCH(self):
        p = self.parts()
        if len(p) == 2 and p[1] in SESSIONS:
            SESSIONS[p[1]].update({k: v for k, v in self.body().items() if k == "title"})
            return self.send(200, SESSIONS[p[1]])
        return self.send(404, {"error": "not found"})

    def do_DELETE(self):
        p = self.parts()
        if len(p) == 2:
            SESSIONS.pop(p[1], None)
            MESSAGES.pop(p[1], None)
            return self.send(200, True)
        return self.send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4096)
    ap.add_argument("--multi-step", action="store_true", help="answer every prompt in several steps")
    ap.add_argument("--word-delay", type=float, default=0.05, help="seconds between streamed words")
    ap.add_argument("--legacy-events", action="store_true",
                    help="old engines' events: message info only, texts readable as they grow")
    a = ap.parse_args()
    OPTS.update(multi=a.multi_step, word_delay=a.word_delay, legacy=a.legacy_events)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    srv.daemon_threads = True
    print(f"fake opencode engine on http://127.0.0.1:{a.port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
