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

import json
import os
import tempfile
from pathlib import Path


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
