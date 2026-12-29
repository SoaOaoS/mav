"""What every part of the runner stands on: its folders, its small database,
the vault that holds the Git tokens, and the redaction of secrets.

Part of the agent runner (see agent_runner.py). The runner is its own process,
under its own Unix account (`mavagent`): it knows neither Mav's database
password nor its model keys, and the web app never sees what the runner keeps.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("MAV_AGENTS_DIR", "/var/lib/mav-agents"))

PROVIDERS = ("claude", "codex")
GIT_PROVIDERS = ("github", "gitlab")
# The helper's name in Mav's chat, and in a grant, for each CLI.
AGENT_OF = {"claude": "claude-code", "codex": "codex"}
PROVIDER_OF = {v: k for k, v in AGENT_OF.items()}

USER_RE = re.compile(r"-?\d{1,20}")


class RunnerError(Exception):
    """A refusal a person can act on: an HTTP status and a plain sentence."""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


def now() -> int:
    return int(time.time())


# ------------------------------------------------------------------ folders
def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def check_user(user) -> str:
    """A Mav account id, safe to use as a folder name."""
    user = str(user if user is not None else "")
    if not USER_RE.fullmatch(user):
        raise RunnerError(400, "Unknown account.")
    return user


def user_dir(user: str, *parts: str) -> Path:
    """A private folder of this account. Never outside of it, whatever the
    names given or a symlink left there say."""
    users = os.path.realpath(ROOT / "users")
    own = os.path.realpath(os.path.join(users, check_user(user)))
    if not own.startswith(users + os.sep):
        raise RunnerError(400, "Unknown account.")
    path = private_dir(Path(own))
    for p in parts:
        full = os.path.realpath(os.path.join(path, p))
        if not full.startswith(own + os.sep):
            raise RunnerError(400, "That folder is not one of this account.")
        path = private_dir(Path(full))
    return path


def ensure_layout() -> None:
    private_dir(ROOT)
    os.chmod(ROOT, 0o700)
    for name in ("secrets", "users", "state", "cli"):
        private_dir(ROOT / name)
    # What a run left behind when the runner was stopped in the middle of it.
    for left in (ROOT / "state").glob("run-*"):
        shutil.rmtree(left, ignore_errors=True)


def atomic_write(path: Path, data: str | bytes, mode: int = 0o600) -> None:
    raw = data.encode() if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def real_dir(path: Path) -> Path:
    """`path` as a real folder. The agents can write in their home and in
    their workspace: a symlink left there must never lead the runner (which
    can read every account's files) somewhere else."""
    try:
        if not stat.S_ISDIR(os.lstat(path).st_mode):
            os.unlink(path)
    except FileNotFoundError:
        pass
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def read_untrusted(path: Path, limit: int) -> str:
    """The text of a file an agent may have written: never through a symlink,
    never anything but a regular file, never more than `limit` bytes."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return ""
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return ""
        return fh.read(limit).decode("utf-8", "replace")


# ----------------------------------------------------------------- database
# SQLite, in the runner's own folder. The runner must not hold the password of
# Mav's Postgres (memory, mail…), and Mav has to work when Postgres is down.
SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_connections (
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL CHECK (provider IN ('claude','codex')),
  status TEXT NOT NULL,
  account_label TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  changed_at INTEGER,
  connected_at INTEGER,
  last_check_at INTEGER,
  PRIMARY KEY (user_id, provider)
);
CREATE TABLE IF NOT EXISTS agent_settings (
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  settings TEXT NOT NULL DEFAULT '{}',
  updated_at INTEGER,
  PRIMARY KEY (user_id, provider)
);
CREATE TABLE IF NOT EXISTS agent_runs (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  workspace TEXT NOT NULL DEFAULT '',
  branch TEXT NOT NULL DEFAULT '',
  prompt_summary TEXT NOT NULL DEFAULT '',
  session TEXT NOT NULL DEFAULT '',
  started_at INTEGER,
  finished_at INTEGER,
  exit_code INTEGER,
  error TEXT NOT NULL DEFAULT '',
  error_kind TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS agent_runs_user ON agent_runs (user_id, started_at DESC);
CREATE TABLE IF NOT EXISTS agent_usage (
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  day TEXT NOT NULL,
  runs INTEGER NOT NULL DEFAULT 0,
  input INTEGER NOT NULL DEFAULT 0,
  output INTEGER NOT NULL DEFAULT 0,
  cache_read INTEGER NOT NULL DEFAULT 0,
  cache_write INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, provider, day)
);
CREATE TABLE IF NOT EXISTS git_connections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL CHECK (provider IN ('github','gitlab')),
  auth_mode TEXT NOT NULL CHECK (auth_mode IN ('pat','oauth','bot','github_app')),
  label TEXT NOT NULL,
  account_label TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  scopes TEXT NOT NULL DEFAULT '[]',
  token_ref TEXT NOT NULL,
  expires_at INTEGER,
  last_check_at INTEGER,
  metadata TEXT NOT NULL DEFAULT '{}',
  UNIQUE (user_id, provider, label)
);
CREATE TABLE IF NOT EXISTS agent_grants (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  agent TEXT NOT NULL CHECK (agent IN ('claude-code','codex')),
  provider TEXT NOT NULL CHECK (provider IN ('github','gitlab')),
  connection_id INTEGER NOT NULL,
  repos TEXT NOT NULL DEFAULT '[]',
  mode TEXT NOT NULL DEFAULT 'read' CHECK (mode IN ('read','write')),
  expires_at INTEGER,
  revoked_at INTEGER,
  created_at INTEGER
);
CREATE TABLE IF NOT EXISTS workspaces (
  user_id TEXT NOT NULL,
  id TEXT NOT NULL,
  provider TEXT NOT NULL,
  repo TEXT NOT NULL,
  url TEXT NOT NULL,
  default_branch TEXT NOT NULL DEFAULT '',
  created_at INTEGER,
  updated_at INTEGER,
  PRIMARY KEY (user_id, id)
);
CREATE TABLE IF NOT EXISTS globals (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@contextlib.contextmanager
def db():
    """One short transaction: committed on the way out, rolled back on error."""
    con = sqlite3.connect(ROOT / "state" / "agents.db", timeout=15)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init_db() -> None:
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        c.execute("UPDATE agent_runs SET status='error', error='The runner was restarted during this run.', "
                  "error_kind='restart', finished_at=? WHERE status='running'", (now(),))
        # A sign-in in progress dies with the runner.
        c.execute("UPDATE agent_connections SET status='disconnected' WHERE status IN "
                  "('starting','pending_user','verifying')")


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with db() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def row(sql: str, params: tuple = ()) -> dict | None:
    found = rows(sql, params)
    return found[0] if found else None


def execute(sql: str, params: tuple = ()) -> int:
    with db() as c:
        return c.execute(sql, params).lastrowid or 0


def get_global(key: str, default: str = "") -> str:
    r = row("SELECT value FROM globals WHERE key=?", (key,))
    return r["value"] if r else default


def set_global(key: str, value: str) -> None:
    execute("INSERT INTO globals (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value))


# -------------------------------------------------------------------- vault
class Vault:
    """The Git tokens, encrypted at rest (AES-256-GCM). The key is a file only
    the runner can read; each secret is bound to its own name, so an encrypted
    file copied over another one does not open."""

    REF_RE = re.compile(r"git-(github|gitlab)--?\d+-[0-9a-f]{12}")

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _key(self) -> bytes:
        path = ROOT / "secrets" / "master.key"
        with self._lock:
            if not path.exists():
                atomic_write(path, secrets.token_bytes(32))
            key = path.read_bytes()
        if len(key) != 32:
            raise RunnerError(500, "The vault's key is damaged: connect GitHub and GitLab again.")
        return key

    def _path(self, ref: str) -> Path:
        if not self.REF_RE.fullmatch(ref):
            raise RunnerError(500, "Bad secret reference.")
        return ROOT / "secrets" / f"{ref}.enc"

    @staticmethod
    def new_ref(provider: str, user: str) -> str:
        return f"git-{provider}-{user}-{secrets.token_hex(6)}"

    def put(self, ref: str, value: dict) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415

        nonce = secrets.token_bytes(12)
        sealed = AESGCM(self._key()).encrypt(nonce, json.dumps(value).encode(), ref.encode())
        atomic_write(self._path(ref), nonce + sealed)

    def get(self, ref: str) -> dict:
        from cryptography.exceptions import InvalidTag  # noqa: PLC0415
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415

        try:
            raw = self._path(ref).read_bytes()
            return json.loads(AESGCM(self._key()).decrypt(raw[:12], raw[12:], ref.encode()))
        except (OSError, InvalidTag, ValueError) as exc:
            raise RunnerError(409, "This token cannot be read any more: connect the account again.") from exc

    def drop(self, ref: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            self._path(ref).unlink()

    def status(self) -> dict:
        """What may be said of the vault: never a value, never a file name."""
        folder = ROOT / "secrets"
        key = folder / "master.key"
        return {
            "encryption": "AES-256-GCM",
            "key": "present" if key.exists() else "created with the first token",
            "secrets": len(list(folder.glob("*.enc"))),
            "private": not (folder.stat().st_mode & 0o077) and not (key.exists() and key.stat().st_mode & 0o077),
        }


VAULT = Vault()


# ---------------------------------------------------------------- redaction
# Tokens a run can meet without the runner knowing their value (the CLI's own
# sign-in, a key left in a repository): known by how they start.
TOKEN_PREFIXES = ("github_pat_", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "glpat-", "glrt-", "gloas-", "sk-ant-", "sk-proj-")
TOKEN_RE = re.compile(r"(?:" + "|".join(re.escape(p) for p in TOKEN_PREFIXES) + r")[A-Za-z0-9_.\-]{8,}")
MASK = "[hidden token]"


class Redactor:
    """Takes the secrets out of everything a run prints. A text that streams
    can cut a token in two: `feed` keeps back an end that may be the start of
    one until the rest has come."""

    def __init__(self, values=()):
        self.values = sorted({v for v in values if v and len(v) >= 8}, key=len, reverse=True)
        self._starts = (*self.values, *TOKEN_PREFIXES)
        self._held = ""

    def clean(self, text: str) -> str:
        for v in self.values:
            text = text.replace(v, MASK)
        return TOKEN_RE.sub(MASK, text)

    def _cut(self, text: str) -> int:
        """Where the part that must wait begins."""
        begin = max(text.rfind(c) for c in " \n\t") + 1
        for i in range(begin, len(text)):
            tail = text[i:]
            if any(tail.startswith(s) or s.startswith(tail) for s in self._starts):
                return i
        return len(text)

    def feed(self, text: str) -> str:
        text = self._held + text
        cut = self._cut(text) if len(text) < 20000 else len(text)
        self._held = text[cut:]
        return self.clean(text[:cut])

    def flush(self) -> str:
        held, self._held = self._held, ""
        return self.clean(held)

    def deep(self, value):
        if isinstance(value, str):
            return self.clean(value)
        if isinstance(value, dict):
            return {k: self.deep(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.deep(v) for v in value]
        return value
