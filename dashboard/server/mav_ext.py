"""Mav for VS Code — server side (spec §6, B1–B5). Standard library only.

Framework-agnostic: ``ExtApi.handle(method, path, params, body, headers, client_ip)``
returns ``(status, payload, ctype)``. ``mav_api.py`` wires it in (see README.md).

* B1  extension tokens ``mavx_<id>_<secret>``, stored hashed (sha256) in
      ``BOT_DIR/ext_tokens.json`` (0600), compared with ``hmac.compare_digest``.
* B2  remote workspaces under ``BOT_DIR/ext-workspaces/<wsid>/{base,work,.mav}``.
* B4  ``/api/ext/inline``: strict prompt (spec E.1), no memory, no chat routing.
* B5  workspace sessions get ``directory=<work>`` (opencode ``x-opencode-directory``).

The engine is injected (``Engine``) so this module stays testable without opencode.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Protocol

VERSION = "1.0.0"
TOKEN_RE = re.compile(r"^mavx_([a-f0-9]{8})_([A-Za-z0-9_-]{20,})$")
WSID_RE = re.compile(r"^[a-f0-9]{16}$")
SHA_RE = re.compile(r"^[a-f0-9]{64}$")

MAX_FILES = 4000
MAX_FILE_BYTES = 1 * 1024 * 1024
MAX_SYNC_BYTES = 32 * 1024 * 1024
DEFAULT_QUOTA = 256 * 1024 * 1024
PLAN_TTL_S = 600
PATCH_MAX_LINES = 2000
NEWTEXT_MAX_BYTES = 256 * 1024
PURGE_AFTER_S = 30 * 86400
LAST_USED_THROTTLE_S = 60
MAX_PATH_LEN = 240
INLINE_TIMEOUT_S = 180


class ExtError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.payload = {"error": message, **extra}


# --------------------------------------------------------------------------- helpers

def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, data: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _read_json(path: Path, default: dict) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def validate_rel_path(p: object) -> str:
    """Relative POSIX path, no '..', no leading '/', no NUL/backslash/drive, ≤ 240 chars."""
    if not isinstance(p, str) or not p or len(p) > MAX_PATH_LEN:
        raise ExtError(400, "invalid path", path=str(p)[:80])
    if "\x00" in p or "\\" in p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise ExtError(400, "invalid path", path=p)
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ExtError(400, "invalid path", path=p)
    try:
        p.encode("utf-8")
    except UnicodeEncodeError:
        raise ExtError(400, "invalid path", path=p) from None
    return p


def inside(root: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``root``; refuses escapes and any symlink on the way."""
    rel = validate_rel_path(rel)
    root_r = root.resolve()
    cur = root_r
    for part in rel.split("/"):
        cur = cur / part
        if cur.is_symlink():
            raise ExtError(400, "symlink refused", path=rel)
    target = (root_r / rel).resolve()
    if target != root_r and root_r not in target.parents:
        raise ExtError(400, "path escapes workspace", path=rel)
    return target


def is_binary(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


# --------------------------------------------------------------------------- B1 tokens

class TokenStore:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time):
        self.path = path
        self.clock = clock
        self.lock = threading.Lock()
        self._last_write: dict[str, float] = {}

    def _load(self) -> dict:
        data = _read_json(self.path, {"tokens": []})
        if not isinstance(data.get("tokens"), list):
            data = {"tokens": []}
        return data

    def issue(self, name: str, owner: int = 0) -> dict:
        name = (str(name or "").strip() or "VS Code")[:80]
        with self.lock:
            data = self._load()
            existing = {t["id"] for t in data["tokens"]}
            tid = secrets.token_hex(4)
            while tid in existing:
                tid = secrets.token_hex(4)
            secret = secrets.token_urlsafe(32)
            now = int(self.clock())
            data["tokens"].append({"id": tid, "name": name, "hash": sha256_hex(secret.encode()), "owner": owner,
                                   "created": now, "last_used": None, "last_ip": None})
            _write_json(self.path, data)
        return {"id": tid, "token": f"mavx_{tid}_{secret}", "name": name, "created": now}

    def list(self) -> list[dict]:
        return [{"id": t["id"], "name": t["name"], "created": t["created"], "last_used": t.get("last_used")}
                for t in self._load()["tokens"]]

    def revoke(self, tid: str) -> bool:
        with self.lock:
            data = self._load()
            before = len(data["tokens"])
            data["tokens"] = [t for t in data["tokens"] if t["id"] != tid]
            if len(data["tokens"]) == before:
                return False
            _write_json(self.path, data)
            return True

    def verify(self, token: str, ip: str = "") -> Optional[dict]:
        """Return the token record (without hash) when valid, else None. Constant-time compare."""
        m = TOKEN_RE.match(token or "")
        if not m:
            return None
        tid, secret = m.group(1), m.group(2)
        digest = sha256_hex(secret.encode())
        data = self._load()
        rec = next((t for t in data["tokens"] if t["id"] == tid), None)
        if rec is None:
            hmac.compare_digest(digest, "0" * 64)  # same work on unknown id
            return None
        if not hmac.compare_digest(digest, str(rec.get("hash", ""))):
            return None
        now = self.clock()
        if now - self._last_write.get(tid, 0) > LAST_USED_THROTTLE_S:
            self._last_write[tid] = now
            with self.lock:
                fresh = self._load()
                for t in fresh["tokens"]:
                    if t["id"] == tid:
                        t["last_used"] = int(now)
                        t["last_ip"] = ip or None
                _write_json(self.path, fresh)
        return {k: v for k, v in rec.items() if k != "hash"}


def bearer_from(headers) -> str:
    auth = (headers.get("Authorization") or headers.get("authorization") or "") if headers else ""
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


# --------------------------------------------------------------------------- engine (injected)

class Engine(Protocol):
    def create_session(self, title: str, agent: str, directory: str, model: str = "") -> str: ...
    def ask(self, prompt: str, agent: str, directory: str = "", timeout: float = INLINE_TIMEOUT_S) -> str: ...


# --------------------------------------------------------------------------- B2 workspaces

@dataclass
class Workspaces:
    root: Path
    quota: int = DEFAULT_QUOTA
    clock: Callable[[], float] = time.time
    lock: threading.Lock = field(default_factory=threading.Lock)
    _last_purge_day: str = ""

    def _dir(self, ws: str) -> Path:
        if not isinstance(ws, str) or not WSID_RE.match(ws):
            raise ExtError(400, "invalid workspace id")
        return self.root / ws

    def _meta_path(self, ws: str) -> Path:
        return self._dir(ws) / "meta.json"

    def meta(self, ws: str) -> dict:
        p = self._meta_path(ws)
        if not p.exists():
            raise ExtError(404, "unknown workspace")
        return _read_json(p, {})

    def _save_meta(self, ws: str, meta: dict) -> None:
        meta["updated"] = int(self.clock())
        _write_json(self._meta_path(ws), meta)

    def _ensure(self, ws: str, label: str) -> dict:
        d = self._dir(ws)
        if not (d / "meta.json").exists():
            for sub in ("base", "work", ".mav"):
                (d / sub).mkdir(parents=True, exist_ok=True)
            now = int(self.clock())
            meta = {"id": ws, "label": label[:120], "owner": 0, "created": now, "updated": now, "rev": 0, "files": {}}
            _write_json(d / "meta.json", meta)
        meta = self.meta(ws)
        if label and meta.get("label") != label[:120]:
            meta["label"] = label[:120]
            self._save_meta(ws, meta)
        return meta

    def total_size(self, exclude: str = "") -> int:
        total = 0
        if not self.root.exists():
            return 0
        for d in self.root.iterdir():
            if d.name == exclude or not WSID_RE.match(d.name):
                continue
            meta = _read_json(d / "meta.json", {})
            total += sum(int(f.get("size", 0)) for f in meta.get("files", {}).values())
        return total

    # -- plan ------------------------------------------------------------
    def plan(self, ws: str, label: str, files: list) -> dict:
        if not isinstance(files, list):
            raise ExtError(400, "files must be a list")
        if len(files) > MAX_FILES:
            raise ExtError(413, f"too many files ({len(files)} > {MAX_FILES})", limit=MAX_FILES)
        with self.lock:
            self.purge_inactive()
            meta = self._ensure(ws, str(label or ws))
            known: dict = meta.get("files", {})
            upload, rejected, seen = [], [], set()
            unchanged = 0
            upload_bytes = 0
            for f in files:
                path = f.get("path") if isinstance(f, dict) else None
                try:
                    path = validate_rel_path(path)
                except ExtError:
                    rejected.append({"path": str(path)[:240], "reason": "invalid_path"})
                    continue
                sha, size = str(f.get("sha", "")), f.get("size")
                if not SHA_RE.match(sha) or not isinstance(size, int) or size < 0:
                    rejected.append({"path": path, "reason": "invalid_entry"})
                    continue
                if size > MAX_FILE_BYTES:
                    rejected.append({"path": path, "reason": f"too_large ({size / 1e6:.1f} MB > 1 MB)"})
                    continue
                seen.add(path)
                if known.get(path, {}).get("sha") == sha:
                    unchanged += 1
                else:
                    upload.append({"path": path, "sha": sha, "size": size})
                    upload_bytes += size
            if upload_bytes > MAX_SYNC_BYTES:
                raise ExtError(413, f"sync too large ({upload_bytes / 1e6:.1f} MB > 32 MB)", limit=MAX_SYNC_BYTES)
            final_size = sum(int(f["size"]) for f in files if isinstance(f, dict) and f.get("path") in seen)
            if final_size + self.total_size(exclude=ws) > self.quota:
                raise ExtError(507, "workspace quota exceeded", quota=self.quota)
            delete = sorted(p for p in known if p not in seen)
            plan_id = "p_" + secrets.token_hex(8)
            _write_json(self._dir(ws) / ".mav" / "plan.json", {
                "id": plan_id, "expires": self.clock() + PLAN_TTL_S,
                "upload": {u["path"]: {"sha": u["sha"], "size": u["size"]} for u in upload}, "delete": delete})
        return {"workspace": ws, "plan": plan_id, "upload": [{"path": u["path"], "sha": u["sha"]} for u in upload],
                "delete": delete, "unchanged": unchanged, "rejected": rejected}

    # -- upload ----------------------------------------------------------
    def upload(self, ws: str, plan_id: str, files: list) -> dict:
        d = self._dir(ws)
        with self.lock:
            meta = self.meta(ws)
            plan = _read_json(d / ".mav" / "plan.json", {})
            if plan.get("id") != plan_id or self.clock() > float(plan.get("expires", 0)):
                raise ExtError(409, "plan expired or unknown", code="plan_expired")
            expected: dict = plan.get("upload", {})
            if not isinstance(files, list):
                raise ExtError(400, "files must be a list")
            decoded: list[tuple[str, bytes]] = []
            for f in files:
                path = validate_rel_path(f.get("path") if isinstance(f, dict) else None)
                if path not in expected:
                    raise ExtError(400, "file not in plan", path=path)
                try:
                    data = base64.b64decode(str(f.get("data", "")), validate=True)
                except (ValueError, TypeError):
                    raise ExtError(400, "invalid base64", path=path) from None
                if len(data) > MAX_FILE_BYTES:
                    raise ExtError(413, "file too large", path=path)
                if sha256_hex(data) != expected[path]["sha"]:
                    raise ExtError(400, "sha mismatch", path=path)
                decoded.append((path, data))
            for path, data in decoded:
                for side in ("base", "work"):
                    target = inside(d / side, path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                meta["files"][path] = {"sha": expected[path]["sha"], "size": len(data)}
                del expected[path]
            # Deletions happen once, with the first upload of the plan (or an empty upload).
            for path in plan.get("delete", []):
                for side in ("base", "work"):
                    try:
                        t = inside(d / side, path)
                        if t.is_file():
                            t.unlink()
                    except ExtError:
                        pass
                meta["files"].pop(path, None)
            plan["delete"] = []
            plan["upload"] = expected
            _write_json(d / ".mav" / "plan.json", plan)
            meta["rev"] = int(meta.get("rev", 0)) + 1
            self._save_meta(ws, meta)
        return {"ok": True, "uploaded": len(decoded), "rev": meta["rev"]}

    # -- diff ------------------------------------------------------------
    def _walk(self, root: Path) -> dict[str, Path]:
        out: dict[str, Path] = {}
        if not root.exists():
            return out
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = [n for n in dirnames if not (Path(dirpath) / n).is_symlink()]
            for n in filenames:
                p = Path(dirpath) / n
                if p.is_symlink():
                    continue
                out[p.relative_to(root).as_posix()] = p
        return out

    def diff(self, ws: str) -> dict:
        d = self._dir(ws)
        meta = self.meta(ws)
        base, work = self._walk(d / "base"), self._walk(d / "work")
        files = []
        for path in sorted(set(base) | set(work)):
            b = base[path].read_bytes() if path in base else None
            w = work[path].read_bytes() if path in work else None
            if b == w:
                continue
            status = "added" if b is None else "deleted" if w is None else "modified"
            entry: dict = {"path": path, "status": status,
                           "oldSha": sha256_hex(b) if b is not None else None,
                           "newSha": sha256_hex(w) if w is not None else None,
                           "size": len(w) if w is not None else 0}
            if (b is not None and is_binary(b)) or (w is not None and is_binary(w)):
                entry["binary"] = True
                files.append(entry)
                continue
            old = b.decode("utf-8").splitlines(keepends=True) if b is not None else []
            new = w.decode("utf-8").splitlines(keepends=True) if w is not None else []
            lines = list(difflib.unified_diff(old, new, "/dev/null" if b is None else f"a/{path}",
                                              "/dev/null" if w is None else f"b/{path}"))
            lines = [ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n" for ln in lines]
            if len(lines) > PATCH_MAX_LINES:
                lines = lines[:PATCH_MAX_LINES]
                entry["truncated"] = True
            entry["patch"] = "".join(lines)
            if w is not None:
                if len(w) <= NEWTEXT_MAX_BYTES:
                    entry["newText"] = w.decode("utf-8")
                else:
                    entry["tooLarge"] = True
            files.append(entry)
        return {"workspace": ws, "rev": int(meta.get("rev", 0)), "files": files}

    # -- accept / discard ------------------------------------------------
    def _copy_side(self, ws: str, paths: list, src: str, dst: str) -> dict:
        d = self._dir(ws)
        with self.lock:
            meta = self.meta(ws)
            for raw in paths:
                path = validate_rel_path(raw)
                s, t = inside(d / src, path), inside(d / dst, path)
                if s.is_file():
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(s, t)
                elif t.is_file():
                    t.unlink()
                base_file = inside(d / "base", path)
                if base_file.is_file():
                    data = base_file.read_bytes()
                    meta["files"][path] = {"sha": sha256_hex(data), "size": len(data)}
                else:
                    meta["files"].pop(path, None)
            meta["rev"] = int(meta.get("rev", 0)) + 1
            self._save_meta(ws, meta)
        return {"ok": True, "rev": meta["rev"]}

    def accept(self, ws: str, paths: list) -> dict:
        if not isinstance(paths, list) or not paths:
            raise ExtError(400, "paths required")
        return self._copy_side(ws, paths, "work", "base")

    def discard(self, ws: str, paths: Optional[list], all_: bool) -> dict:
        if all_:
            d = self._dir(ws)
            paths = sorted(set(self._walk(d / "base")) | set(self._walk(d / "work")))
        if not isinstance(paths, list):
            raise ExtError(400, "paths or all required")
        return self._copy_side(ws, paths, "base", "work")

    def file(self, ws: str, path: str, rev: str) -> bytes:
        if rev not in ("work", "base"):
            raise ExtError(400, "rev must be work or base")
        self.meta(ws)
        target = inside(self._dir(ws) / rev, path)
        if not target.is_file():
            raise ExtError(404, "no such file", path=path)
        return target.read_bytes()

    def work_dir(self, ws: str) -> Path:
        self.meta(ws)
        return (self._dir(ws) / "work").resolve()

    def delete(self, ws: str) -> dict:
        d = self._dir(ws)
        with self.lock:
            self.meta(ws)
            shutil.rmtree(d)
        return {"ok": True}

    def list(self) -> list[dict]:
        out = []
        if not self.root.exists():
            return out
        for d in sorted(self.root.iterdir()):
            if not WSID_RE.match(d.name):
                continue
            m = _read_json(d / "meta.json", {})
            if not m:
                continue
            files = m.get("files", {})
            out.append({"id": d.name, "label": m.get("label", ""), "updated": m.get("updated", 0),
                        "files": len(files), "size": sum(int(f.get("size", 0)) for f in files.values()),
                        "rev": m.get("rev", 0)})
        return out

    def purge_inactive(self, log: Callable[[str], None] = lambda _m: None) -> list[str]:
        """Remove workspaces idle > 30 days, at most once per day."""
        day = time.strftime("%Y-%m-%d", time.gmtime(self.clock()))
        if day == self._last_purge_day or not self.root.exists():
            return []
        self._last_purge_day = day
        gone = []
        for d in self.root.iterdir():
            if not WSID_RE.match(d.name):
                continue
            m = _read_json(d / "meta.json", {})
            if self.clock() - float(m.get("updated", 0)) > PURGE_AFTER_S:
                shutil.rmtree(d, ignore_errors=True)
                gone.append(d.name)
                log(f"ext: purged inactive workspace {d.name}")
        return gone


# --------------------------------------------------------------------------- B4 inline

INLINE_PROMPT = """Tu es Mav, en mode édition inline dans VS Code.
Fichier : {path} ({language})
Instruction : {instruction}

Remplace UNIQUEMENT la sélection ci-dessous par la version modifiée demandée.
Règles :
- Réponds uniquement par le code de remplacement, sans fences Markdown.
- Conserve le style, l'indentation exacte (espaces/tabs) et les conventions du fichier.
- N'ajoute ni explication ni commentaire si on ne te les demande pas.
- Si la demande est ambiguë, choisis l'interprétation la plus probable et applique-la.
- Ne reformate pas les lignes hors de la sélection.

Contexte avant (ne pas modifier) :
{before}

<selection lignes="{start}-{end}">
{selection}
</selection>

Contexte après :
{after}

Diagnostics sur la sélection (optionnel) :
{diagnostics}
"""

INLINE_FIELD_MAX = 64 * 1024


def inline_prompt(body: dict) -> str:
    def s(key: str, limit: int = INLINE_FIELD_MAX) -> str:
        v = body.get(key, "")
        if not isinstance(v, str):
            raise ExtError(400, f"{key} must be a string")
        return v[:limit]

    instruction = s("instruction", 4000).strip()
    if not instruction:
        raise ExtError(400, "missing instruction")
    selection = s("selection")
    before, after = s("before"), s("after")
    start = before.count("\n") + 1
    end = start + max(0, selection.count("\n"))
    diags = body.get("diagnostics") or []
    if not isinstance(diags, list):
        raise ExtError(400, "diagnostics must be a list")
    return INLINE_PROMPT.format(path=s("path", 400) or "(sans nom)", language=s("language", 60) or "texte",
                                instruction=instruction, before=before, after=after, selection=selection,
                                start=start, end=end,
                                diagnostics="\n".join(str(x)[:400] for x in diags[:50]) or "(aucun)")


# --------------------------------------------------------------------------- router

@dataclass
class ExtApi:
    bot_dir: Path
    engine: Optional[Engine] = None
    quota: int = int(os.environ.get("MAV_EXT_WS_QUOTA", DEFAULT_QUOTA))
    clock: Callable[[], float] = time.time
    log: Callable[[str], None] = lambda _m: None

    # Where a session's workspace is remembered. Defaults to BOT_DIR/ext_sessions.json;
    # mav_api passes mav_chat.session_meta / set_session_meta instead.
    meta_get: Optional[Callable[[str], dict]] = None
    meta_set: Optional[Callable[..., None]] = None

    def __post_init__(self):
        self.tokens = TokenStore(Path(self.bot_dir) / "ext_tokens.json", self.clock)
        self.workspaces = Workspaces(Path(self.bot_dir) / "ext-workspaces", self.quota, self.clock)
        self.session_meta_path = Path(self.bot_dir) / "ext_sessions.json"
        self._dir_cache: dict[str, str] = {}

    # -- auth ----------------------------------------------------------
    def bearer_uid(self, headers, ip: str = "") -> Optional[int]:
        """The account of a valid ``Authorization: Bearer mavx_…`` header, else None."""
        tok = bearer_from(headers)
        if not tok:
            return None
        rec = self.tokens.verify(tok, ip)
        return int(rec.get("owner", 0)) if rec else None

    def session_directory(self, sid: str) -> str:
        """Engine directory for a session (B5): '' for ordinary sessions."""
        if not sid or not sid.startswith("ses"):
            return ""
        if sid in self._dir_cache:
            return self._dir_cache[sid]
        meta = self.meta_get(sid) if self.meta_get else _read_json(self.session_meta_path, {}).get(sid, {})
        d = str((meta or {}).get("directory") or "")
        if d:
            self._dir_cache[sid] = d
        return d

    def _remember_session(self, sid: str, ws: str, directory: str) -> None:
        self._dir_cache[sid] = directory
        if self.meta_set:
            self.meta_set(sid, ext_workspace=ws, directory=directory)
            return
        data = _read_json(self.session_meta_path, {})
        data[sid] = {"ext_workspace": ws, "directory": directory}
        _write_json(self.session_meta_path, data)

    # -- dispatch ------------------------------------------------------
    def handle(self, method: str, path: str, params: dict, body: dict, headers=None, client_ip: str = "",
               cookie_ok: bool = False):
        """Returns (status, payload, ctype). ``cookie_ok``: the caller has a valid owner cookie."""
        try:
            if not path.startswith("/api/ext/"):
                raise ExtError(404, "not found")
            authed = cookie_ok or self.bearer_uid(headers, client_ip) is not None
            if not authed:
                return 401, {"error": "sign in required", "auth": True}, "application/json"
            return self._route(method, path, params or {}, body if isinstance(body, dict) else {})
        except ExtError as e:
            return e.status, e.payload, "application/json"

    def dispatch(self, method: str, path: str, params: dict, body: dict, owner: int = 0):
        """Like ``handle`` for a caller that already checked the request (mav_api: guard +
        owner-only permission). ``owner`` is recorded on new tokens."""
        try:
            return self._route(method, path, params or {}, body if isinstance(body, dict) else {}, owner)
        except ExtError as e:
            return e.status, e.payload, "application/json"

    def _route(self, method: str, path: str, params: dict, body: dict, owner: int = 0):
        J = "application/json"
        if path == "/api/ext/token" and method == "POST":
            return 201, self.tokens.issue(str(body.get("name", "")), owner), J
        if path == "/api/ext/tokens" and method == "GET":
            return 200, {"tokens": self.tokens.list()}, J
        if (path == "/api/ext/tokens" and method == "DELETE") or (path == "/api/ext/tokens/delete" and method == "POST"):
            tid = str(params.get("id") or body.get("id") or "")
            if not self.tokens.revoke(tid):
                raise ExtError(404, "unknown token")
            return 200, {"ok": True}, J
        if path == "/api/ext/whoami" and method == "GET":
            return 200, {"uid": owner, "name": "owner", "owner": True, "version": VERSION}, J
        if path == "/api/ext/inline" and method == "POST":
            if not self.engine:
                raise ExtError(503, "engine unavailable")
            prompt = inline_prompt(body)
            text = self.engine.ask(prompt, agent="dev", timeout=INLINE_TIMEOUT_S)
            return 200, {"text": text}, J
        if path == "/api/ext/workspaces" and method == "GET":
            return 200, {"workspaces": self.workspaces.list()}, J
        if path == "/api/ext/workspaces/plan" and method == "POST":
            return 200, self.workspaces.plan(str(body.get("workspace", "")), str(body.get("label", "")),
                                             body.get("files")), J
        m = re.match(r"^/api/ext/workspaces/([^/]+)(?:/([a-z]+))?$", path)
        if not m:
            raise ExtError(404, "not found")
        ws, action = m.group(1), m.group(2) or ""
        W = self.workspaces
        if action == "" and method == "DELETE":
            return 200, W.delete(ws), J
        if action == "upload" and method == "POST":
            return 200, W.upload(ws, str(body.get("plan", "")), body.get("files")), J
        if action == "diff" and method == "GET":
            return 200, W.diff(ws), J
        if action == "accept" and method == "POST":
            return 200, W.accept(ws, body.get("paths")), J
        if action == "discard" and method == "POST":
            return 200, W.discard(ws, body.get("paths"), bool(body.get("all"))), J
        if action == "file" and method == "GET":
            data = W.file(ws, str(params.get("path", "")), str(params.get("rev") or "work"))
            return 200, data, "text/plain; charset=utf-8"
        if action == "session" and method == "POST":
            if not self.engine:
                raise ExtError(503, "engine unavailable")
            directory = str(W.work_dir(ws))
            label = W.meta(ws).get("label", ws)
            title = str(body.get("title") or f"VS Code · {label}")[:120]
            sid = self.engine.create_session(title, str(body.get("agent") or "dev"), directory,
                                             str(body.get("model") or ""))
            self._remember_session(sid, ws, directory)
            return 200, {"session": sid, "workspace": ws}, J
        raise ExtError(405 if action in ("", "upload", "diff", "accept", "discard", "file", "session") else 404,
                       "method not allowed" if action else "not found")


# --------------------------------------------------------------------------- opencode engine

class OpencodeEngine:
    """Engine backed by ``opencode serve`` (S1: per-request directory via x-opencode-directory)."""

    def __init__(self, url: str, http_json: Callable, title_prefix: str = ""):
        self.url = url.rstrip("/")
        self.http_json = http_json
        self.prefix = title_prefix

    def _headers(self, directory: str) -> dict:
        return {"x-opencode-directory": directory} if directory else {}

    def create_session(self, title: str, agent: str, directory: str, model: str = "") -> str:
        res = self.http_json(f"{self.url}/session", method="POST", body={"title": self.prefix + title},
                             headers=self._headers(directory), timeout=10)
        return res["id"]

    def ask(self, prompt: str, agent: str, directory: str = "", timeout: float = INLINE_TIMEOUT_S) -> str:
        h = self._headers(directory)
        sid = self.http_json(f"{self.url}/session", method="POST", body={"title": "mav-inline"}, headers=h,
                             timeout=10)["id"]
        try:
            res = self.http_json(f"{self.url}/session/{sid}/message", method="POST", headers=h, timeout=timeout,
                                 body={"agent": agent, "parts": [{"type": "text", "text": prompt}]})
            parts = (res or {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts if p.get("type") == "text").strip()
        finally:
            try:
                self.http_json(f"{self.url}/session/{sid}", method="DELETE", headers=h, timeout=10)
            except Exception:  # noqa: BLE001 — best-effort cleanup of the temp session
                pass
