#!/usr/bin/env python3
"""mav_git — Mav's own hands on the GitHub and GitLab accounts: list the
connections, their repositories, and make an API request with the token the
user connected for the coding agents.

An MCP server (stdio, JSON-RPC, stdlib only) that the engine starts as the
"mav_git" connection. It never holds a token: it asks the web app (with the
agent token), which asks the agent runner, which keeps the token in its vault.
The person whose conversation is asking decides which account is used.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

PROTOCOL = "2025-06-18"
API = os.environ.get("MAV_AGENT_API_URL", "http://127.0.0.1:8787").rstrip("/")
TOKEN = os.environ.get("MAV_AGENT_TOKEN", "")


class ToolError(Exception):
    """A failure the model should read."""


def call(payload: dict) -> dict:
    req = urllib.request.Request(
        f"{API}/api/agent/git",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Mav-Agent-Token": TOKEN},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            res = json.loads(exc.read().decode() or "{}")
        except Exception:  # noqa: BLE001
            res = {}
        raise ToolError(res.get("error") or f"Mav answered {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001
        raise ToolError(f"Mav's Git tools are unreachable right now ({exc}).") from exc
    if not res.get("ok"):
        raise ToolError(res.get("error") or "That did not work.")
    return res


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def tool_connections(_: dict) -> str:
    res = call({"action": "connections"})
    rows = res.get("connections") or []
    if not rows:
        return "No GitHub or GitLab account is connected yet. Open Settings → Agents → Your Git accounts."
    out = []
    for c in rows:
        out.append(f"- connection {c.get('id')} · {c.get('provider')} · {c.get('label')} · {c.get('account')} · scopes: {', '.join(c.get('scopes') or [])}")
    return "Connected Git accounts:\n" + "\n".join(out)


def tool_repos(a: dict) -> str:
    res = call({"action": "repos", "provider": a.get("provider") or "", "connection": a.get("connection"),
                "query": a.get("query") or ""})
    rows = res.get("repos") or []
    if not rows:
        return "No repository is visible with the connected accounts."
    return "\n".join(f"- {r.get('provider')} · {r.get('repo')} ({r.get('default_branch') or 'main'})" for r in rows)


def tool_request(a: dict) -> str:
    res = call({"action": "request", "provider": a.get("provider"), "method": a.get("method") or "GET",
                "path": a.get("path"), "body": a.get("body"), "connection": a.get("connection")})
    data = res.get("data")
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    return text[:60_000] + ("\n… (truncated)" if len(text) > 60_000 else "")


TOOLS = {
    "connections": (tool_connections, "List the GitHub and GitLab accounts connected for you (never the tokens).",
                    _obj({}, [])),
    "repos": (tool_repos, "List the repositories the connected GitHub/GitLab accounts can open.",
              _obj({"provider": {"type": "string", "enum": ["github", "gitlab"]},
                    "connection": {"type": "integer"}, "query": {"type": "string"}}, [])),
    "request": (tool_request, "Call a GitHub or GitLab API endpoint with your connected account. "
                "For GitHub the path starts at https://api.github.com (e.g. /repos/owner/name/issues); "
                "for GitLab it starts after /api/v4 (e.g. /projects/<url-encoded-path>/merge_requests). "
                "With several accounts of one provider, give the number of the connection. "
                "Use GET for reading, POST/PUT/PATCH/DELETE to act.",
                _obj({"provider": {"type": "string", "enum": ["github", "gitlab"]},
                      "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                      "path": {"type": "string"}, "connection": {"type": "integer"},
                      "body": {"type": "object"}}, ["provider", "method", "path"])),
}


def handle(msg: dict) -> dict | None:
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "mav-git", "version": "1.0"},
            "instructions": "Your GitHub and GitLab access, using the accounts connected in Mav. Ask connections/repos first.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (_, d, s) in TOOLS.items()]}
    elif method == "tools/call":
        name = params.get("name")
        if name not in TOOLS:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        try:
            text, is_error = TOOLS[name][0](params.get("arguments") or {}), False
        except ToolError as exc:
            text, is_error = str(exc), True
        except Exception as exc:  # noqa: BLE001
            text, is_error = f"{type(exc).__name__}: {exc}", True
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(msg) if isinstance(msg, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
