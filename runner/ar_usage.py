"""How much of a subscription's allowance is used: the windows Claude Code and
Codex report (5 hours, the week), and the tokens Mav's own runs spent, by day.

The CLIs keep the sign-in the person gave them. The same OAuth token answers
how much of the window is gone; nothing here changes the account or spends
anything.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import ar_cli
import ar_core

CLAUDE_USAGE = "https://api.anthropic.com/api/oauth/usage"
CODEX_USAGE = "https://chatgpt.com/backend-api/wham/usage"
CACHE_SECONDS = 120  # two open pages must not hammer the provider
DAYS = 7

_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_lock = threading.Lock()


class UsageError(Exception):
    """A limit that cannot be read, with a sentence a person can act on."""


def _get(url: str, headers: dict, timeout: float = 15) -> dict:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
        data = json.loads(body)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise UsageError("The sign-in has expired — reconnect it in Settings, Agents.") from exc
        raise UsageError(f"The provider refused the request ({exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise UsageError(f"Could not reach the provider ({exc}).") from exc
    if not isinstance(data, dict):
        raise UsageError("The provider answered something unexpected.")
    return data


def _epoch(value) -> int | None:
    """A reset time given as an epoch or an ISO date, as an epoch."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _label(seconds: int | None, fallback: str) -> str:
    if seconds and 6 * 86400 <= seconds <= 8 * 86400:
        return "Week"
    if seconds and seconds <= 6 * 3600:
        return "5 hours"
    return fallback


def _claude(user: str) -> dict:
    path = ar_core.user_dir(user, "claude") / ".claude" / ".credentials.json"
    creds = json.loads(path.read_text(encoding="utf-8"))
    oauth = creds.get("claudeAiOauth") or {}
    token = str(oauth.get("accessToken") or "")
    if not token:
        raise UsageError("Claude Code is not signed in.")
    data = _get(CLAUDE_USAGE, {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": f"claude-code/{ar_cli.ADAPTERS['claude'].version}",
    })
    windows = []
    for key, fallback in (("five_hour", "5 hours"), ("seven_day", "Week"),
                          ("seven_day_opus", "Week · Opus"), ("seven_day_sonnet", "Week · Sonnet")):
        w = data.get(key)
        if isinstance(w, dict) and w.get("utilization") is not None:
            windows.append({"key": key, "label": fallback, "pct": round(float(w.get("utilization") or 0), 1),
                            "resets_at": _epoch(w.get("resets_at"))})
    return {"plan": str(oauth.get("subscriptionType") or ""), "windows": windows}


def _codex(user: str) -> dict:
    path = ar_core.user_dir(user, "codex") / ".codex" / "auth.json"
    auth = json.loads(path.read_text(encoding="utf-8"))
    tokens = auth.get("tokens") or {}
    token = str(tokens.get("access_token") or "")
    if not token:
        raise UsageError("Codex is not signed in.")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": f"codex_cli_rs/{ar_cli.ADAPTERS['codex'].version}",
    }
    if tokens.get("account_id"):
        headers["chatgpt-account-id"] = str(tokens["account_id"])
    data = _get(CODEX_USAGE, headers)
    rate = data.get("rate_limit") or {}
    windows = []
    for key, fallback in (("primary_window", "5 hours"), ("secondary_window", "Week")):
        w = rate.get(key) or {}
        if w.get("used_percent") is not None:
            windows.append({"key": key, "label": _label(w.get("limit_window_seconds"), fallback),
                            "pct": round(float(w.get("used_percent") or 0), 1),
                            "resets_at": _epoch(w.get("reset_at"))})
    return {"plan": str(data.get("plan_type") or ""), "windows": windows}


READERS = {"claude": _claude, "codex": _codex}


def limits(user: str, provider: str, refresh: bool = False) -> dict:
    """The windows of one provider's subscription (cached a little)."""
    now = time.time()
    with _lock:
        hit = _cache.get((user, provider))
        if hit and not refresh and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        found = READERS[provider](user)
        out = {"connected": True, "status": "ok", "error": "", "checked_at": int(now), **found}
    except UsageError as exc:
        out = {"connected": True, "status": "error", "error": str(exc), "checked_at": int(now),
               "plan": "", "windows": []}
    except (OSError, ValueError) as exc:  # no sign-in file, or a damaged one
        out = {"connected": True, "status": "error", "checked_at": int(now), "plan": "", "windows": [],
               "error": f"Could not read the sign-in ({exc})."}
    with _lock:
        _cache[(user, provider)] = (now, out)
    return out


# ------------------------------------------------------- tokens Mav's runs spent
def normalize(raw: dict) -> dict:
    """The counters each CLI prints, under four names (Claude and Codex differ)."""
    def n(*keys: str) -> int:
        total = 0
        for k in keys:
            try:
                total += int(raw.get(k) or 0)
            except (TypeError, ValueError):
                continue
        return total
    return {"input": n("input_tokens"), "output": n("output_tokens"),
            "cache_read": n("cache_read_input_tokens", "cached_input_tokens"),
            "cache_write": n("cache_creation_input_tokens")}


def record(user: str, provider: str, raw: dict | None) -> None:
    """Add one run's tokens to the day's total."""
    u = normalize(raw or {})
    if not any(u.values()):
        return
    day = time.strftime("%Y-%m-%d")
    with ar_core.db() as c:
        c.execute(
            "INSERT INTO agent_usage (user_id, provider, day, runs, input, output, cache_read, cache_write) "
            "VALUES (?,?,?,1,?,?,?,?) "
            "ON CONFLICT(user_id, provider, day) DO UPDATE SET runs=runs+1, input=input+excluded.input, "
            "output=output+excluded.output, cache_read=cache_read+excluded.cache_read, "
            "cache_write=cache_write+excluded.cache_write",
            (user, provider, day, u["input"], u["output"], u["cache_read"], u["cache_write"]))


def days(user: str, count: int = DAYS) -> dict:
    """Tokens and runs of the last `count` days (today last), and the totals."""
    today = datetime.now().date()
    start = today - timedelta(days=count - 1)
    found: dict[tuple[str, str], tuple[int, int]] = {}
    with ar_core.db() as c:
        for r in c.execute(
            "SELECT day, provider, input+output+cache_read+cache_write AS tokens, runs FROM agent_usage "
            "WHERE user_id=? AND day>=?", (user, start.isoformat())):
            found[(r["day"], r["provider"])] = (int(r["tokens"] or 0), int(r["runs"] or 0))
    series, totals = [], {p: {"today": 0, "week": 0, "today_runs": 0} for p in ar_core.PROVIDERS}
    for i in range(count):
        d = (start + timedelta(days=i)).isoformat()
        entry: dict = {"day": d}
        for p in ar_core.PROVIDERS:
            tokens, runs = found.get((d, p), (0, 0))
            entry[p] = tokens
            entry[f"{p}_runs"] = runs
            totals[p]["week"] += tokens
            if i == count - 1:
                totals[p]["today"] = tokens
                totals[p]["today_runs"] = runs
        series.append(entry)
    return {"days": series, "totals": totals}


def view(user: str, refresh: bool = False) -> dict:
    """Everything the Limits block shows: each provider's windows and the
    tokens the last days spent."""
    providers: dict[str, dict] = {}
    for p in ar_core.PROVIDERS:
        row = ar_core.row("SELECT status FROM agent_connections WHERE user_id=? AND provider=?", (user, p))
        if not row or row.get("status") != "connected":
            providers[p] = {"connected": False, "status": "not_connected", "windows": [], "error": ""}
            continue
        providers[p] = limits(user, p, refresh)
    return {"providers": providers, **days(user)}
