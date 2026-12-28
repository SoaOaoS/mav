#!/usr/bin/env python3
"""Mav background worker.

Runs everything that has to happen without the dashboard being open:
  - routines (jobs.json): each run happens in the routine's own chat in the
    dashboard ("Routine · <name>"), with what Mav remembers about you, then a
    push notification and an inbox entry link back to that chat;
  - "keep an eye on" (web pages, prices, news topics): a push alert only when
    something actually changes.

Chat itself goes through the dashboard (dashboard/server/mav_api.py).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx

import ocbriefing
import occalendar
import occli
import ocevents
import ocusage
from ocbus import EventBus
from occonditions import should_run
from ocinterests import Interests
from ocjobs import DAYS, Scheduler, load_jobs, plain_summary
from ocmemory import Memory
from ocnotify import _pref, ensure_schema, flush_digest, notify, recent
from ocprogress import ProgressTracker, follow
from ocpursuit import headline_for, mark_pursued
from ocselfinit import reconcile
from ocwatch import Watch, news_items
from ocfs import write_json

# --------------------------------------------------------------------- config

OPENCODE_URL = os.environ.get("OPENCODE_URL", "http://127.0.0.1:4096").rstrip("/")
OPENCODE_PASSWORD = os.environ.get("OPENCODE_SERVER_PASSWORD", "")
OPENCODE_USERNAME = os.environ.get("OPENCODE_SERVER_USERNAME", "opencode")

MODEL = os.environ.get("OPENCODE_MODEL", "").strip()
DEFAULT_AGENT = os.environ.get("OPENCODE_AGENT", "").strip() or "assistant"

# The single owner of this Mav install: memory, watch items and preferences
# are attached to this id (older installs keep their previous id, and data).
OWNER_ID = int(os.environ.get("MAV_CHAT_ID", "0") or 0)

# Safety net: if no event arrives for this long, the job is considered stuck.
IDLE_TIMEOUT = float(os.environ.get("IDLE_TIMEOUT", "1800"))

BOT_DIR = Path(os.environ.get("BOT_DIR", Path(__file__).resolve().parent))
JOBS_FILE = Path(os.environ.get("JOBS_FILE", BOT_DIR / "jobs.json"))
JOBS_STATE = Path(os.environ.get("JOBS_STATE", BOT_DIR / "jobs_state.json"))

JOB_RETRIES = int(os.environ.get("JOB_RETRIES", "1"))
JOB_RETRY_DELAY = float(os.environ.get("JOB_RETRY_DELAY", "60"))

# Digest: collect alerts below the proactivity bar and send one recap per day
# at this hour (0-23), instead of a dozen small pushes. DIGEST_HOUR=0 disables.
DIGEST_HOUR = int(os.environ.get("DIGEST_HOUR", "19"))
DIGEST_STATE = BOT_DIR / "digest_state.json"

# Routine chats, shared with the dashboard (same title scheme).
CHAT_PREFIX = "dash: "
ROUTINE_PREFIX = "Routine · "

# How many of a chat's newest messages are read while a routine runs. A
# routine's chat keeps every run (a daily one: hundreds of messages after a
# few months), and the engine reads back only the newest ones on request; the
# same window is used before and after, so "new" means "not there before".
MSG_WINDOW = int(os.environ.get("MAV_MSG_WINDOW", "100"))

# Answers that mean "nothing to report": no push for those.
QUIET_ANSWERS = {"RAS", "RAS.", "NOTHING TO REPORT", "NOTHING TO REPORT.", "ALL CLEAR", "ALL CLEAR."}

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("mav-worker")

http: httpx.AsyncClient | None = None
bus: EventBus | None = None
memory = Memory(BOT_DIR / "memory.json")
interests = Interests(BOT_DIR / "interests.json", chat_id=OWNER_ID)
usage = ocusage.Usage(BOT_DIR / "usage.json")

# How often the interests/pursuit pass runs (seconds). Default: 6 h. The
# per-interest cadence (weekly/monthly…) is enforced by the store itself, so
# this is only the polling rhythm.
PURSUIT_INTERVAL = int(os.environ.get("PURSUIT_INTERVAL", "21600"))


# ------------------------------------------------------------- opencode calls


async def new_session(title: str) -> str:
    r = await http.post(f"{OPENCODE_URL}/session", json={"title": title}, timeout=30)
    r.raise_for_status()
    return r.json()["id"]


async def routine_session(name: str) -> str:
    """The routine's chat in the dashboard, created on its first run. The
    engine filters its chats by title (`search`); an engine that ignores it
    lists them all, and the exact title still decides."""
    title = CHAT_PREFIX + ROUTINE_PREFIX + name
    r = await http.get(f"{OPENCODE_URL}/session", params={"search": title}, timeout=30)
    r.raise_for_status()
    for s in r.json() or []:
        if s.get("title") == title:
            return s["id"]
    return await new_session(title)


async def agent_known(agent: str) -> bool:
    try:
        r = await http.get(f"{OPENCODE_URL}/agent", timeout=15)
        return any(a.get("name") == agent for a in r.json() or [])
    except Exception:  # noqa: BLE001
        return True


def extract_answer(payload: dict) -> str:
    texts = [
        (p.get("text") or "").strip()
        for p in payload.get("parts") or []
        if p.get("type") == "text" and not p.get("synthetic") and (p.get("text") or "").strip()
    ]
    return texts[-1] if texts else ""


async def recent_messages(session_id: str) -> list[dict]:
    """The chat's newest messages (MSG_WINDOW), oldest first."""
    r = await http.get(f"{OPENCODE_URL}/session/{session_id}/message",
                       params={"limit": MSG_WINDOW}, timeout=60)
    r.raise_for_status()
    return r.json() or []


def new_assistant_entries(entries: list[dict], before: set) -> list[dict]:
    return [
        e for e in entries
        if (e.get("info") or {}).get("role") == "assistant"
        and (e.get("info") or {}).get("id") not in before
    ]


def answer_of(entries: list[dict]) -> str:
    """The last assistant text in `entries`."""
    for entry in reversed(entries):
        if (entry.get("info") or {}).get("role") == "assistant":
            text = extract_answer(entry)
            if text:
                return text
    return ""


async def last_assistant_text(session_id: str) -> str:
    return answer_of(await recent_messages(session_id))


def job_owner(job: dict) -> int:
    """Who a routine works for (routines without an owner are the owner's)."""
    try:
        return int(job.get("owner", OWNER_ID))
    except (TypeError, ValueError):
        return OWNER_ID


async def run_prompt(session_id: str, prompt: str, agent: str,
                     context: str = "", chat_id: int = OWNER_ID) -> tuple[str, ProgressTracker]:
    """Send the prompt, follow the session until idle, return the answer."""
    queue = bus.subscribe(session_id)
    tracker = ProgressTracker(agent)
    body: dict = {"parts": [{"type": "text", "text": prompt}]}
    if context:
        body["parts"].insert(0, {"type": "text", "text": context, "synthetic": True})
    # Routines know what Mav remembers about you (facts + related exchanges).
    try:
        ctx = memory.context_block(chat_id, prompt)
        if ctx:
            body["parts"].insert(0, {"type": "text", "text": ctx, "synthetic": True})
    except Exception as exc:  # noqa: BLE001
        log.debug("memory unavailable: %s", exc)
    if MODEL and "/" in MODEL:
        provider, model = MODEL.split("/", 1)
        body["model"] = {"providerID": provider, "modelID": model}
    if agent:
        body["agent"] = agent

    async def ignore(_text: str) -> None:
        return None

    try:
        before = await message_ids(session_id)
        r = await http.post(
            f"{OPENCODE_URL}/session/{session_id}/prompt_async", json=body, timeout=30
        )
        r.raise_for_status()
        # The end is announced on the event stream; a slow poll of the messages
        # backs it up, so a lost event no longer leaves a routine hanging for
        # IDLE_TIMEOUT.
        watchers = [
            asyncio.create_task(follow(queue, tracker, ignore, idle_timeout=IDLE_TIMEOUT)),
            asyncio.create_task(poll_until_done(session_id, before, tracker)),
        ]
        try:
            await asyncio.wait(watchers, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in watchers:
                t.cancel()
        # One read for both the cost of the run and its answer.
        try:
            entries = await recent_messages(session_id)
        except Exception as exc:  # noqa: BLE001
            log.debug("answer not read: %s", exc)
            entries = []
        await record_usage(session_id, before, entries)
        if tracker.error:
            return "", tracker
        return answer_of(entries), tracker
    finally:
        bus.unsubscribe(session_id, queue)


async def record_usage(session_id: str, before: set, entries: list[dict] | None = None) -> None:
    """Count the routine's tokens and cost; warn once near the budget."""
    try:
        if entries is None:
            entries = await recent_messages(session_id)
        entries = new_assistant_entries(entries, before)
        await asyncio.to_thread(usage.record_entries, "routine", entries)
        level = await asyncio.to_thread(usage.alert_due)
    except Exception as exc:  # noqa: BLE001
        log.debug("usage not recorded: %s", exc)
        return
    if level:
        b = usage.budget()
        notify(
            "💸 Budget reached" if level >= 100 else "💸 80 % of your budget used",
            f"${usage.month_cost():.2f} of ${b['monthly_usd']:.2f} this month.",
            chat_id=OWNER_ID, topic="usage", url="./#settings/usage",
            level="important", dedup_key=f"budget:{level}:{time.strftime('%Y-%m')}",
        )


async def message_ids(session_id: str) -> set:
    try:
        return {(e.get("info") or {}).get("id") for e in await recent_messages(session_id)}
    except Exception:  # noqa: BLE001
        return set()


async def poll_until_done(session_id: str, before: set, tracker: ProgressTracker,
                          every: float = 5.0) -> None:
    """Mark the tracker done once the answer's last step has finished."""
    while not tracker.done:
        await asyncio.sleep(every)
        try:
            entries = await recent_messages(session_id)
        except Exception:  # noqa: BLE001
            continue
        new = new_assistant_entries(entries, before)
        if not new:
            continue
        info = new[-1].get("info") or {}
        finish = info.get("finish")
        if info.get("error") and finish is not None:
            err = info.get("error") or {}
            tracker.error = str(err.get("name") or "error")
            tracker.done = True
        elif finish is not None and finish != "tool-calls":
            tracker.done = True


# ------------------------------------------------------------- scheduled jobs


def _resolve_condition(job: dict) -> tuple[bool, str]:
    """Evaluate a routine's ``skip_if`` without touching the model.

    The `source` is the condition's own literal when present; otherwise an
    empty source makes Mav run anyway (unknown = do not silently skip a
    report), except for an explicit "only if X" which is skipped when unknown.
    """
    cond = job.get("skip_if")
    if not cond:
        return True, ""
    source = str(cond.get("source") or "")
    day = DAYS[datetime.now().weekday()]
    try:
        ok = should_run(job, source=source, weekday=day)
    except Exception as exc:  # noqa: BLE001
        log.warning("condition for %s failed (%s), running anyway", job.get("name"), exc)
        ok = True
    why = "" if ok else f"condition {cond.get('type', '?')} not met"
    return ok, why


def goal_checkin(job: dict, today: datetime | None = None) -> str:
    """What a goal asks at each of its check-ins: how it went, and the next
    step, with the time left. Earlier check-ins are in the goal's chat."""
    today = today or datetime.now()
    try:
        by = datetime.strptime(str(job.get("goal_by")), "%Y-%m-%d")
        left = (by.date() - today.date()).days
        when = f"by {by.strftime('%d %B %Y')} ({left} days left)" if left >= 0 else f"by {by.strftime('%d %B %Y')} (passed)"
    except ValueError:
        when = ""
    return (
        f"Check-in on my goal: {job['prompt']} {when}.\n"
        "In my language and in a few lines: ask how it went since the last check-in (they are above in "
        "this chat), say plainly whether I am on track for the date, and give the one next step for the "
        "coming week. If the date has passed, ask whether I reached it."
    )


async def run_job(job: dict, extra_context: str = "") -> None:
    name = job["name"]
    if job.get("kind") == "reminder":
        # A reminder you set yourself: its words, at its time, even in the
        # quiet hours you chose it for. No model, no cost.
        notify(
            f"⏰ {name}",
            str(job.get("prompt") or "")[:300],
            chat_id=job_owner(job),
            topic="reminder",
            level="important",
            force=True,
            dedup_key=f"reminder:{name}:{job.get('at', '')}",
            channels=job.get("channels") or None,
        )
        log.info("reminder %s delivered", name)
        return
    ok, why = _resolve_condition(job)
    if not ok:
        log.info("routine %s skipped: %s", name, why)
        return
    agent = job.get("agent") or DEFAULT_AGENT
    known = await agent_known(agent)
    # Claude Code or Codex, with the subscription of the routine's owner: the
    # budget is about the model Mav pays for, not about them.
    cli = agent in occli.HELPERS and not known
    if usage.blocked() and not cli:
        log.warning("routine %s skipped: the monthly budget is used up", name)
        return
    if not known and not cli:
        agent = ""
    session_id = await routine_session(name)
    owner = job_owner(job)
    log.info("routine %s -> chat %s (helper %s, for %s)", name, session_id, agent or "default", owner)

    briefing = ocbriefing.is_briefing(job)
    context = await asyncio.to_thread(briefing_context, owner) if briefing else ""
    context = "\n\n".join(c for c in (context, extra_context) if c)
    prompt = goal_checkin(job) if job.get("kind") == "goal" else job["prompt"]
    if cli:
        res = await asyncio.to_thread(occli.run_task, BOT_DIR, session_id, agent, prompt, owner, context=context, title=name)
        answer, error = res["text"], res.get("error")
    else:
        res = {}
        answer, tracker = await run_prompt(session_id, prompt, agent, context, owner)
        error = tracker.error

    if error:
        retries = int(job.get("retries", JOB_RETRIES))
        if res.get("kind") in ("auth", "quota", "not_set_up", "not_installed", "sandbox", "timeout"):
            retries = 0  # asking again in a minute changes nothing
        if retries > 0:
            log.warning("routine %s failed (%s), retrying in %.0fs", name, error, JOB_RETRY_DELAY)
            await asyncio.sleep(JOB_RETRY_DELAY)
            await run_job(dict(job, retries=retries - 1), extra_context)
            return
        notify(
            f"⚠️ {name} failed",
            str(error)[:200],
            chat_id=owner,
            topic="routine",
            url=f"./#chat/{session_id}",
            dedup_key=f"routine-fail:{name}:{time.strftime('%Y-%m-%d')}",
            channels=job.get("channels") or None,
        )
        return

    if not answer or answer.strip().upper() in QUIET_ANSWERS:
        log.info("routine %s: nothing to report", name)
        return

    # Directives ([[chart:…]], [[file:…]]) and images are rendered in the
    # routine chat but cannot show in plain-text notifications: drop them.
    summary = plain_summary(answer)
    notify(
        "☀️ Your briefing" if briefing else f"🎯 {name}" if job.get("kind") == "goal" else f"🔁 {name}",
        summary,
        chat_id=owner,
        topic="briefing" if briefing else "routine",
        # The briefing is the point of the day: push it whatever the level.
        level="important" if briefing else None,
        url=f"./#chat/{session_id}",
        dedup_key=f"routine:{name}:{time.strftime('%Y-%m-%d %H:%M')}",
        channels=job.get("channels") or None,
    )


def briefing_context(chat_id: int = OWNER_ID) -> str:
    """What the daily briefing should know (blocking: run in a thread)."""
    facts, drafts, items = [], 0, []
    try:
        facts = memory.facts(chat_id, limit=30)
    except Exception:  # noqa: BLE001
        facts = []
    if chat_id != OWNER_ID:
        # A family member's briefing: their memory and notifications only
        # (drafts, interests and the calendars are the owner's).
        return ocbriefing.build_context(facts=facts, notifications=recent(40, chat_id), drafts=0, interests=[])
    try:
        from ocdrafts import Drafts  # noqa: PLC0415

        drafts = len(Drafts().list("pending"))
    except Exception:  # noqa: BLE001
        drafts = 0
    try:
        items = interests.list(include_muted=False)
    except Exception:  # noqa: BLE001
        items = []
    return ocbriefing.build_context(
        facts=facts, notifications=recent(40, chat_id), drafts=drafts, interests=items,
        events=calendar_today(),
    )


def calendar_today() -> list[str] | None:
    """Today's events for the briefing; None when no calendar is connected."""
    try:
        if not occalendar.load():
            return None
        return occalendar.briefing_lines(occalendar.today())
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar for the briefing: %s", exc)
        return None


# ---------------------------------------------------------------- calendar


async def calendar_once(now: datetime | None = None) -> int:
    """Fire the "N minutes before an event" routines whose moment is now."""
    # The calendars are the owner's: only their routines may follow them.
    jobs = [j for j in load_jobs(JOBS_FILE) if occalendar.before_rule(j) and job_owner(j) == OWNER_ID]
    if not jobs or not occalendar.load():
        return 0
    now = (now or datetime.now()).astimezone()
    lead = occalendar.max_lead(jobs)
    # A window aligned on 5-minute steps: the same one (and so the cache) for
    # five ticks in a row, instead of asking the server every minute.
    start = now - timedelta(minutes=2)
    start = start.replace(minute=start.minute - start.minute % 5, second=0, microsecond=0)
    evts = await asyncio.to_thread(occalendar.events, start, start + timedelta(minutes=lead + 15))
    fired = await asyncio.to_thread(occalendar.load_fired)
    due = occalendar.due_before(jobs, evts, now, fired)
    for job, event in due:
        log.info("calendar: %s, %s min before %s", job["name"], occalendar.before_rule(job)["minutes"], event["title"])
        fired.add(occalendar.fire_key(job, event))
        _spawn(_safe_run_job(job, occalendar.event_context(event, occalendar.before_rule(job)["minutes"])))
    if due:
        await asyncio.to_thread(occalendar.save_fired, fired)
    return len(due)


async def calendar_loop() -> None:
    while True:
        try:
            await calendar_once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("calendar loop error")
        await asyncio.sleep(60 - time.time() % 60 + 1)  # just after each minute


# ---------------------------------------------------------------- events


async def run_events_once() -> int:
    """Fire every routine subscribed to the events received since last tick.

    Events are consumed even when no routine matches, so they do not pile up.
    Returns how many routines were launched.
    """
    events = ocevents.pending()
    if not events:
        return 0
    jobs = load_jobs(JOBS_FILE)
    fired = 0
    for event in events:
        for job in jobs:
            # Events (webhooks, mail…) are the owner's, like the calendars.
            if job.get("enabled", True) and job_owner(job) == OWNER_ID and ocevents.matches(job, event):
                log.info("event %s/%s -> routine %s", event.get("kind"), event.get("id"), job["name"])
                _spawn(_safe_run_job(job))
                fired += 1
        ocevents.consume(event["id"])
    return fired


# asyncio keeps only a weak reference to tasks: hold them until they finish,
# or a routine can be garbage-collected mid-run.
_TASKS: set = set()


def _spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return task


async def _safe_run_job(job: dict, extra_context: str = "") -> None:
    try:
        await run_job(job, extra_context)
    except Exception:  # noqa: BLE001
        log.exception("event-triggered routine %s failed", job.get("name"))


async def events_loop() -> None:
    while True:
        try:
            await run_events_once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("events loop error")
        await asyncio.sleep(30)


# ---------------------------------------------------------------- interests


def interests_autonomy() -> str:
    """How much latitude Mav has to spawn watchdogs: off | suggest | auto."""
    val = (_pref(OWNER_ID, "interests.autonomy", "suggest") or "suggest").strip().lower()
    return val if val in ("off", "suggest", "auto") else "suggest"


async def self_init_once() -> dict:
    """Bring Mav's self-generated watchdogs in line with the user's interests.

    In ``auto`` mode this creates/updates/retires routines in jobs.json; the
    scheduler picks them up without a restart. In ``suggest``/``off`` it only
    computes the diff, which the dashboard surfaces as a proposal.
    """
    try:
        return await asyncio.to_thread(
            reconcile, interests, JOBS_FILE, autonomy=interests_autonomy()
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("self-init failed: %s", exc)
        return {"applied": False, "error": str(exc)[:200]}


async def self_init_loop() -> None:
    while True:
        try:
            res = await self_init_once()
            if res.get("applied") and res.get("counts"):
                log.info("self-init: %s", res["counts"])
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("self-init loop error")
        await asyncio.sleep(PURSUIT_INTERVAL)


async def pursuit_once() -> list[dict]:
    """Reach out about interests that have something concrete to say.

    The decision (which interest, which story) is pure and done in a thread;
    only the delivery touches the engine/notifications. A bare interest with no
    fresh, matching story is left alone: no fake small talk.
    """
    try:
        chosen = await asyncio.to_thread(
            lambda: [
                (i, headline_for(i, (news_items(i.get("entity") or i.get("label") or i.get("key")))
                                 or [], seen_ref=i.get("last_ref") or ""))
                for i in interests.due()
            ]
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("pursuit planning failed: %s", exc)
        return []

    out: list[dict] = []
    for interest, hit in chosen:
        if not hit:
            continue
        last = int(interest.get("last_pursued") or 0)
        if last and time.time() - last < 20 * 3600:
            continue
        url, sid = "./", ""
        try:
            sid = await routine_session(f"Intérêt · {interest.get('label') or interest['key']}")
            url = f"./#chat/{sid}"
        except Exception as exc:  # noqa: BLE001
            log.warning("pursuit session failed: %s", exc)
        notify(
            f"✨ {interest.get('label') or interest['key']}",
            (hit.get("title") or "")[:200],
            chat_id=OWNER_ID,
            topic="pursuit",
            url=url,
            level="useful",
            dedup_key=f"pursuit:{interest['key']}:{hit.get('ref')}",
        )
        try:
            mark_pursued(interests, interest, hit)
        except Exception as exc:  # noqa: BLE001
            log.warning("pursuit mark failed: %s", exc)
        out.append({"key": interest["key"], "hit": hit, "session": sid})
        log.info("pursuit: reached out about %s", interest.get("key"))
    return out


async def pursuit_loop() -> None:
    while True:
        try:
            if interests_autonomy() != "off":
                await pursuit_once()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("pursuit loop error")
        await asyncio.sleep(PURSUIT_INTERVAL)


# ---------------------------------------------------------------- digest


def _digest_time(now: datetime) -> bool:
    if DIGEST_HOUR <= 0 or now.hour != DIGEST_HOUR:
        return False
    try:
        import json  # noqa: PLC0415

        last = json.loads(DIGEST_STATE.read_text()).get("last")
    except Exception:
        last = None
    return last != now.strftime("%Y-%m-%d")


def _mark_digest(now: datetime) -> None:
    try:
        write_json(DIGEST_STATE, {"last": now.strftime("%Y-%m-%d")})
    except Exception:
        pass


def learned_this_week(chat_id: int = OWNER_ID, now: float | None = None) -> int:
    """How many facts Mav learned by itself since they were last reviewed
    (at most a week back). 0 without a database."""
    now = now or time.time()
    try:
        rows = memory._q(
            "select value from preferences where chat_id = %s and key = 'memory.reviewed_until' limit 1",
            (chat_id,)) or []
        since = max(int(rows[0]["value"]) if rows else 0, int(now) - 7 * 86400)
        rows = memory._q(
            "select count(*) as n from facts where chat_id = %s and coalesce(source, '') <> 'dashboard' and ts > %s",
            (chat_id, since)) or []
        return int(rows[0]["n"]) if rows else 0
    except Exception as exc:  # noqa: BLE001
        log.debug("memory review count: %s", exc)
        return 0


def memory_review_nudge(now: datetime, chat_id: int = OWNER_ID) -> bool:
    """Sunday, with the recap: "Mav learned 4 things about you this week"."""
    if now.weekday() != 6:
        return False
    n = learned_this_week(chat_id, now.timestamp())
    if not n:
        return False
    notify(
        "🧠 What Mav learned this week",
        f"{n} thing{'s' if n > 1 else ''} about you, to look over on Today: keep, fix or forget.",
        chat_id=chat_id,
        topic="memory",
        level="useful",
        url="./",
        dedup_key=f"memory-review:{now.strftime('%Y-%W')}",
    )
    return True


async def digest_loop() -> None:
    """Once a day, send the collected low-priority alerts as one recap."""
    while True:
        try:
            now = datetime.now()
            if _digest_time(now):
                res = flush_digest(OWNER_ID)
                _mark_digest(now)
                if res.get("count"):
                    log.info("digest sent: %d item(s)", res["count"])
                await asyncio.to_thread(memory_review_nudge, now)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("digest loop error")
        await asyncio.sleep(60)


# ---------------------------------------------------------------- lifecycle


async def main() -> None:
    global http, bus
    auth = (OPENCODE_USERNAME, OPENCODE_PASSWORD) if OPENCODE_PASSWORD else None
    http = httpx.AsyncClient(auth=auth, timeout=60)
    bus = EventBus(http, OPENCODE_URL)
    bus.start()

    try:
        ensure_schema()
    except Exception as exc:  # noqa: BLE001
        log.warning("notifications schema unavailable: %s", exc)

    try:
        r = await http.get(f"{OPENCODE_URL}/global/health", timeout=10)
        log.info("opencode engine: %s", r.json())
    except Exception as exc:  # noqa: BLE001
        log.warning("engine unreachable at %s: %s (will keep retrying)", OPENCODE_URL, exc)

    async def runner(job: dict) -> None:
        await run_job(job)

    try:
        ocevents.ensure_schema()
    except Exception as exc:  # noqa: BLE001
        log.warning("events schema unavailable: %s", exc)

    scheduler = Scheduler(JOBS_FILE, JOBS_STATE, runner)
    scheduler.start()
    watch = Watch(OWNER_ID)
    watch_task = asyncio.create_task(watch.run())
    events_task = asyncio.create_task(events_loop())
    calendar_task = asyncio.create_task(calendar_loop())
    digest_task = asyncio.create_task(digest_loop())
    # Self-init first, then the pursuit loop: Mav gives itself the watchdogs
    # its interests require before deciding whether to reach out.
    selfinit_task = asyncio.create_task(self_init_loop())
    pursuit_task = asyncio.create_task(pursuit_loop())
    log.info("worker ready: %d routine(s), owner %s", len(load_jobs(JOBS_FILE)), OWNER_ID)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()

    log.info("stopping")
    watch_task.cancel()
    events_task.cancel()
    calendar_task.cancel()
    digest_task.cancel()
    selfinit_task.cancel()
    pursuit_task.cancel()
    await scheduler.stop()
    await bus.stop()
    await http.aclose()


if __name__ == "__main__":
    asyncio.run(main())
