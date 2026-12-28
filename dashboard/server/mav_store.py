"""What Mav keeps: memory, notifications, drafts and mail, interests,
search, usage and speed, channels, calendars and backups.

Part of the web app server (see mav_api.py).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import mav_core
import mav_chat
import mav_engine
import mav_routines
import mav_stream
import mav_media


def backup_places() -> "mav_core.mav_backup.Places":
    """Where this install keeps what a backup holds."""
    home = Path(os.environ.get("MAV_USER_HOME") or os.environ.get("BOT_HOME") or Path.home())
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return mav_core.mav_backup.Places(
        dsn=mav_core.PG_DSN, bot_dir=mav_core.BOT_DIR, config_dir=mav_core._config_dir(),
        storage_dir=data_home / "opencode" / "storage", env_server=mav_core.ENV_SERVER,
        version=mav_engine.installed_version(), runtime=mav_core.RUNTIME or "systemd", chown=mav_core._chown_user,
    )


def calendar_view() -> dict:
    """Connected calendars (secrets masked) and what is on today."""
    if mav_core.occalendar is None or not mav_core.is_owner():  # the owner's calendars
        return {"sources": [], "today": []}
    today = []
    try:
        today = [mav_core.occalendar.view(e) for e in mav_core.occalendar.today()]
    except Exception:  # noqa: BLE001
        pass
    return {"sources": mav_core.occalendar.public_view(), "today": today}


def calendar_action(action: str, payload: dict) -> dict:
    if mav_core.occalendar is None:
        return {"ok": False, "error": "Calendars unavailable."}
    if action == "test":
        return mav_core.occalendar.test(str(payload.get("id") or ""))
    if action == "save":
        res = mav_core.occalendar.upsert(payload)
    elif action == "delete":
        res = mav_core.occalendar.remove(str(payload.get("id") or ""))
    else:
        return {"ok": False, "error": "Unknown action."}
    if res.get("ok"):
        mav_core._chown_user(mav_core.occalendar.CALENDAR_FILE)  # the worker reads it as the install user
    return res


def channels_action(action: str, payload: dict) -> dict:
    """Settings → Notification channels (ntfy, Gotify, Discord, Slack)."""
    if mav_core.occhannels is None:
        return {"ok": False, "error": "Channels unavailable."}
    if action == "save":
        res = mav_core.occhannels.upsert(payload)
    elif action == "delete":
        res = mav_core.occhannels.remove(str(payload.get("id") or ""))
    elif action == "public-url":
        res = mav_core.occhannels.set_public_url(str(payload.get("public_url") or ""))
    elif action == "test":
        return mav_core.occhannels.test(str(payload.get("id") or ""))
    else:
        return {"ok": False, "error": "Unknown action."}
    if res.get("ok"):
        mav_core._chown_user(mav_core.occhannels.CHANNELS_FILE)  # the worker reads it as the install user
    return res


def record_usage(source: str, entries: list) -> None:
    """Add an answer's tokens/cost, and warn once at 80 % / 100 % of budget."""
    if mav_core.USAGE is None:
        return
    try:
        mav_core.USAGE.record_entries(source, entries)
        level = mav_core.USAGE.alert_due()
    except Exception:  # noqa: BLE001
        return
    if level:
        b = mav_core.USAGE.budget()
        title = "💸 Budget reached" if level >= 100 else "💸 80 % of your budget used"
        body = (f"${mav_core.USAGE.month_cost():.2f} of ${b['monthly_usd']:.2f} this month."
                + (" New answers are paused until you raise it." if level >= 100 and b["action"] == "stop" else ""))
        try:
            record_notification("usage", title, body, "./#settings/usage")
            mav_media.send_push(title, body, "./#settings/usage")
        except Exception:  # noqa: BLE001
            pass


def answer_metrics(t_sent: float, t_first: float | None, t_end: float, entries: list) -> dict:
    """How long one answer took and what it cost in prompt: shown under the
    answer, kept for the Speed card in Usage."""
    steps = [e for e in entries if isinstance(e, dict)]
    cached = sum(int(((e.get("tokens") or {}).get("cache") or {}).get("read") or 0) for e in steps)
    sent = sum(int((e.get("tokens") or {}).get("input") or 0) for e in steps) + cached
    out = sum(int((e.get("tokens") or {}).get("output") or 0) + int((e.get("tokens") or {}).get("reasoning") or 0)
              for e in steps)
    return {
        "ttft_ms": int((t_first - t_sent) * 1000) if t_first else None,
        "total_ms": int((t_end - t_sent) * 1000),
        "steps": len(steps),
        "input_tokens": sent,
        "cached_tokens": cached,
        "output_tokens": out,
    }


def record_speed(source: str, m: dict) -> None:
    if mav_core.USAGE is None:
        return
    try:
        mav_core.USAGE.record_speed(source, m.get("ttft_ms"), m.get("total_ms") or 0, m.get("steps") or 0,
                           m.get("input_tokens") or 0, m.get("cached_tokens") or 0)
    except Exception:  # noqa: BLE001
        pass


def budget_blocked() -> bool:
    try:
        return bool(mav_core.USAGE and mav_core.USAGE.blocked())
    except Exception:  # noqa: BLE001
        return False


def record_notification(topic: str, title: str, body: str, link: str = "") -> int | None:
    try:
        rows = mav_core.pg_query(
            "insert into notifications (ts, chat_id, topic, title, body, channels, delivered, link) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s) returning id",
            (int(time.time()), mav_core.uid(), topic, title[:200], body[:2000], ["push"], True, link or None),
        )
        return rows[0]["id"] if rows else None
    except Exception:  # noqa: BLE001
        return None


def get_memory(limit: int = 40) -> dict:
    def q(sql, params=()):
        try:
            return mav_core.pg_query(sql, params)
        except Exception:
            return []

    who, args = mav_core.mine()
    return {
        "conversations": q(
            "select id, question, left(answer, 600) as answer, ts, source, agent "
            f"from conversations where {who} order by ts desc limit %s",
            (*args, limit),
        ),
        "facts": q(f"select id, fact, source, ts from facts where {who} order by ts desc limit 200", args),
        "preferences": q(f"select key, value, ts from preferences where {who} order by ts desc limit 20", args),
        # Facts Mav learned after this moment are shown for review on Today.
        "reviewed_until": reviewed_until(),
        "backend": mav_core.MEMORY.backend if mav_core.MEMORY else "none",
        "enabled": mav_core.MEMORY_ENABLED,
    }


REVIEW_KEY = "memory.reviewed_until"


def reviewed_until() -> int:
    """Until when the person has looked over what Mav learned (epoch s)."""
    who, args = mav_core.mine()
    try:
        rows = mav_core.pg_query(f"select value from preferences where key = %s and {who} limit 1", (REVIEW_KEY, *args))
        return int(rows[0]["value"]) if rows else 0
    except Exception:  # noqa: BLE001
        return 0


def memory_action(action: str, payload: dict) -> dict:
    if action == "fact/add":
        fact = str(payload.get("fact") or "").strip()
        if not fact:
            return {"ok": False, "error": "Empty fact."}
        if mav_core.MEMORY:
            return {"ok": mav_core.MEMORY.add_fact(mav_core.uid(), fact, source="dashboard")}
        mav_core.pg_exec(
            "insert into facts (chat_id, fact, source, ts) values (%s, %s, %s, %s)",
            (mav_core.uid(), fact[:500], "dashboard", int(time.time())),
        )
        return {"ok": True}
    who, args = mav_core.mine()
    if action == "fact/update":
        fact = " ".join(str(payload.get("fact") or "").split())[:500]
        if len(fact) < 3:
            return {"ok": False, "error": "Write the fact as a short sentence."}
        # The person corrected it: it is theirs now (and needs no review).
        mav_core.pg_exec(f"update facts set fact = %s, source = 'dashboard' where id = %s and {who}",
                         (fact, int(payload.get("id") or 0), *args))
        return {"ok": True, "fact": fact}
    if action == "review":
        until = int(payload.get("until") or time.time())
        mav_core.pg_exec(f"delete from preferences where key = %s and {who}", (REVIEW_KEY, *args))
        mav_core.pg_exec("insert into preferences (chat_id, key, value, ts) values (%s, %s, %s, %s)",
                         (mav_core.uid(), REVIEW_KEY, str(until), int(time.time())))
        return {"ok": True, "reviewed_until": until}
    if action == "fact/delete":
        mav_core.pg_exec(f"delete from facts where id = %s and {who}", (int(payload.get("id") or 0), *args))
        return {"ok": True}
    if action == "exchange/delete":
        mav_core.pg_exec(f"delete from conversations where id = %s and {who}", (int(payload.get("id") or 0), *args))
        return {"ok": True}
    if action == "forget":
        mav_core.pg_exec(f"delete from conversations where {who}", args)
        if payload.get("facts"):
            mav_core.pg_exec(f"delete from facts where {who}", args)
        return {"ok": True}
    return {"ok": False, "error": "unknown action"}


def agent_memory(payload: dict) -> dict:
    """The assistant's own memory tools (dashboard/tools/mav_memory.py), in
    the memory of the person it is talking to (mav_core.as_user)."""
    action = str(payload.get("action") or "")
    me = mav_core.uid()
    if not (mav_core.MEMORY and mav_core.MEMORY_ENABLED):
        return {"ok": False, "error": "Memory is turned off on this Mav."}
    fact = " ".join(str(payload.get("fact") or "").split())[:500]

    def one(fid) -> dict | None:
        try:
            rows = mav_core.pg_query("select id, fact from facts where id = %s and chat_id = %s", (int(fid), me))
        except (TypeError, ValueError):
            return None
        return rows[0] if rows else None

    if action == "remember":
        if len(fact) < 3:
            return {"ok": False, "error": "Give the fact as a short sentence."}
        known = mav_core.pg_query("select id, fact from facts where chat_id = %s and lower(fact) = lower(%s)", (me, fact))
        if known:
            return {"ok": True, "id": known[0]["id"], "fact": known[0]["fact"], "existing": True}
        rows = mav_core.pg_query(
            "insert into facts (chat_id, fact, source, ts) values (%s, %s, %s, %s) returning id",
            (me, fact, "assistant", int(time.time())),
        )
        return {"ok": True, "id": rows[0]["id"], "fact": fact}
    if action == "update":
        if len(fact) < 3:
            return {"ok": False, "error": "Give the new fact as a short sentence."}
        row = one(payload.get("id"))
        if not row:
            return {"ok": False, "error": "No such fact: use recall to see their numbers."}
        mav_core.pg_exec("update facts set fact = %s, source = %s, ts = %s where id = %s",
                         (fact, "assistant", int(time.time()), row["id"]))
        return {"ok": True, "id": row["id"], "fact": fact, "was": row["fact"]}
    if action == "forget":
        row = one(payload.get("id"))
        if not row:
            return {"ok": False, "error": "No such fact: use recall to see their numbers."}
        mav_core.pg_exec("delete from facts where id = %s", (row["id"],))
        return {"ok": True, "id": row["id"], "fact": row["fact"]}
    if action == "recall":
        facts = mav_core.pg_query("select id, fact from facts where chat_id = %s order by ts desc limit 60", (me,))
        query = str(payload.get("query") or "").strip()
        past = mav_core.MEMORY.search(me, query, 4) if query else []
        return {"ok": True, "facts": facts, "past": [{"q": p.get("q", ""), "a": p.get("a", "")} for p in past]}
    return {"ok": False, "error": f"Unknown action: {action}"}


def get_notifications(limit: int = 30) -> dict:
    """Historique des notifications proactives (veille + jobs)."""
    who, args = mav_core.mine()
    try:
        rows = mav_core.pg_query(
            "select id, ts, topic, title, body, channels, delivered, link "
            f"from notifications where topic is distinct from 'push_ack' and {who} "
            "order by ts desc limit %s",
            (*args, limit),
        )
    except Exception:
        rows = []
    return {"notifications": rows}


def get_notification(nid: int) -> dict:
    """One notification by id (to open its detail from the push)."""
    who, args = mav_core.mine()
    try:
        rows = mav_core.pg_query(
            f"select id, ts, topic, title, body, delivered, link from notifications where id = %s and {who}",
            (nid, *args),
        )
    except Exception:
        rows = []
    return {"notification": rows[0] if rows else None}


def get_drafts(status: str = "pending") -> dict:
    status = status if status in ("pending", "sent", "discarded", "all") else "pending"
    items = mav_core.DRAFTS.list(status, limit=100) if mav_core.DRAFTS else []
    return {"drafts": items, "backend": mav_core.DRAFTS.backend if mav_core.DRAFTS else "none"}


def draft_action(action: str, payload: dict) -> dict:
    if not mav_core.DRAFTS:
        return {"ok": False, "error": "Drafts unavailable."}
    if action == "status":
        return {"ok": mav_core.DRAFTS.set_status(int(payload.get("id") or 0), str(payload.get("status") or "pending"))}
    if action == "delete":
        return {"ok": mav_core.DRAFTS.delete(int(payload.get("id") or 0))}
    if action == "add":
        title = str(payload.get("title") or "").strip()
        body = str(payload.get("body") or "").strip()
        if not title or not body:
            return {"ok": False, "error": "Title and body required."}
        did = mav_core.DRAFTS.add(
            mav_core.DEFAULT_CHAT_ID,
            str(payload.get("kind") or "other"),
            title,
            body,
            "dashboard",
            to=str(payload.get("to") or ""),
            subject=str(payload.get("subject") or ""),
        )
        return {"ok": did is not None, "id": did}
    if action == "edit":
        did = int(payload.get("id") or 0)
        ok = mav_core.DRAFTS.update(
            did,
            title=payload.get("title"),
            body=payload.get("body"),
            to=payload.get("to"),
            subject=payload.get("subject"),
        )
        return {"ok": ok}
    return {"ok": False, "error": "unknown action"}


def send_draft(draft_id: int) -> dict:
    """Send a draft as an email through the configured mail (Settings → Mail)."""
    d = mav_core.DRAFTS.get(draft_id) if mav_core.DRAFTS else None
    if not d:
        return {"ok": False, "error": "Unknown draft."}
    to = str(d.get("email_to") or "").strip()
    if not to:
        return {"ok": False, "error": "No recipient on this draft — add one in Edit."}
    try:
        import mav_mail  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Mail module unavailable: {str(exc)[:120]}"}
    res = mav_mail.send(
        to,
        d.get("email_subject") or d.get("title") or "",
        d.get("body") or "",
        in_reply_to=str(d.get("message_id") or ""),
    )
    if res.get("ok"):
        mav_core.DRAFTS.set_status(draft_id, "sent")
    return res


def get_actions() -> dict:
    items = mav_core.ACTIONS.list("all", limit=100) if mav_core.ACTIONS else []
    return {"actions": items, "backend": mav_core.ACTIONS.backend if mav_core.ACTIONS else "none"}


def mail_config() -> dict:
    """Mail status (no password!) + providers to pre-fill the form."""
    try:
        import mav_mail  # noqa: PLC0415

        return mav_mail.status()
    except Exception as exc:  # noqa: BLE001
        return {"configured": False, "error": str(exc)[:200], "presets": []}


def mail_save(payload: dict) -> dict:
    try:
        import mav_mail  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}
    imap = str(payload.get("imap") or "").strip()
    smtp = str(payload.get("smtp") or "").strip()
    user = str(payload.get("user") or "").strip()
    password = str(payload.get("password") or "")
    if not (imap and smtp and user and password):
        # A blank password keeps the stored one (like the model provider form).
        cur = mav_mail.load()
        password = password or cur.get("MAIL_PASS", "")
        if not (imap and smtp and user and password):
            return {"ok": False, "error": "Fill in the servers, your address and the password."}
    mav_mail.save(imap, smtp, user, password)
    return {"ok": True}


def mail_reply_draft(payload: dict) -> dict:
    """File a threaded reply for a message UID — server-side, so it uses the
    dashboard's Postgres (the single writer) and the shared mail config."""
    uid = str(payload.get("uid") or "").strip()
    body = str(payload.get("body") or "").strip()
    if not uid or not body:
        return {"ok": False, "error": "uid and body required."}
    try:
        from ocmail import make_reply_draft  # noqa: PLC0415

        return make_reply_draft(uid, body, subject=str(payload.get("subject") or ""),
                                chat_id=mav_core.DEFAULT_CHAT_ID)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:250]}


def mail_forget() -> dict:
    try:
        import mav_mail  # noqa: PLC0415

        mav_mail.forget()
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


def mail_test(payload: dict) -> dict:
    try:
        import mav_mail  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}
    cur = mav_mail.load()
    password = str(payload.get("password") or "") or cur.get("MAIL_PASS", "")
    res = mav_mail.test(
        str(payload.get("imap") or cur.get("MAIL_IMAP_SERVER") or "").strip(),
        str(payload.get("smtp") or cur.get("MAIL_SMTP_SERVER") or "").strip(),
        str(payload.get("user") or cur.get("MAIL_USER") or "").strip(),
        password,
    )
    return res


def draft_notify(draft_id: int) -> dict:
    """Turn a pending draft into a notification, so it reaches the phone."""
    d = mav_core.DRAFTS.get(draft_id) if mav_core.DRAFTS else None
    if not d:
        return {"ok": False, "error": "Unknown draft."}
    try:
        from ocnotify import notify  # noqa: PLC0415

        res = notify(
            f"✍️ Brouillon prêt · {d['title']}",
            (d.get("body") or "")[:600],
            chat_id=mav_core.DEFAULT_CHAT_ID,
            topic="draft",
            level="important",
            dedup_key=f"draft:{draft_id}",
        )
        mav_core.DRAFTS.set_status(draft_id, "sent")
        return {"ok": True, "notify": res}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


def interests_autonomy() -> str:
    """How much latitude Mav has to spawn its own watchdogs."""
    level = "suggest"
    try:
        rows = mav_core.pg_query("select value from preferences where key = 'interests.autonomy' limit 1")
        if rows and rows[0].get("value"):
            level = rows[0]["value"]
    except Exception:  # noqa: BLE001
        pass
    return level if level in ("off", "suggest", "auto") else "suggest"


def set_interests_autonomy(level: str) -> dict:
    level = (level or "suggest").strip().lower()
    if level not in ("off", "suggest", "auto"):
        return {"ok": False, "error": "Level must be off, suggest or auto."}
    mav_core.pg_exec(
        "insert into preferences (chat_id, key, value, ts) values (%s, 'interests.autonomy', %s, %s) "
        "on conflict (chat_id, key) do update set value = excluded.value, ts = excluded.ts",
        (mav_core.DEFAULT_CHAT_ID, level, int(time.time())),
    )
    return {"ok": True, "level": level}


def _selfinit_diff() -> dict:
    if mav_core.INTERESTS is None or mav_core.ocselfinit is None:
        return {"create": [], "update": [], "retire": [], "keep": [], "counts": {}}
    try:
        return mav_core.ocselfinit.reconcile(mav_core.INTERESTS, mav_core.JOBS_FILE, autonomy="suggest")
    except Exception as exc:  # noqa: BLE001
        return {"create": [], "update": [], "retire": [], "keep": [],
                "counts": {}, "error": str(exc)[:200]}


def get_interests() -> dict:
    """The interest profile, the self-init proposal, and the knobs to steer it."""
    items = mav_core.INTERESTS.list(include_muted=True) if mav_core.INTERESTS else []
    now = int(time.time())
    for it in items:
        due = int(it.get("next_due") or 0)
        it["due_in_days"] = round((due - now) / 86400, 1) if due else None
    diff = _selfinit_diff()
    return {
        "interests": items,
        "backend": mav_core.INTERESTS.backend if mav_core.INTERESTS else "none",
        "autonomy": interests_autonomy(),
        "categories": list(mav_core.CATEGORIES),
        "cadences": list(mav_core.CADENCES),
        "cadence_days": mav_core.CADENCE_DAYS,
        "selfinit": diff,
    }


def add_interest(payload: dict) -> dict:
    if mav_core.INTERESTS is None:
        return {"ok": False, "error": "Interests unavailable."}
    label = str(payload.get("label") or "").strip()
    if not label:
        return {"ok": False, "error": "A label is required."}
    rec = mav_core.INTERESTS.add(
        label,
        polarity=str(payload.get("polarity") or "like"),
        category=str(payload.get("category") or "other"),
        entity=str(payload.get("entity") or ""),
        cadence=str(payload.get("cadence") or ""),
        source="dashboard",
    )
    return {"ok": rec is not None, "interest": rec}


def update_interest(payload: dict) -> dict:
    if mav_core.INTERESTS is None:
        return {"ok": False, "error": "Interests unavailable."}
    key = str(payload.get("key") or "").strip()
    if not key:
        return {"ok": False, "error": "A key is required."}
    fields = {}
    for f in ("pinned", "muted", "cadence", "polarity", "label", "category", "notes"):
        if f in payload:
            fields[f] = payload[f]
    if payload.get("resolve_conflict"):
        fields["resolve_conflict"] = True
    rec = mav_core.INTERESTS.update(key, **fields)
    return {"ok": rec is not None, "interest": rec}


def delete_interest(key: str) -> dict:
    if mav_core.INTERESTS is None:
        return {"ok": False, "error": "Interests unavailable."}
    return {"ok": mav_core.INTERESTS.delete(key)}


def interest_feedback(key: str, positive: bool) -> dict:
    if mav_core.INTERESTS is None:
        return {"ok": False, "error": "Interests unavailable."}
    rec = mav_core.INTERESTS.feedback(key, positive)
    return {"ok": rec is not None, "interest": rec}


def interest_context(key: str) -> dict:
    """Open a chat about one interest: recent news + a prompt to work with.

    This is how a nudge becomes a conversation — Mav brings the topic, the user
    takes it from there.
    """
    if mav_core.INTERESTS is None:
        return {"ok": False, "error": "Interests unavailable."}
    interest = mav_core.INTERESTS.get(key)
    if not interest:
        return {"ok": False, "error": "Unknown interest."}
    label = interest.get("label") or key
    sid = mav_routines.routine_session(f"Intérêt · {label}")
    # Best-effort headline context so the chat does not start from nothing.
    try:
        from ocwatch import news_items  # noqa: PLC0415

        query = interest.get("entity") or interest.get("label") or key
        heads = news_items(query)[:5]
    except Exception:  # noqa: BLE001
        heads = []
    lines = [
        f"Contexte : « {label} » fait partie des centres d'intérêt de l'utilisateur "
        f"(catégorie {interest.get('category') or 'autre'}, suivi {interest.get('cadence') or 'mensuel'}).",
        "Actualité récente à creuser :",
    ]
    lines += [f"- {h.get('title')} ({h.get('link')})" for h in heads] or ["- (rien de frais)"]
    lines.append("Ouvre la conversation sur ce sujet : dis-moi ce qui bouge et pose-moi une question.")
    prompt = "\n".join(lines)
    try:
        answer = mav_stream.ask(prompt, mav_core.DEFAULT_AGENT, sid, raw_session=True, with_memory=False)
        if answer and not answer.startswith("Error:"):
            return {"ok": True, "session": sid, "answer": answer}
        return {"ok": True, "session": sid, "answer": ""}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200], "session": sid}


def selfinit_apply() -> dict:
    """Force Mav to bring its watchdogs in line now (regardless of autonomy)."""
    if mav_core.INTERESTS is None or mav_core.ocselfinit is None:
        return {"ok": False, "error": "Self-init unavailable."}
    try:
        res = mav_core.ocselfinit.reconcile(mav_core.INTERESTS, mav_core.JOBS_FILE, autonomy="auto")
        return {"ok": True, **res}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


def global_search(query: str) -> dict:
    q = query.strip()
    if not q:
        return {"documents": [], "conversations": [], "facts": []}
    docs, convs, facts = [], [], []
    who, args = mav_core.mine()
    try:
        if not mav_core.is_owner():
            raise PermissionError  # indexed documents are the owner's
        docs = mav_core.pg_query(
            "select title, left(body, 240) as excerpt, source, ts "
            "from documents where tsv @@ plainto_tsquery('french', %s) "
            "order by ts desc limit 8",
            (q,),
        )
    except Exception:
        pass
    try:
        convs = mav_core.pg_query(
            "select question, left(answer, 240) as answer, ts from conversations "
            f"where (question ilike %s or answer ilike %s) and {who} order by ts desc limit 8",
            (f"%{q}%", f"%{q}%", *args),
        )
    except Exception:
        pass
    try:
        facts = mav_core.pg_query(
            f"select fact, ts from facts where fact ilike %s and {who} order by ts desc limit 8",
            (f"%{q}%", *args),
        )
    except Exception:
        pass
    return {"documents": docs, "conversations": convs, "facts": facts}


def forget_account(uid: int) -> dict:
    """Erase a removed family member's data: chats, routines, memory, watch
    items, notifications, preferences and devices. Never the owner's."""
    if uid == mav_core.DEFAULT_CHAT_ID:
        return {}
    out = {"chats": 0, "routines": 0, "rows": 0}
    jobs = mav_core.read_json(mav_core.JOBS_FILE, [])
    jobs = jobs if isinstance(jobs, list) else []
    theirs = {j.get("name") for j in jobs if mav_routines.job_owner(j.get("name"), [j]) == uid}
    if theirs:
        mav_core.write_json(mav_core.JOBS_FILE, [j for j in jobs if j.get("name") not in theirs])
        out["routines"] = len(theirs)
    meta = mav_core.read_json(mav_core.SESSIONS_META, {}) or {}
    for s_ in mav_chat._list_raw_sessions():
        title = str(s_.get("title", ""))
        if mav_chat.session_owner(s_["id"], title, meta.get(s_["id"], {}), jobs) == uid:
            if mav_chat.delete_session(s_["id"]):
                out["chats"] += 1
    for table in ("conversations", "facts", "notifications", "notify_digest", "watch_items", "preferences"):
        try:
            rows = mav_core.pg_query(
                f"with d as (delete from {table} where chat_id = %s returning 1) select count(*) n from d", (uid,))
            out["rows"] += int(rows[0]["n"]) if rows else 0
        except Exception:  # noqa: BLE001
            pass
    import mav_agents  # noqa: PLC0415

    mav_agents.forget(uid)  # their sign-ins, tokens and workspaces, in the runner
    subs = mav_core.read_json(mav_core.PUSH_FILE, [])
    if isinstance(subs, list) and any(x.get("user") == uid for x in subs):
        mav_core.write_json(mav_core.PUSH_FILE, [x for x in subs if x.get("user") != uid])
    data = mav_core.read_json(mav_routines.ONBOARDING_FILE, {})
    if isinstance(data, dict) and isinstance(data.get("members"), dict) and data["members"].pop(str(uid), None):
        mav_core.write_json(mav_routines.ONBOARDING_FILE, data)
    return out


SCHEMA_FILE = Path(mav_core.STATIC_DIR).parent / "scripts" / "schema.sql"


def prepare_database(wait_s: float = 300.0) -> bool:
    """The whole schema (scripts/schema.sql, then the later columns), once the
    database answers. Runs beside the web app, which listens at once instead
    of waiting for the database: a sleeping Postgres (Neon) no longer delays
    the page. Idempotent; gives up after `wait_s` (memory stays off until the
    next start)."""
    deadline = time.time() + wait_s
    pause = 1.0
    while True:
        try:
            if SCHEMA_FILE.is_file():
                mav_core.pg_exec(SCHEMA_FILE.read_text(encoding="utf-8"))
            ensure_schema()
            print("[mav web] database schema ready", flush=True)
            return True
        except Exception as exc:  # noqa: BLE001
            if time.time() + pause > deadline:
                print(f"[mav web] database unreachable, memory is off: {exc}", flush=True)
                return False
            time.sleep(pause)
            pause = min(pause * 2, 15.0)


def ensure_schema() -> None:
    """Columns added after the first release (idempotent, silent without PG)."""
    try:
        mav_core.pg_exec(
            "CREATE TABLE IF NOT EXISTS notifications (id bigserial PRIMARY KEY, ts bigint NOT NULL, "
            "chat_id bigint, topic text, title text, body text, dedup_key text, channels text[], "
            "delivered boolean DEFAULT true)"
        )
        mav_core.pg_exec("ALTER TABLE notifications ADD COLUMN IF NOT EXISTS link text")
        # Email drafts: recipient and subject, added with the Mail feature.
        mav_core.pg_exec("ALTER TABLE drafts ADD COLUMN IF NOT EXISTS email_to text")
        mav_core.pg_exec("ALTER TABLE drafts ADD COLUMN IF NOT EXISTS email_subject text")
        # The original Message-ID, so the reply threads in the mailbox.
        mav_core.pg_exec("ALTER TABLE drafts ADD COLUMN IF NOT EXISTS message_id text")
        # Interests profile (what the user cares about) and the watchdog routines
        # Mav spawns from it.
        if mav_core.INTERESTS is not None:
            try:
                mav_core.INTERESTS._ensure()
                if mav_core.INTERESTS._pg is not None:
                    mav_core.INTERESTS._pg.cursor().execute(
                        "ALTER TABLE interests ADD COLUMN IF NOT EXISTS last_ref text"
                    )
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass


__all__ = ['agent_memory', 'SCHEMA_FILE', 'reviewed_until', 'REVIEW_KEY', 'prepare_database', 'forget_account', '_selfinit_diff', 'add_interest', 'answer_metrics', 'backup_places', 'budget_blocked', 'calendar_action', 'calendar_view', 'channels_action', 'delete_interest', 'draft_action', 'draft_notify', 'ensure_schema', 'get_actions', 'get_drafts', 'get_interests', 'get_memory', 'get_notification', 'get_notifications', 'global_search', 'interest_context', 'interest_feedback', 'interests_autonomy', 'mail_config', 'mail_forget', 'mail_reply_draft', 'mail_save', 'mail_test', 'memory_action', 'record_notification', 'record_speed', 'record_usage', 'selfinit_apply', 'send_draft', 'set_interests_autonomy', 'update_interest']
