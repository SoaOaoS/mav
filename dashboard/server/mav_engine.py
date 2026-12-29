"""The opencode engine as a service: its status, restart and pending changes,
connections (MCP), the model provider, helper files, versions and updates.

Part of the web app server (see mav_api.py).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import mav_core
import mav_fs
import mav_routines


def sys_metrics() -> dict:
    out: dict = {}
    try:
        fields = open("/proc/stat").readline().split()[1:]
        vals = [int(x) for x in fields]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        out["_cpu"] = (idle, sum(vals))
    except Exception:
        pass
    try:
        mem = {}
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            mem[k] = int(v.strip().split()[0])
        total = mem.get("MemTotal", 1)
        avail = mem.get("MemAvailable", mem.get("MemFree", 0))
        out["mem_pct"] = round((total - avail) / total * 100)
    except Exception:
        pass
    try:
        u = shutil.disk_usage("/")
        out["disk_pct"] = round(u.used / u.total * 100)
    except Exception:
        pass
    try:
        out["load"] = round(float(open("/proc/loadavg").read().split()[0]), 2)
        out["uptime_s"] = int(float(open("/proc/uptime").read().split()[0]))
    except Exception:
        pass
    return out


_cpu_lock = threading.Lock()


_cpu_prev: tuple | None = None


def cpu_pct() -> int | None:
    global _cpu_prev
    cur = sys_metrics().get("_cpu")
    if not cur:
        return None
    with _cpu_lock:
        prev = _cpu_prev
        _cpu_prev = cur
    if prev is None:
        return None
    idle, total = cur
    pidle, ptotal = prev
    dt, di = total - ptotal, idle - pidle
    if dt <= 0:
        return None
    return round((1 - di / dt) * 100)


# The systemd unit of the engine (installer default: mav-server; older installs
# may use opencode-server). Configurable, with auto-detection as a fallback.
SERVER_UNIT_EXPLICIT = os.environ.get("MAV_SERVER_UNIT", "").strip()


DEFAULT_SERVER_UNITS = ["mav-server", "opencode-server"]


_unit_cache: dict = {}


def server_unit() -> str:
    """Name of the systemd unit running the opencode engine (looked up once:
    each `systemctl cat` is a process, and status pages ask often)."""
    if mav_core.IN_DOCKER:
        return "engine (Docker)"
    if SERVER_UNIT_EXPLICIT:
        return SERVER_UNIT_EXPLICIT
    if "unit" in _unit_cache:
        return _unit_cache["unit"]
    found = None
    for u in DEFAULT_SERVER_UNITS:
        code, _ = mav_core._run(["systemctl", "cat", u], timeout=6)
        if code == 0:
            found = u
            break
    if found:
        _unit_cache["unit"] = found
    return found or DEFAULT_SERVER_UNITS[0]


# The engine's health, shared for a moment: one page load asks for the
# status, the engine and the connections at once.
HEALTH_TTL = 2.0
_health_cache: dict = {"at": 0.0, "data": None}
_health_lock = threading.Lock()


def engine_health(timeout: float = 4) -> dict:
    """GET /global/health ({"healthy", "version"}), {} when it does not answer."""
    now = time.monotonic()
    with _health_lock:
        if _health_cache["data"] is not None and now - _health_cache["at"] < HEALTH_TTL:
            return dict(_health_cache["data"])
    try:
        data = mav_core.http_json(f"{mav_core.OPENCODE_URL}/global/health", timeout=timeout) or {}
    except Exception:  # noqa: BLE001
        data = {}
    if not isinstance(data, dict):
        data = {}
    with _health_lock:
        _health_cache.update(at=time.monotonic(), data=data)
    return dict(data)


def _unit_active(unit: str) -> bool:
    code, out = mav_core._run(["systemctl", "is-active", unit], timeout=6)
    return out.strip() == "active"


def engine_status() -> dict:
    """Live status of the agent engine + the services around it."""
    unit = server_unit()
    active = True if mav_core.IN_DOCKER else _unit_active(unit)
    health = engine_health()
    online = bool(health.get("healthy"))
    # How many agents/MCP the engine currently knows about.
    n_agents = len(valid_agents())
    n_mcp = 0
    try:
        names = _engine_mcp_names()
        n_mcp = len(names)
    except Exception:
        n_mcp = 0
    return {
        "unit": unit,
        "active": active,
        "online": online,
        "version": health.get("version"),
        "agents": n_agents,
        "mcp": n_mcp,
        "model": mav_core.DEFAULT_MODEL or provider_current().get("ref") or "",
        "url": mav_core.OPENCODE_URL,
        "checked": int(time.time()),
        "pending": pending_changes(),
        "mav_version": installed_version(),
        "runtime": mav_core.RUNTIME or "systemd",
    }


def _engine_mcp_names() -> list[str]:
    try:
        data = mav_core.http_json(f"{mav_core.OPENCODE_URL}/mcp", timeout=6)
    except Exception:
        return []
    if isinstance(data, dict):
        return list(data.keys())
    if isinstance(data, list):
        return [d.get("name") for d in data if isinstance(d, dict) and d.get("name")]
    return []


def mcp_status() -> dict:
    """Live connection status per MCP server, straight from the engine."""
    try:
        data = mav_core.http_json(f"{mav_core.OPENCODE_URL}/mcp", timeout=6)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _engine_up() -> bool:
    _health_cache["at"] = 0.0  # this loop wants the engine's answer now
    return bool(engine_health(timeout=3).get("healthy"))


def keep_engine_warm(every_s: float = 5.0, stop: threading.Event | None = None) -> None:
    """Each time the engine (re)starts, have it start its connections and read
    its helpers right away: otherwise the first message after a start waits
    while every MCP server is launched (npx/uvx fetch their package after a
    wake in the cloud). Runs beside the web app; one cheap health check per
    `every_s`."""
    stop = stop or threading.Event()
    was_up = False
    while not stop.is_set():
        up = _engine_up()
        if up and not was_up:
            t0 = time.time()
            mcp = mcp_status()  # the engine connects its MCP servers to answer
            _agents_cache["at"] = 0
            valid_agents()
            print(f"[mav web] engine ready: {len(mcp)} connection(s) started in {time.time() - t0:.1f} s", flush=True)
        was_up = up
        stop.wait(every_s)


def _engine_error(detail: str, code: int) -> str:
    """Human message out of an opencode error body (JSON or plain)."""
    try:
        parsed = json.loads(detail)
        if isinstance(parsed, dict):
            msg = parsed.get("message") or parsed.get("error") or parsed.get("data")
            if isinstance(msg, str) and msg.strip():
                return msg.strip()
            if msg is not None:
                return json.dumps(msg)[:300]
    except Exception:
        pass
    detail = (detail or "").strip()
    return detail[:300] if detail else f"engine returned {code}"


def _extract_oauth_code(raw: str) -> str:
    """Accept a bare code, a full callback URL, or a query string."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if "code=" in raw:
        query = urllib.parse.urlparse(raw).query
        if not query and "?" in raw:
            query = raw.split("?", 1)[1]
        if not query:
            query = raw
        vals = urllib.parse.parse_qs(query)
        if vals.get("code"):
            return vals["code"][0].strip()
    return raw


def mcp_oauth_start(name: str) -> dict:
    """Begin the OAuth flow for a remote MCP server; returns the sign-in URL."""
    try:
        data = mav_core.http_json(
            f"{mav_core.OPENCODE_URL}/mcp/{urllib.parse.quote(name, safe='')}/auth",
            method="POST",
            timeout=20,
        )
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        return {"ok": False, "error": _engine_error(detail, exc.code)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    if not isinstance(data, dict) or not data.get("authorizationUrl"):
        return {"ok": False, "error": "the engine did not return a sign-in URL"}
    return {
        "ok": True,
        "authorizationUrl": data["authorizationUrl"],
        "oauthState": data.get("oauthState", ""),
    }


def mcp_oauth_callback(name: str, code: str) -> dict:
    """Finish the OAuth flow by handing the engine the authorization code."""
    code = _extract_oauth_code(code)
    if not code:
        return {"ok": False, "error": "paste the code you received"}
    try:
        data = mav_core.http_json(
            f"{mav_core.OPENCODE_URL}/mcp/{urllib.parse.quote(name, safe='')}/auth/callback",
            method="POST",
            body={"code": code},
            timeout=30,
        )
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        return {"ok": False, "error": _engine_error(detail, exc.code)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "status": data}


def mcp_oauth_remove(name: str) -> dict:
    """Forget the stored OAuth credentials of an MCP server."""
    try:
        mav_core.http_json(
            f"{mav_core.OPENCODE_URL}/mcp/{urllib.parse.quote(name, safe='')}/auth",
            method="DELETE",
            timeout=15,
        )
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        return {"ok": False, "error": _engine_error(detail, exc.code)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


SECRET_HINTS = ("token", "key", "secret", "password", "authorization", "auth", "uri", "connection")
MASK = "••••••••"
# A path segment that looks like a credential: long, and mixing letters and digits.
_URL_SECRET = re.compile(r"(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{20,}")


def _mask_url(url: str) -> str:
    """An address that carries a credential (Zapier, Make, n8n, an API key in
    the query, a password before the host) shows as its host only."""
    u = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(u.query)
    if (u.password or any(any(h in k.lower() for h in SECRET_HINTS) for k, _ in query)
            or any(_URL_SECRET.fullmatch(s) for s in u.path.split("/"))):
        return f"{u.scheme}://{u.hostname or ''}/{MASK}"
    return url


def _mask_secrets(obj):
    """Recursively mask values whose key looks like a secret, for display."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, str) and any(h in k.lower() for h in SECRET_HINTS):
                out[k] = MASK if v else ""
            elif k == "url" and isinstance(v, str):
                out[k] = _mask_url(v)
            else:
                out[k] = _mask_secrets(v)
        return out
    if isinstance(obj, list):
        return [_mask_secrets(x) for x in obj]
    return obj


def _merge_secrets(new_obj, old_obj):
    """Keep the old secret when the client sent the masked placeholder back."""
    if isinstance(new_obj, dict) and isinstance(old_obj, dict):
        out = {}
        for k, v in new_obj.items():
            prev = old_obj.get(k)
            if isinstance(v, str) and isinstance(prev, str) and (
                v == MASK or (k == "url" and v != prev and v == _mask_url(prev))
            ):
                out[k] = prev
            else:
                out[k] = _merge_secrets(v, old_obj.get(k))
        return out
    if isinstance(new_obj, list) and isinstance(old_obj, list):
        return [
            _merge_secrets(v, old_obj[i] if i < len(old_obj) else None)
            for i, v in enumerate(new_obj)
        ]
    return new_obj


def read_agents() -> dict:
    p = mav_core.agents_path()
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "path": str(p), "text": ""}
    return {"path": str(p), "text": text, "exists": p.is_file()}


def write_agents(text: str) -> dict:
    p = mav_core.agents_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        # Back up the previous version (keep a couple of them).
        if p.is_file():
            try:
                bak = p.with_suffix(".md.bak")
                bak.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
                mav_core._chown_user(bak)
            except Exception:
                pass
        p.write_text(text, encoding="utf-8")
        mav_core._chown_user(p)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    mark_pending("Custom instructions")
    try:
        import mav_agents  # noqa: PLC0415
        mav_agents.sync_agents_base()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "path": str(p)}


def read_mcp() -> dict:
    """MCP servers from the opencode config, secrets masked."""
    p = mav_core._opencode_config_path()
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "path": str(p), "mcp": {}}
    return {"path": str(p), "mcp": _mask_secrets(cfg.get("mcp", {}) or {})}


def _normalize_mcp_entry(name: str, entry: dict) -> tuple[dict, str | None]:
    """Return (normalized_entry, error). Accepts opencode's schema and coerces
    the common shapes people paste from other MCP clients.

    opencode requires: type local + command [] , or type remote + url, and it
    rejects anything else (breaking startup with 'Missing key mcp.<name>.enabled').
    """
    if not isinstance(entry, dict):
        return entry, f"{name}: must be an object"
    e = dict(entry)

    # A bare { "enabled": bool } is a valid opencode entry (disable a remote default).
    if set(e.keys()) == {"enabled"}:
        return e, None

    # Coerce common aliases.
    if "env" in e and "environment" not in e:
        e["environment"] = e.pop("env")
    t = str(e.get("type", "")).lower()
    if t in ("stdio", "subprocess", "process"):
        e["type"] = "local"
    elif t in ("http", "sse", "streamable-http"):
        e["type"] = "remote"

    # command string + args []  ->  command [string, *args]
    if isinstance(e.get("command"), str):
        args = e.pop("args", None)
        cmd = [e["command"]]
        if isinstance(args, list):
            cmd += [str(a) for a in args]
        elif args is not None:
            cmd.append(str(args))
        e["command"] = cmd

    t = e.get("type")
    if t == "local":
        if not isinstance(e.get("command"), list) or not e["command"]:
            return e, (
                f"{name}: a local server needs \"command\" as an array of strings "
                '(e.g. "command": ["npx", "-y", "pkg"]), not a string with "args".'
            )
    elif t == "remote":
        if not isinstance(e.get("url"), str) or not e["url"]:
            return e, f'{name}: a remote server needs a "url".'
    else:
        return e, (
            f'{name}: needs "type": "local" (with "command") or "type": "remote" '
            '(with "url"), or be just {"enabled": true|false}.'
        )

    # opencode versions expect `enabled` on configured servers; default it on.
    e.setdefault("enabled", True)
    # Keep only keys opencode understands.
    allowed = {
        "type", "command", "cwd", "environment", "enabled", "timeout",
        "url", "headers", "oauth",
    }
    e = {k: v for k, v in e.items() if k in allowed}
    return e, None


def _validate_mcp(mcp: dict) -> tuple[dict, list[str]]:
    """Normalize every entry; return (clean_mcp, errors)."""
    clean: dict = {}
    errors: list[str] = []
    for name, entry in (mcp or {}).items():
        if not isinstance(name, str) or not name.strip():
            errors.append("MCP server name must be a non-empty string.")
            continue
        norm, err = _normalize_mcp_entry(name, entry)
        if err:
            errors.append(err)
        clean[name] = norm
    return clean, errors


def write_mcp(mcp: dict) -> dict:
    with mav_fs.locked(mav_core._opencode_config_path()):
        return _write_mcp_unlocked(mcp)


def _write_mcp_unlocked(mcp: dict) -> dict:
    """Replace the `mcp` key in opencode.json, preserving other settings.

    Validates and normalizes entries first: an invalid MCP config would make
    opencode refuse to start, so we refuse to save it and explain why."""
    p = mav_core._opencode_config_path()
    if not isinstance(mcp, dict):
        return {"ok": False, "error": "mcp must be an object"}
    clean, errors = _validate_mcp(mcp)
    if errors:
        return {"ok": False, "error": "Invalid MCP config:\n- " + "\n- ".join(errors)}
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception:
        cfg = {}
    old = cfg.get("mcp", {}) or {}
    # Normalize the existing entries too, so the merge stays consistent.
    old_clean, _ = _validate_mcp(old)
    cfg["mcp"] = _merge_secrets(clean, old_clean)
    try:
        write_engine_config(cfg, p)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    mark_pending("Connections")
    return {"ok": True, "path": str(p)}


# Code and commands: the "code" connection (dashboard/tools/mav_code.py),
# turned on by the owner in Settings → General.
CODE_TOOL = Path(__file__).resolve().parents[1] / "tools" / "mav_code.py"


def write_engine_config(cfg: dict, path: Path | None = None) -> None:
    """Replace opencode.json in one step (it may hold connection secrets:
    owner-only), then give it back to the install user."""
    p = path or mav_core._opencode_config_path()
    mav_fs.atomic_write(p, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    mav_core._chown_user(p)


def _raw_mcp() -> dict:
    p = mav_core._opencode_config_path()
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception:  # noqa: BLE001
        cfg = {}
    return dict(cfg.get("mcp", {}) or {})


# The assistant's memory tools (dashboard/tools/mav_memory.py): always there,
# set up by the web app itself. They call back into the web app, which knows
# whose conversation asks; a token keeps everyone else out.
MEMORY_TOOL = Path(__file__).resolve().parents[1] / "tools" / "mav_memory.py"
GIT_TOOL = Path(__file__).resolve().parents[1] / "tools" / "mav_git.py"


def agent_token() -> str:
    """The secret the memory tools present to the web app (made once)."""
    p = mav_core.BOT_DIR / "agent.token"
    try:
        tok = p.read_text(encoding="utf-8").strip()
        if len(tok) >= 32:
            return tok
    except OSError:
        pass
    import secrets  # noqa: PLC0415

    tok = secrets.token_urlsafe(32)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tok, encoding="utf-8")
    p.chmod(0o600)
    mav_core._chown_user(p)
    return tok


def ensure_memory_tool() -> bool:
    """Write (or fix) the "memory" connection. True if the engine's config
    changed, so the engine must restart to take it up."""
    api = os.environ.get("MAV_AGENT_API_URL") or f"http://127.0.0.1:{mav_core.PORT}"
    want = {
        "type": "local",
        "command": [sys.executable, str(MEMORY_TOOL)],
        "environment": {"MAV_AGENT_API_URL": api, "MAV_AGENT_TOKEN": agent_token()},
        "enabled": True,
    }
    mcp = _raw_mcp()
    if mcp.get("memory") == want:
        return False
    ok = bool(add_mcp_entry("memory", want).get("ok"))
    # Mav's own part, restarted for at once by the caller: not a change the
    # person has to apply.
    _pending.pop("Connections", None)
    return ok


def ensure_git_tool() -> bool:
    """Write (or fix) the "mav_git" connection: Mav's own GitHub/GitLab tools,
    using the same accounts as the coding agents, through the web app. Only
    where the agent runner is set up: it keeps those accounts, and tools that
    cannot work would weigh on every message. True if the config changed."""
    import mav_agents  # noqa: PLC0415

    ready = mav_agents.occli is not None and mav_agents.occli.configured()

    def ours(entry) -> bool:
        return isinstance(entry, dict) and any(str(c).endswith(GIT_TOOL.name) for c in entry.get("command") or [])

    # It was first called "git", the name of the catalog's "Git repository".
    p = mav_core._opencode_config_path()
    dropped = False
    with mav_fs.locked(p):
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        mcp = cfg.get("mcp") or {}
        for name in ("git",) if ready else ("git", "mav_git"):
            if ours(mcp.get(name)):
                del mcp[name]
                dropped = True
        if dropped:
            write_engine_config(cfg, p)
    if not ready:
        return dropped
    api = os.environ.get("MAV_AGENT_API_URL") or f"http://127.0.0.1:{mav_core.PORT}"
    want = {
        "type": "local",
        "command": [sys.executable, str(GIT_TOOL)],
        "environment": {"MAV_AGENT_API_URL": api, "MAV_AGENT_TOKEN": agent_token()},
        "enabled": True,
    }
    mcp = _raw_mcp()
    if mcp.get("mav_git") == want:
        return dropped
    ok = bool(add_mcp_entry("mav_git", want).get("ok"))
    _pending.pop("Connections", None)
    return ok or dropped


# opencode is a coding agent first: out of the box it offers coding helpers
# (build, plan, general, explore) that Mav never uses — they lengthen every
# prompt (the `task` tool lists each helper) and the assistant could hand a
# question to the codebase explorer. With Mav's assistant installed, it is
# the engine's default and those are switched off. A setting the person
# wrote themselves (even `"disable": false`) is kept.
CODING_AGENTS = ("build", "plan", "general", "explore")
ENGINE_DEFAULTS = {"share": "disabled", "autoupdate": False}


def _engine_defaults(cfg: dict, has_assistant: bool) -> bool:
    """Apply Mav's engine defaults to `cfg` in place. True if it changed."""
    changed = False
    for key, value in ENGINE_DEFAULTS.items():
        if key not in cfg:
            cfg[key] = value
            changed = True
    marks = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
    if has_assistant:
        if "default_agent" not in cfg:
            cfg["default_agent"] = mav_core.DEFAULT_AGENT
            changed = True
        for name in CODING_AGENTS:
            entry = marks.setdefault(name, {})
            if isinstance(entry, dict) and "disable" not in entry:
                entry["disable"] = True
                changed = True
        if marks:
            cfg["agent"] = marks
    elif cfg.get("default_agent") == mav_core.DEFAULT_AGENT:
        # The assistant is gone (deleted in Settings → Helpers): a default
        # that names it would make the engine refuse every message, and with
        # the coding helpers off there would be no helper left.
        cfg.pop("default_agent")
        for name in CODING_AGENTS:
            entry = marks.get(name)
            if isinstance(entry, dict) and entry.get("disable") is True:
                entry.pop("disable")
                if not entry:
                    marks.pop(name)
        if not marks:
            cfg.pop("agent", None)
        changed = True
    return changed


def ensure_engine_defaults() -> bool:
    with mav_fs.locked(mav_core._opencode_config_path()):
        return _ensure_engine_defaults_unlocked()


def _ensure_engine_defaults_unlocked() -> bool:
    """Bring opencode.json to Mav's engine defaults. True if it changed (the
    engine must restart to take it up)."""
    p = mav_core._opencode_config_path()
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception:  # noqa: BLE001
        return False  # never rewrite a file we could not read
    if not isinstance(cfg, dict):
        return False
    has_assistant = (agents_dir() / f"{mav_core.DEFAULT_AGENT}.md").is_file()
    if not _engine_defaults(cfg, has_assistant):
        return False
    cfg.setdefault("$schema", "https://opencode.ai/config.json")
    write_engine_config(cfg, p)
    return True


# Web search built into the engine: opencode's websearch tool, through Exa's
# public endpoint (no key, no account). Off by default: the searches leave
# your machine for a third party. With it off, the helpers still read pages
# (webfetch) and any search connection from the catalog still works.
WEBSEARCH_ENV = "OPENCODE_ENABLE_EXA"


def websearch_state() -> dict:
    env = mav_core.mav_provider.read_env(mav_core.ENV_SERVER)
    return {"enabled": env.get(WEBSEARCH_ENV, "").lower() in ("1", "true", "yes"),
            "provider": "Exa", "env": WEBSEARCH_ENV}


def websearch_set(enabled: bool) -> dict:
    """Turn the built-in web search on or off; the engine restarts to take it."""
    try:
        mav_core.mav_provider.set_env(mav_core.ENV_SERVER, {WEBSEARCH_ENV: "1" if enabled else None})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    restart = restart_engine()
    return {"ok": True, **websearch_state(), "restarting": bool(restart.get("ok"))}


_models_cache: dict = {"at": 0.0, "data": None}


def fallback_set(payload: dict) -> dict:
    """The model that takes over when the main one fails or the budget is
    used up. `ollama_url` adds a local Ollama provider for it (next to the
    main one, which does not change) and restarts the engine."""
    if mav_core.USAGE is None:
        return {"ok": False, "error": "Usage tracking is not available."}
    ref = str(payload.get("model") or "").strip()
    url = str(payload.get("ollama_url") or "").strip().rstrip("/")
    if ref and "/" not in ref:
        ref = f"ollama/{ref}" if url else ref
    if url:
        if not re.match(r"^https?://[^\s/]+(/.*)?$", url):
            return {"ok": False, "error": "The Ollama address looks like http://localhost:11434/v1."}
        if not url.endswith("/v1"):
            url += "/v1"
        model = ref.split("/", 1)[1] if "/" in ref else ""
        if not model:
            return {"ok": False, "error": "Name the local model (for example llama3.1)."}
        path = mav_core._opencode_config_path()
        with mav_fs.locked(path):
            cfg = mav_core.read_json(path, {}) or {}
            blocks = cfg.setdefault("provider", {})
            blk = blocks.get("ollama") if isinstance(blocks.get("ollama"), dict) else {}
            models = dict(blk.get("models") or {})
            models.setdefault(model, {"name": model})
            blocks["ollama"] = {**blk, "npm": blk.get("npm") or "@ai-sdk/openai-compatible",
                                "name": blk.get("name") or "Ollama (local)",
                                "options": {**(blk.get("options") or {}), "baseURL": url}, "models": models}
            write_engine_config(cfg, path)
        ref = f"ollama/{model}"
        mark_pending("Fallback model")
    try:
        mav_core.USAGE.set_fallback_model(ref)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    _models_cache["at"] = 0.0
    return {"ok": True, "fallback_model": ref, "restart": bool(url)}


def model_choices(force: bool = False) -> dict:
    """The models a chat can use: those of the provider the owner set up
    (and of the background model's, if another), as the engine knows them."""
    now = time.time()
    if not force and _models_cache["data"] and now - _models_cache["at"] < 300:
        return _models_cache["data"]
    cur = provider_current()
    wanted = {cur.get("provider")} - {""}
    if mav_core.USAGE is not None:
        try:
            small = mav_core.USAGE.small_model() or ""
            if "/" in small:
                wanted.add(small.split("/", 1)[0])
        except Exception:  # noqa: BLE001
            pass
    models: list[dict] = []
    try:
        data = mav_core.http_json(f"{mav_core.OPENCODE_URL}/config/providers", timeout=10) or {}
        for prov in data.get("providers", []) if isinstance(data, dict) else []:
            pid = prov.get("id")
            if pid not in wanted:
                continue
            for mid, m in (prov.get("models") or {}).items():
                models.append({"ref": f"{pid}/{mid}", "name": (m or {}).get("name") or mid,
                               "provider": prov.get("name") or pid})
    except Exception:  # noqa: BLE001
        pass
    ref = mav_core.DEFAULT_MODEL or cur.get("ref") or ""
    if ref and all(m["ref"] != ref for m in models):
        models.insert(0, {"ref": ref, "name": ref.split("/", 1)[-1], "provider": cur.get("provider") or ""})
    models.sort(key=lambda m: (m["ref"] != ref, m["provider"], m["name"].lower()))
    out = {"default": ref, "models": models[:300]}
    if models:
        _models_cache.update(at=now, data=out)
    return out


def metrics_text() -> str:
    """Prometheus text format, for the owner's own monitoring."""
    st = get_status()
    import mav_stream  # noqa: PLC0415

    running = sum(1 for r in mav_stream.runs_view() if r["status"] == "running")
    lines = []

    def g(name: str, value, help_: str) -> None:
        if value is None:
            return
        lines.append(f"# HELP mav_{name} {help_}")
        lines.append(f"# TYPE mav_{name} gauge")
        lines.append(f"mav_{name} {float(value):g}")

    g("engine_up", 1 if st.get("agent_online") else 0, "The agent engine answers.")
    g("postgres_up", 1 if st.get("postgres") else 0, "The memory database answers.")
    g("answers_running", running, "Answers being written right now.")
    g("routines_active", st.get("jobs_active"), "Routines switched on.")
    g("routines_total", st.get("jobs_total"), "Routines.")
    g("facts", st.get("facts"), "Facts Mav remembers.")
    g("watch_items", st.get("watch_items"), "Things Mav keeps an eye on.")
    g("cpu_percent", st.get("cpu"), "CPU use of the machine.")
    g("memory_percent", st.get("mem_pct"), "Memory use of the machine.")
    g("disk_percent", st.get("disk_pct"), "Disk use of the machine.")
    g("pending_changes", len(st.get("pending") or []), "Changes waiting for a restart.")
    import mav_agents  # noqa: PLC0415

    runs = mav_agents.stats()
    g("agent_runs_total", runs.get("total"), "Runs of the coding agents (Claude Code, Codex) kept in the history.")
    g("agent_runs_running", runs.get("running"), "Runs of the coding agents going on now.")
    g("agent_runs_failed", runs.get("failed"), "Runs of the coding agents that failed.")
    g("agent_run_average_seconds", runs.get("average_s"), "How long a run of a coding agent takes, on average.")
    if mav_core.USAGE is not None:
        try:
            g("cost_month_usd", mav_core.USAGE.month_cost(), "What the model cost this month (USD).")
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(lines) + "\n"


def code_state() -> dict:
    entry = _raw_mcp().get("code") or {}
    return {
        "enabled": bool(entry) and entry.get("enabled", True) is not False,
        "where": "this machine",
        "dir": os.environ.get("MAV_CODE_DIR", str(Path.home() / "workspace" / "code")),
    }


def code_set(enabled: bool) -> dict:
    with mav_fs.locked(mav_core._opencode_config_path()):
        return _code_set_unlocked(enabled)


def _code_set_unlocked(enabled: bool) -> dict:
    """Turn Mav's code tools on or off, then restart the engine so the
    assistant gets (or loses) them."""
    mcp = _raw_mcp()
    if enabled:
        mcp["code"] = {"type": "local", "command": [sys.executable, str(CODE_TOOL)], "enabled": True}
    else:
        mcp.pop("code", None)
    res = write_mcp(mcp)
    if not res.get("ok"):
        return res
    restart = restart_engine()
    return {"ok": True, **code_state(), "restarting": bool(restart.get("ok"))}


def restart_engine() -> dict:
    """Restart the engine without blocking: issue the restart and return
    immediately. The caller polls /api/config/engine until it is back.

    `systemctl` alone can take minutes because the bot holds a long-lived SSE
    connection, so the graceful stop waits. `--no-block` returns at once."""
    if mav_core.IN_DOCKER:
        try:
            mav_core.RESTART_FLAG.parent.mkdir(parents=True, exist_ok=True)
            mav_core.RESTART_FLAG.write_text(str(time.time()))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc), "unit": server_unit()}
        _agents_cache["at"] = 0.0
        _health_cache["at"] = 0.0
        _pending.clear()
        return {"ok": True, "restarting": True, "unit": server_unit()}
    unit = server_unit()
    code, out = mav_core._run(["systemctl", "restart", "--no-block", unit], timeout=15)
    if code != 0:
        return {"ok": False, "error": out.strip(), "unit": unit}
    # The worker follows the engine's event stream and reads the model from
    # its env: restart it too so it picks up the new configuration.
    mav_core._run(["systemctl", "restart", "--no-block", mav_core.WORKER_UNIT], timeout=15)
    _agents_cache["at"] = 0.0
    _health_cache["at"] = 0.0
    _pending.clear()
    return {"ok": True, "restarting": True, "unit": unit}


_pending: dict = {}  # label -> time of the change


def mark_pending(label: str) -> None:
    _pending[label] = time.time()


def engine_started_at() -> float | None:
    """Unix time the engine service last (re)started, or None."""
    if mav_core.IN_DOCKER:
        try:
            return float(mav_core.ENGINE_STARTED.read_text().strip())
        except Exception:  # noqa: BLE001
            return None
    code, out = mav_core._run(
        ["systemctl", "show", server_unit(), "-p", "ActiveEnterTimestampMonotonic", "--value"], timeout=6
    )
    try:
        mono = int(out.strip() or 0)
        if code != 0 or mono <= 0:
            return None
        btime = next(int(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        return btime + mono / 1e6
    except Exception:  # noqa: BLE001
        return None


def _config_files() -> dict:
    files = {
        "Connections or model": mav_core._opencode_config_path(),
        "Custom instructions": mav_core.agents_path(),
        "API keys": mav_core.ENV_SERVER,
    }
    d = agents_dir()
    try:
        newest = max([d] + list(d.glob("*.md")), key=lambda p: p.stat().st_mtime)
        files["Helpers"] = newest
    except Exception:  # noqa: BLE001
        pass
    return files


def pending_changes() -> list[str]:
    started = engine_started_at()
    labels = set()
    if started:
        for label, path in _config_files().items():
            try:
                if Path(path).stat().st_mtime > started + 2:
                    labels.add(label)
            except Exception:  # noqa: BLE001
                continue
        labels |= {k for k, t in _pending.items() if t > started}
    else:
        labels |= set(_pending)
    # Precise labels from the web app win over the generic file one.
    if labels & {"Connections", "Model"}:
        labels.discard("Connections or model")
    return sorted(labels)


_release_cache: dict = {"at": 0.0, "data": None}


def installed_version() -> str:
    try:
        return mav_core.VERSION_FILE.read_text().strip().splitlines()[0] or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _semver(v: str) -> tuple | None:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def latest_release(force: bool = False) -> dict | None:
    """Latest GitHub release (cached 6 h; 30 min after a failure)."""
    now = time.time()
    ttl = 6 * 3600 if _release_cache["data"] else 1800
    if not force and now - _release_cache["at"] < ttl:
        return _release_cache["data"]
    data = None
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{mav_core.MAV_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "mav"},
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            rel = json.loads(r.read().decode("utf-8", "replace"))
        data = {
            "tag": rel.get("tag_name", ""),
            "url": rel.get("html_url", ""),
            "notes": (rel.get("body") or "")[:4000],
            "published": rel.get("published_at", ""),
        }
    except Exception:  # noqa: BLE001
        data = None
    _release_cache.update(at=now, data=data)
    return data


def version_info(force: bool = False) -> dict:
    cur = installed_version()
    rel = latest_release(force)
    latest = (rel or {}).get("tag", "")
    a, b = _semver(latest), _semver(cur)
    # Installs that are not on a release (a branch, a clone) can always move
    # to the latest release.
    available = bool(a and (b is None or a > b)) and cur != latest
    return {
        "installed": cur,
        "latest": latest,
        "update_available": available,
        "release_url": (rel or {}).get("url", ""),
        "notes": (rel or {}).get("notes", "") if available else "",
        "updating": update_running(),
        "runtime": mav_core.RUNTIME or "systemd",
    }


def update_running() -> bool:
    if mav_core.IN_DOCKER:
        return False
    code, out = mav_core._run(["systemctl", "is-active", "mav-update"], timeout=6)
    return out.strip() in ("active", "activating")


def start_update() -> dict:
    """Run `mav update` outside the web app's own service: the update restarts
    the web app, and must survive that."""
    if mav_core.IN_DOCKER:
        return {"ok": False, "docker": True, "error": mav_core.DOCKER_UPDATE_HINT}
    if update_running():
        return {"ok": True, "already": True}
    if not Path(mav_core.MAV_CLI).exists():
        return {"ok": False, "error": "The mav command is not installed — run: sudo mav update"}
    code, out = mav_core._run(
        ["systemd-run", "--unit=mav-update", "--collect", "--quiet",
         "--description=Mav update", mav_core.MAV_CLI, "update", "--yes"],
        timeout=15,
    )
    if code != 0:
        return {"ok": False, "error": out.strip() or "could not start the update"}
    return {"ok": True}


def update_status() -> dict:
    lines = []
    try:
        with open(mav_core.INSTALL_LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 6000))
            raw = f.read().decode("utf-8", "replace").splitlines()
        lines = [l for l in raw if l.startswith("===")][-6:]
    except Exception:  # noqa: BLE001
        pass
    return {
        "running": update_running(),
        "installed": installed_version(),
        "steps": [l.split(" — ", 1)[-1] for l in lines],
    }


def _install_home() -> Path:
    return Path(os.environ.get("MAV_USER_HOME") or Path.home())


def find_runtime(name: str) -> str:
    """Absolute path of npx / uvx as the engine will need it (the engine's
    service has a minimal PATH, so ~/.local/bin is resolved here)."""
    home = _install_home()
    for d in [*os.environ.get("PATH", "").split(":"), str(home / ".local/bin"),
              str(home / ".cargo/bin"), "/usr/local/bin", "/usr/bin"]:
        p = Path(d) / name
        if d and p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return ""


def mcp_catalog() -> dict:
    try:
        cat = json.loads(mav_core.CATALOG_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cat = {"items": []}
    installed = set((read_mcp().get("mcp") or {}).keys())
    runtimes = {r: bool(find_runtime(r)) for r in ("npx", "uvx")}
    for it in cat.get("items", []):
        it["installed"] = it["id"] in installed
        rt = it.get("runtime")
        it["ready"] = not rt or runtimes.get(rt, False)
    return {"items": cat.get("items", []), "categories": cat.get("categories", []), "runtimes": runtimes}


def _fill(value, values: dict):
    if isinstance(value, str):
        return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values.get(m.group(1), "")), value)
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    return value


def install_from_catalog(item_id: str, values: dict) -> dict:
    item = next((i for i in mcp_catalog()["items"] if i["id"] == item_id), None)
    if not item:
        return {"ok": False, "error": "Unknown connection."}
    values = {k: str(v).strip() for k, v in (values or {}).items()}
    for inp in item.get("inputs", []):
        if inp.get("required") and not values.get(inp["key"]):
            return {"ok": False, "error": f"{inp['label']} is required."}
    if "base_url" in values:
        values["base_url"] = values["base_url"].rstrip("/")
    entry: dict = {"type": item["type"], "enabled": True}
    if item["type"] == "local":
        cmd = _fill(item["command"], values)
        rt = item.get("runtime")
        if rt:
            path = find_runtime(rt)
            if not path:
                hint = {"npx": "sudo apt install nodejs npm",
                        "uvx": "curl -LsSf https://astral.sh/uv/install.sh | sh"}.get(rt, "")
                return {"ok": False, "error": f"This connection needs {rt}, which is not installed. Install it with: {hint}"}
            cmd[0] = path
        entry["command"] = cmd
        if item.get("environment"):
            entry["environment"] = _fill(item["environment"], values)
    else:
        entry["url"] = _fill(item["url"], values)
        if item.get("headers"):
            entry["headers"] = _fill(item["headers"], values)
    return add_mcp_entry(item_id, entry)


def add_mcp_entry(name: str, entry: dict) -> dict:
    with mav_fs.locked(mav_core._opencode_config_path()):
        return _add_mcp_entry_unlocked(name, entry)


def _add_mcp_entry_unlocked(name: str, entry: dict) -> dict:
    """Add or replace one MCP server, keeping the others untouched."""
    p = mav_core._opencode_config_path()
    norm, err = _normalize_mcp_entry(name, entry)
    if err:
        return {"ok": False, "error": err}
    try:
        cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except Exception:  # noqa: BLE001
        cfg = {}
    cfg.setdefault("mcp", {})[name] = norm
    try:
        write_engine_config(cfg, p)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    mark_pending("Connections")
    return {"ok": True, "name": name}


def provider_current() -> dict:
    try:
        return mav_core.mav_provider.current(mav_core._config_dir(), mav_core.ENV_SERVER)
    except Exception as exc:  # noqa: BLE001
        return {"configured": bool(mav_core.DEFAULT_MODEL), "ref": mav_core.DEFAULT_MODEL, "error": str(exc)}


def provider_snapshot() -> dict:
    cur = provider_current()
    presets = [
        {"id": k, **{x: v[x] for x in ("label", "hint", "native", "base", "key", "model")}}
        for k, v in mav_core.mav_provider.PRESETS.items()
    ]
    return {"current": cur, "presets": presets, "model": mav_core.DEFAULT_MODEL}


def _stored_key(pid: str) -> str:
    return mav_core.mav_provider.read_env(mav_core.ENV_SERVER).get(mav_core.mav_provider.env_name_for(pid), "")


def provider_test(payload: dict) -> dict:
    pid = (payload.get("provider") or "").strip()
    key = payload.get("api_key") or ""
    if not key:
        key = _stored_key(pid)  # test with the saved key when left blank
    return mav_core.mav_provider.list_models(pid, payload.get("base_url") or "", key)


def provider_save(payload: dict) -> dict:
    pid = (payload.get("provider") or "").strip().lower()
    if pid == "custom":
        pid = (payload.get("custom_id") or "").strip().lower()
    key = payload.get("api_key")
    key = key if isinstance(key, str) and key.strip() else None  # blank = keep
    res = mav_core.mav_provider.apply(
        mav_core._config_dir(), mav_core.ENV_SERVER, pid, payload.get("model") or "",
        base_url=(payload.get("base_url") or "").strip(),
        api_key=key.strip() if key else None,
        env_files=mav_core.ENV_FILES,
        name=(payload.get("name") or "").strip(),
    )
    if not res.get("ok"):
        return res
    mav_core.DEFAULT_MODEL = res["ref"]
    mav_core._chown_user(mav_core._opencode_config_path())
    if payload.get("restart", True):
        res["restart"] = restart_engine()
    else:
        mark_pending("Model")
    return res


def config_snapshot() -> dict:
    """Everything the settings screen shows at once."""
    cfg = mav_core._opencode_config_path()
    return {
        "agents": read_agents(),
        "mcp": read_mcp(),
        "engine": engine_status(),
        "config_path": str(cfg),
        "model": mav_core.DEFAULT_MODEL,
        "url": mav_core.OPENCODE_URL,
    }


def agents_dir() -> Path:
    env = os.environ.get("MAV_AGENTS_DIR")
    if env:
        return Path(env)
    return mav_core._config_dir() / "agent"


AGENT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


def _parse_frontmatter(text: str) -> dict:
    """Tiny YAML frontmatter reader (description/mode/model/… scalar keys)."""
    meta = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    for line in text[3:end].strip().splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
    return meta


def list_agent_files() -> dict:
    d = agents_dir()
    out = []
    try:
        files = sorted(d.glob("*.md"))
    except Exception:
        files = []
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except Exception:
            continue
        meta = _parse_frontmatter(text)
        out.append({
            "name": f.stem,
            "description": meta.get("description", ""),
            "mode": meta.get("mode", "subagent"),
            "model": meta.get("model", ""),
            "bytes": len(text),
        })
    return {"dir": str(d), "agents": out}


def read_agent_file(name: str) -> dict:
    if not AGENT_NAME_RE.match(name or ""):
        return {"error": "invalid name", "name": name, "text": ""}
    p = agents_dir() / f"{name}.md"
    try:
        return {"name": name, "path": str(p), "text": p.read_text(encoding="utf-8"), "exists": p.is_file()}
    except FileNotFoundError:
        return {"name": name, "path": str(p), "text": "", "exists": False}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "name": name, "text": ""}


def write_agent_file(name: str, text: str) -> dict:
    if not AGENT_NAME_RE.match(name or ""):
        return {"ok": False, "error": "invalid agent name (a-z, 0-9, - _)"}
    if not isinstance(text, str):
        return {"ok": False, "error": "text required"}
    d = agents_dir()
    try:
        p = mav_core.inside(d, f"{name}.md")
        d.mkdir(parents=True, exist_ok=True)
        if p.is_file():
            try:
                bak = p.with_suffix(".md.bak")
                bak.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
                mav_core._chown_user(bak)
            except Exception:
                pass
        p.write_text(text, encoding="utf-8")
        mav_core._chown_user(p)
        mav_core._chown_user(d)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    _agents_cache["at"] = 0.0
    _defaults_quietly()
    mark_pending("Helpers")
    return {"ok": True, "name": name, "path": str(p)}


def delete_agent_file(name: str) -> dict:
    if not AGENT_NAME_RE.match(name or ""):
        return {"ok": False, "error": "invalid name"}
    try:
        p = mav_core.inside(agents_dir(), f"{name}.md")
        if p.is_file():
            p.unlink()
        _agents_cache["at"] = 0.0
        _defaults_quietly()
        mark_pending("Helpers")
        return {"ok": True, "name": name}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _defaults_quietly() -> None:
    try:
        ensure_engine_defaults()
    except Exception:  # noqa: BLE001
        pass


AGENT_TEMPLATE = """---
description: Short description of what this agent does
mode: subagent
---

You are <role>. <What you do and how.>

Rules:
- <rule>
- <rule>
"""


def get_status() -> dict:
    m = sys_metrics()
    health = engine_health()

    pg = False
    n_watch = n_conv = n_facts = 0
    who, args = mav_core.mine()  # each person counts their own
    try:  # one round trip for the three counts
        row = mav_core.pg_query(
            f"select (select count(*) from watch_items where {who}) w, "
            f"(select count(*) from conversations where {who}) c, "
            f"(select count(*) from facts where {who}) f", args * 3)[0]
        n_watch, n_conv, n_facts = row["w"], row["c"], row["f"]
        pg = True
    except Exception:
        pass

    jobs = mav_routines.my_jobs()
    prov = provider_current()
    return {
        "mode": "live",
        "model": mav_core.DEFAULT_MODEL or prov.get("ref") or "",
        "provider_configured": bool(prov.get("configured")),
        "memory_backend": "postgres" if pg else "file",
        "pending": pending_changes(),
        "mav_version": installed_version(),
        "agent_online": bool(health and health.get("healthy")),
        "version": (health or {}).get("version"),
        "cpu": cpu_pct() or m.get("load", 0),
        "mem_pct": m.get("mem_pct"),
        "disk_pct": m.get("disk_pct"),
        "load": m.get("load"),
        "uptime_s": m.get("uptime_s"),
        "postgres": pg,
        "jobs_active": sum(1 for j in jobs if j.get("enabled", True)),
        "jobs_total": len(jobs),
        "conversations": n_conv,
        "facts": n_facts,
        "watch_items": n_watch,
    }


def get_connections() -> list[dict]:
    conns = []
    ok = bool(engine_health().get("healthy"))
    conns.append({"name": "Agent engine", "state": "ok" if ok else "off", "label": "online" if ok else "offline"})
    try:
        mav_core.pg_query("select 1")
        conns.append({"name": "Memory (Postgres)", "state": "ok", "label": "connected"})
    except Exception:
        conns.append({"name": "Memory (Postgres)", "state": "off", "label": "offline"})
    worker = _unit_active(mav_core.WORKER_UNIT)
    conns.append({"name": "Worker", "state": "ok" if worker else "warn", "label": "running" if worker else "stopped"})
    return conns


def get_agents() -> dict:
    """Helpers offered in the chat picker: the engine's, then Claude Code and
    Codex when this person is signed in to them (mav_agents)."""
    import mav_agents  # noqa: PLC0415

    res = _engine_helpers()
    more = {n: d for n, d in mav_agents.helpers().items() if n not in res["agents"]}
    return {**res, "agents": [*res["agents"], *more], "details": {**res["details"], **more}}


def _engine_helpers() -> dict:
    # Internal agents we do not offer in the selector.
    hidden = {"compaction", "title", "summary", "plan", "build", "quick"}
    try:
        agents = engine_agents()
        if not agents:
            raise ValueError("no agents")
        details = {}
        for a in agents:
            if not isinstance(a, dict) or not a.get("name"):
                continue
            if a["name"] in hidden or a.get("hidden"):
                continue
            # Primary AND subagents: both work as the session agent for chat.
            if a.get("mode") not in ("primary", "subagent", "all", None):
                continue
            details[a["name"]] = {
                "description": (a.get("description") or "").strip()[:200],
                "mode": a.get("mode") or "all",
            }
        names = sorted(details)
        ordered = [n for n in mav_core.PRIMARY_AGENTS if n in names] + [n for n in names if n not in mav_core.PRIMARY_AGENTS]
        default = mav_core.DEFAULT_AGENT if mav_core.DEFAULT_AGENT in details else (ordered[0] if ordered else "")
        return {"agents": ordered or mav_core.PRIMARY_AGENTS, "details": details, "default": default}
    except Exception:
        return {"agents": mav_core.PRIMARY_AGENTS, "details": {}, "default": mav_core.DEFAULT_AGENT}


_agents_cache: dict = {"at": 0.0, "names": set(), "list": []}


def engine_agents() -> list[dict]:
    """The engine's helpers (GET /agent), read at most once a minute; the
    cache is dropped when helpers change or the engine restarts."""
    now = time.time()
    if now - _agents_cache["at"] < 60 and _agents_cache.get("list"):
        return list(_agents_cache["list"])
    items: list[dict] = []
    try:
        data = mav_core.http_json(f"{mav_core.OPENCODE_URL}/agent", timeout=8) or []
        if isinstance(data, list):
            items = [a for a in data if isinstance(a, dict) and a.get("name")]
        elif isinstance(data, dict):
            items = [{"name": k, **(v if isinstance(v, dict) else {})} for k, v in data.items()]
    except Exception:  # noqa: BLE001
        items = []
    if items:
        _agents_cache.update(at=now, list=items, names={a["name"] for a in items})
    return items or list(_agents_cache.get("list") or [])


def valid_agents() -> set:
    """Agent names actually recognized by the engine (60 s cache)."""
    engine_agents()
    return set(_agents_cache["names"])


__all__ = ['fallback_set', 'WEBSEARCH_ENV', 'websearch_state', 'websearch_set', 'model_choices', '_models_cache', 'metrics_text', 'engine_agents', 'engine_health', 'HEALTH_TTL', '_health_cache', '_unit_cache', 'AGENT_NAME_RE', 'AGENT_TEMPLATE', 'DEFAULT_SERVER_UNITS', 'SECRET_HINTS', 'SERVER_UNIT_EXPLICIT', '_agents_cache', '_config_files', '_cpu_lock', '_cpu_prev', '_engine_error', '_engine_mcp_names', '_extract_oauth_code', '_fill', '_install_home', 'MEMORY_TOOL', 'agent_token', 'ensure_memory_tool', 'GIT_TOOL', 'ensure_git_tool', '_engine_up', 'keep_engine_warm', '_mask_secrets', '_mask_url', '_merge_secrets', '_normalize_mcp_entry', '_parse_frontmatter', '_pending', '_release_cache', '_semver', '_stored_key', '_unit_active', '_validate_mcp', 'add_mcp_entry', 'write_engine_config', 'CODING_AGENTS', 'ENGINE_DEFAULTS', '_engine_defaults', 'ensure_engine_defaults', 'agents_dir', 'config_snapshot', 'cpu_pct', 'delete_agent_file', 'engine_started_at', 'engine_status', 'find_runtime', 'get_agents', 'get_connections', 'get_status', 'install_from_catalog', 'installed_version', 'latest_release', 'list_agent_files', 'mark_pending', 'mcp_catalog', 'mcp_oauth_callback', 'mcp_oauth_remove', 'mcp_oauth_start', 'mcp_status', 'pending_changes', 'provider_current', 'provider_save', 'provider_snapshot', 'provider_test', 'read_agent_file', 'read_agents', 'read_mcp', 'restart_engine', 'server_unit', 'start_update', 'sys_metrics', 'update_running', 'update_status', 'valid_agents', 'version_info', 'write_agent_file', 'write_agents', 'write_mcp']
