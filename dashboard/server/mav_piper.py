"""Piper: Mav's voice, made on this computer.

Piper (github.com/OHF-Voice/piper1-gpl) turns text into speech offline,
fast enough for a Raspberry Pi, with natural voices in some forty
languages. Nothing leaves the computer.

Mav runs it in a worker process of its own (piper_worker.py), started with
the Python that has Piper installed, so the server stays standard library
only. The worker keeps the voice loaded: each sentence then takes a fraction
of a second instead of loading the model again.

    mav_voice.speech() -> say()  --JSON line-->  piper_worker.py
                                 <--header + WAV--

Where Piper comes from (runtime()), the first found wins:
  1. MAV_PIPER_PYTHON: a Python that can import Piper;
  2. BOT_DIR/piper/venv: made by Settings → General → Mav's voice → Install;
  3. the Python running Mav, if Piper is installed in it;
  4. a `piper` command on the PATH (MAV_PIPER_BIN to name one): with
     `pipx install piper-tts` it is a script, and its own Python (the first
     line) runs the worker; a compiled piper (the older C++ release) is run
     once per sentence instead.

Voices are an .onnx model and its .onnx.json, in BOT_DIR/piper/voices. They
come from the Piper voice list (MAV_PIPER_VOICES_URL for a mirror), checked
against its sizes and MD5 sums, or are copied there by hand.

Piper is Mav's voice unless the owner picks another one, so Mav gets it
ready by itself (prepare()): the first time a language is asked for, it
installs Piper and fetches a man's voice of that language, in the
background. MAV_PIPER_AUTO=0 leaves that to Settings.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import mav_core

WORKER = Path(__file__).resolve().with_name("piper_worker.py")
VOICES_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
TEXT_MAX = 1200
START_TIMEOUT = 60.0  # importing onnxruntime on a Raspberry Pi takes a while
SAY_TIMEOUT = 45.0  # the first sentence also loads the voice
IDLE_STOP = 15 * 60  # the worker gives its memory back after this long unused
CATALOG_MAX_AGE = 7 * 86400
CHUNK = 256 * 1024

# A voice name in the Piper list: language_REGION-name-quality.
KEY_RE = re.compile(r"^(?P<family>[a-z]{2,3})_(?P<region>[A-Z]{2})-(?P<name>[A-Za-z0-9_]+)-"
                    r"(?P<quality>x_low|low|medium|high)$")
# A voice copied by hand may have any plain file name.
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")

# Men's voices, the best first in each language; for a voice with several
# speakers, the man's name. Piper's list does not say who is a man: these
# were listened to.
MEN = {
    "fr_FR-tom-medium": "",
    "fr_FR-upmc-medium": "pierre",
    "fr_FR-gilles-low": "",
    "en_US-ryan-high": "",
    "en_US-ryan-medium": "",
    "en_US-joe-medium": "",
    "en_US-john-medium": "",
    "en_US-norman-medium": "",
    "en_US-bryce-medium": "",
    "en_GB-alan-medium": "",
    "en_GB-northern_english_male-medium": "",
    "es_ES-davefx-medium": "",
    "es_MX-ald-medium": "",
    "es_ES-sharvard-medium": "M",
    "es_ES-carlfm-x_low": "",
    "de_DE-thorsten-medium": "",
    "de_DE-thorsten-high": "",
    "it_IT-riccardo-x_low": "",
    "pt_BR-faber-medium": "",
    "nl_BE-rdh-medium": "",
}
# What Mav suggests first, per language: a man's voice of medium quality
# (about 60 MB, natural, quick even on a Raspberry Pi).
SUGGESTED = {
    "fr": "fr_FR-tom-medium",
    "en": "en_US-ryan-medium",
    "es": "es_ES-davefx-medium",
    "de": "de_DE-thorsten-medium",
    "it": "it_IT-riccardo-x_low",
    "pt": "pt_BR-faber-medium",
    "nl": "nl_BE-rdh-medium",
}
LANGUAGES = {"fr": "Français", "en": "English", "es": "Español", "de": "Deutsch", "it": "Italiano",
             "pt": "Português", "nl": "Nederlands"}
CHECK = ("import importlib.util as u, sys\n"
         "if not (u.find_spec('piper_tts') or u.find_spec('piper')): sys.exit(3)\n"
         "try:\n from importlib.metadata import version; print(version('piper-tts'))\n"
         "except Exception:\n print('')\n")


# ---------------------------------------------------------------- where things are
def home() -> Path:
    return Path(os.environ.get("MAV_PIPER_DIR") or mav_core.BOT_DIR / "piper")


def voices_dir() -> Path:
    return home() / "voices"


def venv_dir() -> Path:
    return home() / "venv"


def venv_python() -> Path:
    v = venv_dir()
    return v / "Scripts" / "python.exe" if os.name == "nt" else v / "bin" / "python"


def voices_url() -> str:
    return (os.environ.get("MAV_PIPER_VOICES_URL") or VOICES_URL).rstrip("/")


def _mkdir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------- finding Piper
_checked: dict[str, tuple[float, str | None]] = {}  # python -> (when, version or None)
_check_lock = threading.Lock()


def _has_piper(python: str) -> str | None:
    """Piper's version if `python` can import it ("" when it does not say),
    None if it cannot. Remembered for a minute."""
    now = time.time()
    with _check_lock:
        hit = _checked.get(python)
        if hit and now - hit[0] < 60:
            return hit[1]
    try:
        r = subprocess.run([python, "-c", CHECK], capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        found = r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        found = None
    with _check_lock:
        _checked[python] = (now, found)
    return found


def forget() -> None:
    """Look for Piper again (after an install)."""
    with _check_lock:
        _checked.clear()


def _shebang_python(path: str) -> str | None:
    """The Python a script starts with (`#!/…/python3`), if it is one."""
    try:
        with open(path, "rb") as f:
            first = f.readline(512)
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    parts = first[2:].decode("utf-8", "replace").strip().split()
    if not parts:
        return None
    if os.path.basename(parts[0]) == "env" and len(parts) > 1:
        parts = [shutil.which(parts[-1]) or ""]
    exe = parts[0]
    return exe if exe and re.match(r"python[0-9.]*$", os.path.basename(exe)) else None


def runtime() -> dict:
    """How Piper runs here:
    {"kind": "python", "python": …, "source": "env"|"mav"|"self"|"command", "version": …}
    {"kind": "command", "bin": …, "source": "command"}
    {"kind": ""} when it is not installed."""
    tried = []
    env_py = os.environ.get("MAV_PIPER_PYTHON", "").strip()
    if env_py:
        tried.append((env_py, "env"))
    if venv_python().exists():
        tried.append((str(venv_python()), "mav"))
    tried.append((sys.executable, "self"))
    for py, source in tried:
        version = _has_piper(py)
        if version is not None:
            return {"kind": "python", "python": py, "source": source, "version": version}
    cmd = os.environ.get("MAV_PIPER_BIN", "").strip() or shutil.which("piper") or ""
    if cmd and os.path.isfile(cmd):
        py = _shebang_python(cmd)
        if py:
            version = _has_piper(py)
            if version is not None:
                return {"kind": "python", "python": py, "source": "command", "version": version, "bin": cmd}
        return {"kind": "command", "bin": cmd, "source": "command", "version": ""}
    return {"kind": ""}


# ---------------------------------------------------------------- voices on this computer
def _voice_name(key: str) -> str:
    m = KEY_RE.match(key)
    return (m.group("name") if m else key).replace("_", " ").title()


def _number(v, default: float) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return default
    return n if 0.1 <= n <= 10 else default


def _read_voice(onnx: Path) -> dict | None:
    key = onnx.name[: -len(".onnx")]
    cfg_path = onnx.with_name(onnx.name + ".json")
    if not FILE_RE.match(key) or not cfg_path.is_file():
        return None
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        rate = int(cfg["audio"]["sample_rate"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    m = KEY_RE.match(key)
    lang = (cfg.get("language") or {}).get("code") if isinstance(cfg.get("language"), dict) else None
    lang = str(lang or (f"{m.group('family')}_{m.group('region')}" if m else "")
               or (cfg.get("espeak") or {}).get("voice", ""))
    speakers = cfg.get("speaker_id_map") or {}
    names = [n for n, _ in sorted(speakers.items(), key=lambda kv: kv[1])] if isinstance(speakers, dict) else []
    return {
        "key": key,
        "name": _voice_name(key),
        "lang": lang,
        "family": lang.replace("-", "_").split("_")[0].lower(),
        "quality": m.group("quality") if m else str((cfg.get("audio") or {}).get("quality") or ""),
        "speakers": names if int(cfg.get("num_speakers") or 1) > 1 else [],
        "speaker_ids": speakers if isinstance(speakers, dict) else {},
        "rate": rate,
        "length_scale": _number((cfg.get("inference") or {}).get("length_scale"), 1.0),
        "size": onnx.stat().st_size,
        "man": key in MEN,
        "man_speaker": MEN.get(key, ""),
    }


def installed() -> list[dict]:
    """The voices in BOT_DIR/piper/voices that Piper can use."""
    d = voices_dir()
    if not d.is_dir():
        return []
    out = [v for p in sorted(d.glob("*.onnx")) if p.is_file() and (v := _read_voice(p))]
    return sorted(out, key=_rank)


def _rank(v: dict):
    """Men's voices first, Mav's suggestion before them, then by name."""
    key = v["key"]
    men = list(MEN)
    return (v.get("family", ""), SUGGESTED.get(v.get("family", "")) != key,
            men.index(key) if key in men else len(men), key)


def find(key: str) -> dict | None:
    return next((v for v in installed() if v["key"] == key), None)


def remove(key: str) -> dict:
    if not FILE_RE.match(key or ""):
        return {"ok": False, "error": "That is not a voice name."}
    cancelled = cancel(key)
    gone = False
    for p in (voices_dir() / f"{key}.onnx", voices_dir() / f"{key}.onnx.json"):
        if p.is_file():
            p.unlink()
            gone = True
    if not gone and not cancelled:
        return {"ok": False, "error": "That voice is not on this computer."}
    WORKER_POOL.drop(str(voices_dir() / f"{key}.onnx"))
    return {"ok": True}


# ---------------------------------------------------------------- the voice list
_catalog: dict = {"at": 0.0, "voices": None, "loading": False, "error": "", "fetched": None}
_catalog_lock = threading.Lock()


def _builtin() -> dict:
    """Mav's own short list, for when the Piper list cannot be fetched."""
    out = {}
    for key in MEN:
        m = KEY_RE.match(key)
        fam, code, name, q = m.group("family"), f"{m.group('family')}_{m.group('region')}", m.group("name"), \
            m.group("quality")
        base = f"{fam}/{code}/{name}/{q}/{key}"
        out[key] = {"key": key, "language": {"code": code, "family": fam}, "quality": q,
                    "num_speakers": 2 if MEN[key] else 1, "speaker_id_map": {},
                    "files": {f"{base}.onnx": {}, f"{base}.onnx.json": {}}}
    return out


def _safe_rel(rel: str, key: str, ext: str) -> bool:
    parts = rel.split("/")
    return (bool(rel) and not rel.startswith("/") and "\\" not in rel and ".." not in parts
            and parts[-1] == key + ext and all(re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in parts))


def _entry(key: str, raw: dict) -> dict | None:
    """One voice of the Piper list, checked: a name Mav expects and files
    where they should be."""
    m = KEY_RE.match(key)
    if not m or not isinstance(raw, dict):
        return None
    files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
    onnx = next((r for r in files if r.endswith(".onnx")), "")
    cfg = next((r for r in files if r.endswith(".onnx.json")), "")
    if not (_safe_rel(onnx, key, ".onnx") and _safe_rel(cfg, key, ".onnx.json")):
        return None
    lang = raw.get("language") if isinstance(raw.get("language"), dict) else {}
    speakers = raw.get("speaker_id_map") if isinstance(raw.get("speaker_id_map"), dict) else {}

    def meta(rel):
        f = files.get(rel) if isinstance(files.get(rel), dict) else {}
        size = f.get("size_bytes")
        md5 = str(f.get("md5_digest") or "").lower()
        return {"path": rel, "size": int(size) if isinstance(size, int) and size > 0 else 0,
                "md5": md5 if re.fullmatch(r"[0-9a-f]{32}", md5) else ""}

    family = m.group("family")
    return {
        "key": key,
        "name": _voice_name(key),
        "lang": f"{family}_{m.group('region')}",
        "family": family,
        "language": str(lang.get("name_native") or LANGUAGES.get(family) or family),
        "country": str(lang.get("country_english") or m.group("region")),
        "quality": m.group("quality"),
        "speakers": [n for n, _ in sorted(speakers.items(), key=lambda kv: kv[1])]
        if int(raw.get("num_speakers") or 1) > 1 else [],
        "size": meta(onnx)["size"],
        "man": key in MEN,
        "man_speaker": MEN.get(key, ""),
        "files": [meta(onnx), meta(cfg)],
    }


def _parse_catalog(data) -> dict:
    if not isinstance(data, dict):
        return {}
    return {k: e for k, v in data.items() if (e := _entry(k, v))}


def _fetch_catalog() -> None:
    try:
        with urllib.request.urlopen(f"{voices_url()}/voices.json", timeout=20) as r:  # noqa: S310
            raw = r.read(8 * 1024 * 1024)
        data = json.loads(raw)
        voices = _parse_catalog(data)
        if not voices:
            raise ValueError("the voice list is empty")
        _mkdir(home())
        (home() / "voices.json").write_bytes(raw)
        with _catalog_lock:
            _catalog.update(at=time.time(), voices=voices, error="")
    except Exception as exc:  # noqa: BLE001
        with _catalog_lock:
            _catalog["error"] = f"The Piper voice list could not be fetched ({type(exc).__name__})."
            _catalog["at"] = time.time() - CATALOG_MAX_AGE + 300  # try again in five minutes
    finally:
        with _catalog_lock:
            _catalog["loading"] = False
            done = _catalog.get("fetched")
        if done:
            done.set()


def catalog(refresh: bool = False, wait: bool = False) -> dict:
    """The voices Mav can download: {"voices": {key: entry}, "source":
    "live"|"saved"|"builtin", "loading": bool, "error": …}. A stale list is
    fetched again in the background, unless `wait`."""
    with _catalog_lock:
        if _catalog["voices"] is None:
            saved = home() / "voices.json"
            try:
                _catalog["voices"] = _parse_catalog(json.loads(saved.read_text(encoding="utf-8"))) or None
                _catalog["at"] = saved.stat().st_mtime
            except (OSError, ValueError):
                pass
        stale = refresh or _catalog["voices"] is None or time.time() - _catalog["at"] > CATALOG_MAX_AGE
        start = stale and not _catalog["loading"]
        if start:
            _catalog["loading"] = True
            _catalog["fetched"] = threading.Event()
        fetched = _catalog["fetched"]
    if start and wait:
        _fetch_catalog()
    elif start:
        threading.Thread(target=_fetch_catalog, daemon=True, name="piper-catalog").start()
    elif wait and fetched is not None:
        fetched.wait(30)  # a fetch already on its way
    with _catalog_lock:
        voices = _catalog["voices"]
        source = "live" if voices and not _catalog["error"] else "saved" if voices else "builtin"
        return {"voices": voices or _parse_catalog(_builtin()), "source": source,
                "loading": _catalog["loading"], "error": _catalog["error"]}


# ---------------------------------------------------------------- downloading a voice
_downloads: dict[str, dict] = {}
_dl_lock = threading.Lock()


def downloads() -> dict:
    with _dl_lock:
        return {k: {x: v[x] for x in ("state", "done", "total", "error")} for k, v in _downloads.items()}


def cancel(key: str) -> bool:
    with _dl_lock:
        d = _downloads.get(key)
        if d and d["state"] == "running":
            d["cancel"] = True
            return True
        _downloads.pop(key, None)
    return False


def download(key: str) -> dict:
    """Fetch a voice of the Piper list into BOT_DIR/piper/voices, in the
    background; downloads() tells how far it is."""
    if not KEY_RE.match(key or ""):
        return {"ok": False, "error": "That is not a Piper voice name (like fr_FR-tom-medium)."}
    cat = catalog()
    if cat["source"] == "builtin" or key not in cat["voices"]:
        cat = catalog(wait=True)  # the real list: sizes and MD5 sums to check against
    entry = cat["voices"].get(key)
    if not entry:
        return {"ok": False, "error": "That voice is not in the Piper voice list."}
    if find(key):
        return {"ok": True, "already": True}
    with _dl_lock:
        if (_downloads.get(key) or {}).get("state") == "running":
            return {"ok": True, "running": True}
        total = sum(f["size"] for f in entry["files"])
        _downloads[key] = {"state": "running", "done": 0, "total": total, "error": "", "cancel": False}
    threading.Thread(target=_download, args=(key, entry), daemon=True, name=f"piper-{key}").start()
    return {"ok": True, "started": True}


class _Cancelled(Exception):
    pass


def _download(key: str, entry: dict) -> None:
    d = _downloads[key]
    target = _mkdir(voices_dir())
    tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=target))
    try:
        # The small .onnx.json last: a voice is complete when it is there.
        for f in sorted(entry["files"], key=lambda f: f["path"].endswith(".json")):
            url = f"{voices_url()}/{urllib.parse.quote(f['path'])}"
            _fetch_file(url, tmp / Path(f["path"]).name, f, d)
        for f in sorted(entry["files"], key=lambda f: f["path"].endswith(".json")):
            name = Path(f["path"]).name
            os.replace(tmp / name, target / name)
        d["state"] = "done"
    except _Cancelled:
        d["state"] = "cancelled"
    except Exception as exc:  # noqa: BLE001
        d["state"] = "error"
        d["error"] = _download_error(exc)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if d["state"] == "cancelled":
            with _dl_lock:
                _downloads.pop(key, None)


def _fetch_file(url: str, path: Path, meta: dict, d: dict) -> None:
    md5 = hashlib.md5(usedforsecurity=False)
    got = 0
    with urllib.request.urlopen(url, timeout=30) as r, open(path, "wb") as out:  # noqa: S310
        length = r.headers.get("Content-Length")
        expected = meta["size"] or (int(length) if length and length.isdigit() else 0)
        while True:
            if d.get("cancel"):
                raise _Cancelled
            chunk = r.read1(CHUNK)  # as the bytes come: the progress moves
            if not chunk:
                break
            out.write(chunk)
            md5.update(chunk)
            got += len(chunk)
            d["done"] += len(chunk)
            if expected and got > expected:
                raise ValueError("bigger than the voice list says")
    if expected and got != expected:
        raise ValueError(f"cut short ({got} of {expected} bytes)")
    if meta["md5"] and md5.hexdigest() != meta["md5"]:
        raise ValueError("its MD5 sum does not match the voice list")


def _download_error(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"The voice server said no ({exc.code})."
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "The voice could not be downloaded: is this computer online?"
    if isinstance(exc, OSError):
        return f"The voice could not be saved ({exc.strerror or exc})."
    return f"The download went wrong: {exc}."


# ---------------------------------------------------------------- installing Piper
_install = {"state": "idle", "error": "", "hint": "", "log": [], "started": 0.0}
_install_lock = threading.Lock()


def _venv_works() -> bool:
    """The virtualenv of an earlier install still runs, with its pip (a
    system upgrade can leave it pointing at a Python that is gone)."""
    if not venv_python().exists():
        return False
    try:
        return subprocess.run([str(venv_python()), "-m", "pip", "--version"], capture_output=True,
                              timeout=60, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _install_steps() -> list[list[str]]:
    py = str(venv_python())
    if _venv_works():
        steps = []
    elif venv_python().exists() or venv_dir().exists():  # broken: made again from scratch
        steps = [[sys.executable, "-m", "venv", "--clear", str(venv_dir())]]
    else:
        steps = [[sys.executable, "-m", "venv", str(venv_dir())]]
    return steps + [
        [py, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", "--no-input", "pip"],
        [py, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", "--no-input", "piper-tts"],
    ]


HINTS = (
    (re.compile(r"ensurepip is not available|No module named venv|python3-venv", re.I),
     "This system needs python3-venv first: sudo apt install python3-venv, then Install again."),
    (re.compile(r"No matching distribution found for (onnxruntime|piper)|from versions: none", re.I),
     "There is no Piper build for this computer (onnxruntime has none for 32-bit ARM or this Python). "
     "A 64-bit system works, or a voice server in the same settings."),
    (re.compile(r"No space left on device", re.I), "The disk is full: Piper needs about 300 MB."),
    (re.compile(r"Could not fetch URL|Failed to establish a new connection|Name or service not known|"
                r"Temporary failure in name resolution|ProxyError|SSLError", re.I),
     "PyPI could not be reached: is this computer online?"),
)


def install_state() -> dict:
    with _install_lock:
        return {**{k: _install[k] for k in ("state", "error", "hint")}, "log": _install["log"][-12:]}


def install() -> dict:
    """Install Piper in BOT_DIR/piper/venv, in the background (a few
    minutes: onnxruntime is the big part)."""
    with _install_lock:
        if _install["state"] == "running":
            return {"ok": True, "running": True}
        _install.update(state="running", error="", hint="", log=[], started=time.time())
    threading.Thread(target=_run_install, daemon=True, name="piper-install").start()
    return {"ok": True, "started": True}


def _note(line: str) -> None:
    line = line.rstrip()
    if not line:
        return
    with _install_lock:
        _install["log"].append(line[:300])
        del _install["log"][:-200]


def _run_install() -> None:
    _mkdir(home())
    logfile = home() / "install.log"
    seen = []
    try:
        with open(logfile, "w", encoding="utf-8") as log:
            for step in _install_steps():
                _note("$ " + " ".join(Path(step[0]).name if i == 0 else a for i, a in enumerate(step)))
                log.write("$ " + " ".join(step) + "\n")
                with subprocess.Popen(step, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      stdin=subprocess.DEVNULL, cwd=str(home()), errors="replace") as proc:
                    for line in proc.stdout:
                        log.write(line)
                        seen.append(line)
                        del seen[:-400]
                        _note(line)
                if proc.returncode != 0:
                    raise RuntimeError(f"{Path(step[0]).name} stopped with code {proc.returncode}")
        forget()
        if runtime().get("kind") != "python":
            raise RuntimeError("Piper was installed but does not start")
        with _install_lock:
            _install["state"] = "done"
    except Exception as exc:  # noqa: BLE001
        text = "".join(seen)
        hint = next((h for rx, h in HINTS if rx.search(text)), "")
        with _install_lock:
            _install.update(state="error", error=f"Piper could not be installed: {exc}.", hint=hint)


# ---------------------------------------------------------------- the worker
class Worker:
    """One piper_worker.py process, asked one thing at a time."""

    def __init__(self, python: str):
        self.python = python
        self.proc: subprocess.Popen | None = None
        self.replies: queue.Queue = queue.Queue()
        self.version = ""
        self.lock = threading.Lock()
        self.last = 0.0
        self.next_id = 0
        self.loaded: set[str] = set()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _start(self) -> None:
        self.stop()  # what is left of a worker that died
        _mkdir(home())
        log_path = home() / "piper.log"
        if log_path.exists() and log_path.stat().st_size > 1_000_000:
            log_path.replace(home() / "piper.log.1")
        log = open(log_path, "ab")  # noqa: SIM115 (the child keeps it)
        try:
            self.proc = subprocess.Popen([self.python, "-u", str(WORKER)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, cwd=str(home()),
                                         env={**os.environ, "PYTHONUNBUFFERED": "1"})
        finally:
            log.close()
        self.replies = queue.Queue()
        self.loaded = set()
        threading.Thread(target=self._read, args=(self.proc, self.replies), daemon=True,
                         name="piper-reader").start()
        first = self._reply(START_TIMEOUT)
        if not first.get("ok"):
            self.stop()
            raise RuntimeError(first.get("error") or "Piper did not start")
        self.version = str(first.get("version") or "")

    @staticmethod
    def _read(proc: subprocess.Popen, replies: queue.Queue) -> None:
        out = proc.stdout
        try:
            while True:
                line = out.readline()
                if not line:
                    break
                try:
                    head = json.loads(line)
                except ValueError:
                    continue  # never happens: stdout only carries answers
                n = int(head.get("bytes") or 0)
                data = out.read(n) if n else b""
                if len(data) < n:
                    break
                replies.put((head, data))
        except (OSError, ValueError):
            pass
        finally:
            try:
                out.close()
            except OSError:
                pass
        replies.put(None)  # the worker stopped

    def _reply(self, timeout: float, rid=None) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self.stop()
                raise TimeoutError
            try:
                item = self.replies.get(timeout=left)
            except queue.Empty:
                continue
            if item is None:
                self.stop()
                raise RuntimeError(self._last_words())
            head, data = item
            if rid is not None and head.get("id") != rid:
                continue  # an answer to a request that timed out
            head["_data"] = data
            return head

    def _last_words(self) -> str:
        """Why the worker stopped, from the end of its log."""
        try:
            tail = (home() / "piper.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
        except OSError:
            tail = []
        return "Piper stopped" + (f": {tail[0][:200]}" if tail else "")

    def ask(self, req: dict, timeout: float) -> dict:
        with self.lock:
            if not self.alive():
                self._start()
            self.next_id += 1
            req = {**req, "id": self.next_id}
            try:
                self.proc.stdin.write(json.dumps(req).encode() + b"\n")
                self.proc.stdin.flush()
            except (OSError, ValueError) as exc:
                self.stop()
                raise RuntimeError("Piper stopped") from exc
            reply = self._reply(timeout, self.next_id)
            self.last = time.monotonic()
            if reply.get("ok") and req.get("model"):
                self.loaded.add(req["model"])
            return reply

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.wait(2)
            except subprocess.TimeoutExpired:
                pass


class Pool:
    """The one worker, started on first use and stopped when idle."""

    def __init__(self):
        self.worker: Worker | None = None
        self.lock = threading.Lock()
        self.reaper: threading.Thread | None = None
        self.quit = threading.Event()

    def get(self, python: str) -> Worker:
        with self.lock:
            if self.worker is None or self.worker.python != python:
                if self.worker:
                    self.worker.stop()
                self.worker = Worker(python)
            if self.reaper is None or not self.reaper.is_alive():
                self.quit = threading.Event()
                self.reaper = threading.Thread(target=self._reap, args=(self.quit,), daemon=True,
                                               name="piper-reaper")
                self.reaper.start()
            return self.worker

    def _reap(self, quit_: threading.Event) -> None:
        while not quit_.wait(min(60, IDLE_STOP / 4)):
            with self.lock:
                w = self.worker
            if w is None:
                return
            if w.alive() and w.last and time.monotonic() - w.last > IDLE_STOP and w.lock.acquire(blocking=False):
                try:
                    w.stop()
                finally:
                    w.lock.release()

    def drop(self, model: str) -> None:
        """A voice was removed: the worker forgets it (restarting is simplest)."""
        with self.lock:
            w = self.worker
        if w and model in w.loaded:
            with w.lock:
                w.stop()

    def stop(self) -> None:
        with self.lock:
            w, self.worker = self.worker, None
            self.quit.set()
            self.reaper = None
        if w:
            with w.lock:
                w.stop()

    def pid(self) -> int | None:
        w = self.worker
        return w.proc.pid if w and w.alive() else None


WORKER_POOL = Pool()


# ---------------------------------------------------------------- saying something
def _say_command(binary: str, text: str, model: Path, speaker, length_scale) -> bytes:
    """A compiled piper: one run per sentence."""
    with tempfile.TemporaryDirectory(prefix="mav-piper-") as tmp:
        wav = Path(tmp) / "say.wav"
        cmd = [binary, "-m", str(model), "-c", f"{model}.json", "-f", str(wav)]
        if speaker is not None:
            cmd += ["-s", str(int(speaker))]
        if length_scale is not None:
            cmd += ["--length_scale", f"{float(length_scale):.3f}"]
        r = subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True, timeout=SAY_TIMEOUT,
                           cwd=str(Path(binary).parent))
        if r.returncode != 0 or not wav.is_file():
            last = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
            raise RuntimeError("piper failed" + (f": {last[0][:200]}" if last else ""))
        return wav.read_bytes()


def speaker_id(voice: dict, speaker: str | int | None) -> int | None:
    """The number Piper wants for a speaker named in the voice's list."""
    if not voice.get("speakers"):
        return None
    ids = voice.get("speaker_ids") or {}
    if speaker in (None, ""):
        speaker = voice.get("man_speaker") or ""
    if isinstance(speaker, str) and speaker in ids:
        return int(ids[speaker])
    try:
        n = int(speaker)
    except (TypeError, ValueError):
        return None
    return n if n in ids.values() else None


def say(text: str, key: str, speaker: str | int | None = None, speed: float = 1.0) -> tuple[bytes, str] | dict:
    """WAV of `text` in the voice `key`, or {"error": …}."""
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if not text:
        return {"error": "Nothing to say."}
    voice = find(key)
    if not voice:
        return {"error": f"The Piper voice {key} is not on this computer."}
    rt = runtime()
    if not rt.get("kind"):
        return {"error": "Piper is not installed. Settings → General → Mav's voice → Install."}
    model = voices_dir() / f"{key}.onnx"
    sid = speaker_id(voice, speaker)
    speed = min(2.0, max(0.5, float(speed or 1.0)))
    # Piper's speed is the length of each sound: the voice's own, shorter to go faster.
    length = None if abs(speed - 1.0) < 0.01 else round(voice["length_scale"] / speed, 3)
    try:
        if rt["kind"] == "command":
            return _say_command(rt["bin"], text, model, sid, length), "audio/wav"
        reply = WORKER_POOL.get(rt["python"]).ask(
            {"op": "say", "text": text, "model": str(model), "speaker": sid, "length_scale": length}, SAY_TIMEOUT)
    except (TimeoutError, subprocess.TimeoutExpired):
        return {"error": "Piper took too long to answer."}
    except (OSError, RuntimeError) as exc:
        return {"error": str(exc) or "Piper stopped."}
    if not reply.get("ok"):
        return {"error": f"Piper could not say it: {reply.get('error') or 'no reason given'}."}
    data = reply.get("_data") or b""
    if not data.startswith(b"RIFF"):
        return {"error": "Piper sent no usable audio."}
    return data, "audio/wav"


def warm(key: str) -> None:
    """Start the worker and load a voice, in the background, so the first
    sentence comes quickly."""
    voice = find(key)
    rt = runtime()
    if not voice or rt.get("kind") != "python":
        return
    model = str(voices_dir() / f"{key}.onnx")
    w = WORKER_POOL.get(rt["python"])
    if w.alive() and model in w.loaded:
        return

    def go():
        try:
            w.ask({"op": "load", "model": model}, SAY_TIMEOUT)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=go, daemon=True, name="piper-warm").start()


# ---------------------------------------------------------------- ready by itself
AUTO_RETRY = 10 * 60  # after a failure, Mav tries again this long after
AUTO_WAIT = 45 * 60  # the longest an install or a download is waited for
_auto = {"state": "idle", "lang": "", "key": "", "step": "", "error": "", "hint": "", "at": 0.0}
_auto_lock = threading.Lock()


def auto_enabled() -> bool:
    return os.environ.get("MAV_PIPER_AUTO", "1").strip().lower() not in ("0", "no", "off", "false")


def family(lang: str) -> str:
    return str(lang or "").replace("-", "_").split("_")[0].lower()


def voice_for(fam: str) -> str:
    """The voice Mav fetches for a language by itself: its suggestion (a
    man's voice), else the best of the Piper list for it, else ""."""
    if fam in SUGGESTED:
        return SUGGESTED[fam]
    # A man's voice first, then medium quality (natural and quick), then low.
    order = {"medium": 0, "low": 1, "high": 2, "x_low": 3}
    voices = sorted((v for v in catalog(wait=True)["voices"].values() if v["family"] == fam),
                    key=lambda v: (not v["man"], order.get(v["quality"], 4), _rank(v)))
    return voices[0]["key"] if voices else ""


def prepare(lang: str = "") -> dict:
    """Get Piper ready to speak `lang` ("fr", "fr-FR"…), in the background:
    install it if it is not there, then fetch a voice of that language.
    Without a language, only Piper itself. Says how far it is (progress())."""
    fam = family(lang)
    rt = runtime()
    have = next((v for v in installed() if v["family"] == fam), None) if fam else None
    if rt.get("kind") and (have or not fam):
        return {"state": "ready", "lang": fam, "key": have["key"] if have else ""}
    with _auto_lock:
        running = _auto["state"] == "running"
        failed = (_auto["state"] == "error" and _auto["lang"] == fam
                  and time.time() - _auto["at"] < AUTO_RETRY)
        if not running and not failed:
            if not auto_enabled():
                return {"state": "off", "lang": fam, "install": install_state()["state"]}
            _auto.update(state="running", lang=fam, key="", step="", error="", hint="", at=time.time())
            threading.Thread(target=_auto_run, args=(fam,), daemon=True, name="piper-auto").start()
    return progress()


def progress() -> dict:
    """How far Mav is in getting Piper ready by itself: {"state":
    "idle"|"installing"|"downloading"|"ready"|"failed", "lang", "key",
    "done", "total", "error", "hint"}."""
    with _auto_lock:
        a = dict(_auto)
    out = {"lang": a["lang"], "key": a["key"], "error": a["error"], "hint": a["hint"], "done": 0, "total": 0}
    if a["state"] == "running" and a["step"] == "voice" and a["key"]:
        d = downloads().get(a["key"]) or {}
        out.update(state="downloading", done=d.get("done", 0), total=d.get("total", 0))
    elif a["state"] == "running":
        out["state"] = "installing"
    else:
        out["state"] = {"error": "failed", "done": "ready"}.get(a["state"], "idle")
    return out


class _NotReady(Exception):
    def __init__(self, error: str, hint: str = ""):
        super().__init__(error)
        self.hint = hint


def _wait(done, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if done():
            return True
        time.sleep(0.25)
    return done()


def _auto_step(step: str, key: str = "") -> None:
    with _auto_lock:
        _auto.update(step=step, key=key)


def _auto_run(fam: str) -> None:
    try:
        if not runtime().get("kind"):
            _auto_step("install")
            install()
            _wait(lambda: install_state()["state"] != "running", AUTO_WAIT)
            st = install_state()
            forget()
            if not runtime().get("kind"):
                raise _NotReady(st["error"] or "Piper could not be installed.", st["hint"])
        key = ""
        if fam:
            have = next((v for v in installed() if v["family"] == fam), None)
            key = have["key"] if have else voice_for(fam)
            if not key:
                raise _NotReady(f"Piper has no voice for this language ({fam}).")
            if not have:
                _auto_step("voice", key)
                res = download(key)
                if not res.get("ok"):
                    raise _NotReady(res.get("error") or "The voice could not be downloaded.")
                if not res.get("already"):
                    _wait(lambda: (downloads().get(key) or {}).get("state") != "running", AUTO_WAIT)
                    d = downloads().get(key) or {}
                    if d.get("state") != "done" or not find(key):
                        raise _NotReady(d.get("error") or "The voice could not be downloaded.")
        with _auto_lock:
            _auto.update(state="done", key=key, at=time.time())
        if key:
            warm(key)
    except Exception as exc:  # noqa: BLE001
        with _auto_lock:
            _auto.update(state="error", error=str(exc), hint=getattr(exc, "hint", ""), at=time.time())


def state() -> dict:
    """All of it, for Settings."""
    rt = runtime()
    shown = {k: rt[k] for k in ("kind", "source", "version") if k in rt}
    if rt.get("kind"):
        shown["where"] = rt.get("bin") or rt.get("python")
    cat = catalog()
    return {
        "runtime": shown,
        "install": install_state(),
        "installed": [{k: v for k, v in x.items() if k not in ("speaker_ids", "length_scale")} for x in installed()],
        "catalog": [{k: v for k, v in x.items() if k != "files"} for x in sorted(cat["voices"].values(), key=_rank)],
        "catalog_source": cat["source"],
        "catalog_loading": cat["loading"],
        "catalog_error": cat["error"],
        "downloads": downloads(),
        "auto": {**progress(), "on": auto_enabled()},
        "suggested": SUGGESTED,
        "languages": LANGUAGES,
        "dir": str(voices_dir()),
    }


__all__ = ['KEY_RE', 'LANGUAGES', 'MEN', 'SUGGESTED', 'WORKER_POOL', 'auto_enabled', 'catalog', 'download',
           'downloads', 'family', 'find', 'forget', 'install', 'install_state', 'installed', 'prepare', 'progress',
           'remove', 'runtime', 'say', 'speaker_id', 'state', 'voice_for', 'voices_dir', 'warm']
