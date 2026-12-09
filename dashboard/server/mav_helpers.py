"""Helpers: work done in the background while Mav keeps talking.

On a call (the app's voice mode), Mav answers at once and hands anything
slow (searching the web, reading pages, writing, planning) to a helper:
its answer holds a [[task: …]] line (prompt_call_helpers.md), and the
helper works in a chat of its own, left out of the chat list
("dash: helper: …"), with the call so far and the person's memory as
context (prompt_helper.md). Its tools are the usual ones; on the call,
Mav's own turns go without the slow ones, so they come back in a second.

When a helper is done, its report goes back into the call: the app, which
checks in every few seconds while the call is open (call()), asks for it
as soon as the person is not talking (a run with via "task", claim());
Mav then tells them in a few words. With no call open, Mav posts it into
the chat by itself, as a written answer.

    voice turn --[[task: …]]--> start() --> helper chat --> report --> call

MAV_CALL_HELPERS=0 turns helpers off: Mav then uses its tools itself on a
call, saying first what it is doing.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid

import mav_core

TASK_RE = re.compile(r"\[\[task:\s*(.+?)\s*\]\]", re.S | re.I)
TITLE = "helper: "  # after the chat prefix: "dash: helper: Ramen near the station"
MAX_RUNNING = 3  # helpers at once, per call
TASK_MAX = 2000
REPORT_MAX = 6000
CALL_TTL = 15.0  # a call that has not checked in for this long is over
SELF_DELIVER = 20.0  # with no call open, Mav posts a report itself after this long
OPEN_CALL_WAIT = 10 * 60  # a call that never asks for a report: posted anyway after this long
HELPER_MAX = 30 * 60  # the longest a helper is waited for
KEEP = 24 * 3600
# The tools Mav does without on a call (a helper uses them): searching,
# reading, writing files, its own helpers. Its memory tools stay.
SLOW_TOOLS = ("websearch", "webfetch", "task", "bash", "edit", "write", "patch", "read", "glob", "grep",
              "list", "todowrite", "todoread", "codesearch")

TASKS: dict[str, dict] = {}
CALLS: dict[str, dict] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("MAV_CALL_HELPERS", "1").strip().lower() not in ("0", "no", "off", "false")


def tasks_in(text: str) -> list[str]:
    """The [[task: …]] lines of an answer, in order."""
    return [" ".join(t.split())[:TASK_MAX] for t in TASK_RE.findall(text or "") if t.strip()]


def strip_tasks(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", TASK_RE.sub("", text or "")).strip()


def tools_off() -> dict:
    """The engine's per-message `tools` for Mav's turns on a call."""
    return {t: False for t in SLOW_TOOLS}


def public(t: dict) -> dict:
    """What the app sees of a helper."""
    out = {k: t.get(k) for k in ("id", "session", "title", "task", "state", "started", "ended", "delivered",
                                 "error")}
    if t.get("state") == "done":
        out["report"] = (t.get("report") or "")[:REPORT_MAX]
    return out


# ---------------------------------------------------------------- the call
def call(parent: str, phase: str = "", heard: bool = False) -> dict:
    """The app checks in while a call is open: where the person is (talking
    or not), and the helpers of this chat."""
    with _lock:
        CALLS[parent] = {"at": time.time(), "phase": str(phase or "")[:20], "heard": bool(heard),
                         "user": mav_core.uid()}
    return {"ok": True, "helpers": helpers_of(parent)}


def hang_up(parent: str) -> dict:
    with _lock:
        CALLS.pop(parent, None)
    return {"ok": True}


def on_call(parent: str) -> bool:
    with _lock:
        c = CALLS.get(parent)
    return bool(c) and time.time() - c["at"] < CALL_TTL


def helpers_of(parent: str) -> list[dict]:
    """This chat's helpers, oldest first: the ones of this run of the
    server, then those it remembers (their chats are still there)."""
    now = time.time()
    with _lock:
        live = [public(t) for t in TASKS.values() if t["parent"] == parent and now - t["started"] < KEEP]
    seen = {t["id"] for t in live}
    try:
        import mav_chat
        kept = mav_chat.session_meta(parent).get("helpers") or []
    except Exception:  # noqa: BLE001
        kept = []
    old = [{**h, "state": h.get("state") if h.get("state") != "running" else "lost"}
           for h in kept if isinstance(h, dict) and h.get("id") not in seen]
    return sorted(old + live, key=lambda t: t.get("started") or 0)


# ---------------------------------------------------------------- starting
def from_answer(parent: str, answer: str, agent: str = "") -> list[dict]:
    """Start a helper for each [[task: …]] of Mav's answer on a call."""
    if not enabled():
        return []
    out = []
    for task in tasks_in(answer):
        with _lock:
            running = sum(1 for t in TASKS.values() if t["parent"] == parent and t["state"] == "running")
        if running >= MAX_RUNNING:
            break
        try:
            out.append(start(parent, task, agent))
        except Exception as exc:  # noqa: BLE001
            print(f"[mav web] a helper could not start: {exc}", flush=True)
    return out


def start(parent: str, task: str, agent: str = "") -> dict:
    """A helper on `task`, in a chat of its own, as the current user."""
    import mav_chat
    import mav_stream
    title = mav_chat.quick_title(task)
    res = mav_core.http_json(f"{mav_core.OPENCODE_URL}/session", method="POST",
                             body={"title": mav_chat.PREFIX + TITLE + title}, timeout=15)
    sid = res["id"]
    mav_chat.set_session_meta(sid, user=mav_core.uid(), helper=parent, **({"agent": agent} if agent else {}))
    t = {"id": "h_" + uuid.uuid4().hex[:12], "parent": parent, "session": sid, "title": title, "task": task,
         "state": "running", "report": "", "error": "", "started": time.time(), "ended": 0.0,
         "delivered": False, "user": mav_core.uid(), "agent": agent}
    with _lock:
        TASKS[t["id"]] = t
    _keep(t)
    run = mav_stream.start_run(task, sid, agent, [], context=_call_so_far(parent), with_memory=True,
                               helper=True)
    mav_core.spawn(_follow, t, run)
    return public(t)


def _call_so_far(parent: str) -> str:
    """The last turns of the call, for the helper (hidden context)."""
    try:
        import mav_chat
        msgs = mav_chat.session_messages(parent)[-8:]
    except Exception:  # noqa: BLE001
        return ""
    lines = []
    for m in msgs:
        text = strip_tasks(m.get("text") or "")
        if text and m.get("via") != "task":
            lines.append(f"{'Person' if m.get('role') == 'me' else 'Mav'}: {text[:600]}")
    body = "\n".join(lines)[-3000:]
    return f"<call-so-far>\n{body}\n</call-so-far>" if body else ""


def _follow(t: dict, run) -> None:
    if run._thread is not None:
        run._thread.join(HELPER_MAX)
    text = (run.text or "").strip()
    with _lock:
        if t["state"] == "running":
            ok = run.status == "done" and bool(text) and not run.interrupted
            t["state"] = "done" if ok else "error"
            t["report"] = _clean_report(text)
            t["error"] = "" if ok else (run.error or "The helper stopped without a report.")
        t["ended"] = time.time()
        stopped = t["state"] == "stopped"
    _keep(t)
    if not stopped:
        _deliver_later(t)


def _clean_report(text: str) -> str:
    text = re.sub(r"\n?\[\[next:[^\]]*\]\]\s*$", "", text or "", flags=re.I)
    return strip_tasks(text)[:REPORT_MAX]


def _keep(t: dict) -> None:
    """The parent chat remembers its helpers (a reload, a restart)."""
    try:
        import mav_chat
        with _lock:
            mine = [{k: x.get(k) for k in ("id", "session", "title", "task", "state", "started", "ended",
                                           "delivered")}
                    for x in TASKS.values() if x["parent"] == t["parent"]]
        old = [h for h in (mav_chat.session_meta(t["parent"]).get("helpers") or [])
               if isinstance(h, dict) and h.get("id") not in {m["id"] for m in mine}]
        mav_chat.set_session_meta(t["parent"], helpers=(old + mine)[-20:])
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- reports
def report_prompt(t: dict) -> str:
    if t["state"] == "done":
        return f"[helper report] {t['title']}\n\nTask: {t['task']}\n\n{t['report']}"
    return (f"[helper report] {t['title']}\n\nTask: {t['task']}\n\n"
            f"The helper could not do it: {t['error'] or 'it stopped'}.")


def claim(parent: str, task_id: str) -> str | None:
    """The report of a finished helper, to be told now (once): the prompt
    of a turn with via "task". None when there is nothing (left) to tell."""
    with _lock:
        t = TASKS.get(str(task_id or ""))
        if not t or t["parent"] != parent or t["state"] not in ("done", "error") or t["delivered"]:
            return None
        t["delivered"] = True
    _keep(t)
    return report_prompt(t)


def _deliver_later(t: dict) -> None:
    """No call asks for it: Mav posts the report into the chat itself."""
    import mav_stream
    start = time.time()
    while True:
        time.sleep(1.0)
        with _lock:
            if t["delivered"]:
                return
        live = on_call(t["parent"])
        waited = time.time() - start
        if live and waited < OPEN_CALL_WAIT:
            continue  # the app takes it when the person is not talking
        if waited < SELF_DELIVER and not live:
            continue
        run = mav_stream.get_run(t["parent"])
        if run is not None and run.status == "running":
            continue  # after the answer being written
        prompt = claim(t["parent"], t["id"])
        if prompt is None:
            return
        with mav_core.as_user(t["user"]):
            mav_stream.start_run(prompt, t["parent"], t.get("agent") or "", [], via="task",
                                 voice=on_call(t["parent"]))
        return


def stop(parent: str, task_id: str) -> dict:
    import mav_stream
    with _lock:
        t = TASKS.get(str(task_id or ""))
        if not t or t["parent"] != parent:
            return {"ok": False, "error": "No such helper in this chat."}
        if t["state"] != "running":
            return {"ok": True, "state": t["state"]}
        t["state"] = "stopped"
        t["ended"] = time.time()
    mav_stream.stop_run(t["session"])
    _keep(t)
    return {"ok": True, "state": "stopped"}


__all__ = ['CALLS', 'SLOW_TOOLS', 'TASKS', 'TASK_RE', 'call', 'claim', 'enabled', 'from_answer', 'hang_up',
           'helpers_of', 'on_call', 'public', 'report_prompt', 'start', 'stop', 'strip_tasks', 'tasks_in',
           'tools_off']
