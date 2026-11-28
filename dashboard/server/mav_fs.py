"""Atomic file writes for the web app server (same as bot/ocfs.py, kept
here so the server modules and their command lines need nothing else).

The web app and the worker write the same JSON files (jobs.json, usage.json,
push_subs.json…), often at the same moment. A plain `write_text` lets a
reader see a half-written file (and treat it as empty: a routine list read
that way, then saved, loses every routine). A fixed temporary name
(`file.tmp`) lets two writers clobber each other's temporary file.

`atomic_write` writes to a unique temporary file in the same folder, flushes
it, then renames it over the target: readers see the old file or the new
one, never a mix.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
from pathlib import Path

_held = threading.local()  # locks this thread already holds (re-entrant)


def atomic_write(path, text: str | bytes, mode: int | None = None, encoding: str = "utf-8") -> None:
    """Replace `path` with `text` in one step. `mode`: permissions of the new
    file (e.g. 0o600 for secrets); by default the old file's mode is kept,
    else 0o644 minus the umask."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode(encoding) if isinstance(text, str) else text
    if mode is None:
        try:
            mode = path.stat().st_mode & 0o777
        except OSError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path, data, mode: int | None = None, **dump_kw) -> None:
    """`atomic_write` of `data` as JSON (`dump_kw` go to json.dumps)."""
    atomic_write(path, json.dumps(data, **dump_kw), mode=mode)


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock for a read-change-write of `path`, across
    processes (the web app, the worker, the installer and the Docker
    entrypoint all edit opencode.json). The lock is a hidden file beside it;
    a thread that already holds it goes straight through; without fcntl (not
    Linux), it does nothing."""
    path = Path(path)
    key = os.path.abspath(path)
    held = getattr(_held, "keys", None)
    if held is None:
        held = _held.keys = set()
    try:
        import fcntl  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        fcntl = None
    if key in held or fcntl is None:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path.with_name(f".{path.name}.lock")), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held.add(key)
        yield
    finally:
        held.discard(key)
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
