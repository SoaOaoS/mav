"""Projects: chats, and what Mav should know about them, grouped by topic.

A project (a move, a trip, a job search) has a name and a short context:
what Mav should keep in mind in every chat of the project ("we move to
Lyon on 1 March, budget 1,200 € a month, two cats"). The context is sent
with each message of the project's chats, after the general prompt
(mav_stream.stream_answer), so it never has to be repeated.

Stored in BOT_DIR/projects.json, each project with its owner (family
accounts see only theirs); a chat's project lives in its session meta.
"""

from __future__ import annotations

import re
import time
import uuid

import mav_chat
import mav_core

NAME_MAX = 60
CONTEXT_MAX = 4000


def _file():
    return mav_core.BOT_DIR / "projects.json"


def _all() -> list[dict]:
    data = mav_core.read_json(_file(), [])
    return data if isinstance(data, list) else []


def _mine(p: dict) -> bool:
    return int(p.get("owner") or 0) == mav_core.uid()


def list_projects() -> dict:
    """The person's projects, with how many chats each holds."""
    meta = mav_core.read_json(mav_core.SESSIONS_META, {}) or {}
    counts: dict = {}
    for m in meta.values():
        pid = (m or {}).get("project")
        if pid:
            counts[pid] = counts.get(pid, 0) + 1
    out = [{**p, "chats": counts.get(p["id"], 0)} for p in _all() if _mine(p)]
    out.sort(key=lambda p: p.get("updated") or p.get("created") or 0, reverse=True)
    return {"projects": out}


def get_project(pid: str) -> dict | None:
    return next((p for p in _all() if p.get("id") == pid and _mine(p)), None)


def save_project(payload: dict) -> dict:
    name = " ".join(str(payload.get("name") or "").split())[:NAME_MAX]
    if not name:
        return {"ok": False, "error": "Give the project a name."}
    context = str(payload.get("context") or "").strip()[:CONTEXT_MAX]
    pid = str(payload.get("id") or "").strip()
    projects = _all()
    now = int(time.time())
    if pid:
        p = next((x for x in projects if x.get("id") == pid and _mine(x)), None)
        if not p:
            return {"ok": False, "error": "That project does not exist any more."}
        p.update(name=name, context=context, updated=now)
    else:
        if any(_mine(x) and x.get("name", "").lower() == name.lower() for x in projects):
            return {"ok": False, "error": f"A project named \"{name}\" already exists."}
        p = {"id": "prj_" + uuid.uuid4().hex[:10], "name": name, "context": context,
             "owner": mav_core.uid(), "created": now, "updated": now}
        projects.append(p)
    mav_core.write_json(_file(), projects)
    return {"ok": True, "project": p}


def delete_project(pid: str) -> dict:
    """Remove a project; its chats stay, outside any project."""
    projects = _all()
    keep = [p for p in projects if not (p.get("id") == pid and _mine(p))]
    if len(keep) == len(projects):
        return {"ok": False, "error": "That project does not exist any more."}
    mav_core.write_json(_file(), keep)
    meta = mav_core.read_json(mav_core.SESSIONS_META, {}) or {}
    for sid, m in meta.items():
        if (m or {}).get("project") == pid:
            mav_chat.set_session_meta(sid, project="")
    return {"ok": True}


def set_chat_project(sid: str, pid: str) -> dict:
    pid = (pid or "").strip()
    if pid and not get_project(pid):
        return {"ok": False, "error": "That project does not exist any more."}
    mav_chat.set_session_meta(sid, project=pid)
    return {"ok": True, "project": pid}


def context_for(sid: str) -> str:
    """What a chat's project adds to the general prompt ("" when none)."""
    pid = mav_chat.session_meta(sid).get("project")
    p = get_project(pid) if pid else None
    if not p:
        return ""
    ctx = re.sub(r"\n{3,}", "\n\n", (p.get("context") or "").strip())
    head = f"# This chat belongs to the project \"{p['name']}\""
    return head + ("\n\nWhat to keep in mind in every answer of this project:\n\n" + ctx if ctx else "")


__all__ = ["list_projects", "get_project", "save_project", "delete_project", "set_chat_project", "context_for"]
