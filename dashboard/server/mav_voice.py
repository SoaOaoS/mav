"""Voice: who says Mav's spoken answers, and who writes down what you say.

Mav's voice (the "engine") is one of:
  piper    Piper, on this computer (mav_piper.py): offline, one voice per
           language. The default: Mav installs it and fetches a man's
           voice of the app's language by itself;
  server   a voice server;
  browser  the browser's own voice (assets/js/voice.js), only when chosen
           (or while Piper cannot speak).
Speech recognition is the browser's, or a transcription server's. Every
part is optional. A voice server speaks the OpenAI audio API:

    POST {base}/audio/speech          {model, voice, input, speed} -> audio
    POST {base}/audio/transcriptions  multipart: file, model -> {text}

That is OpenAI itself, or a server on your own machine: Kokoro-FastAPI,
openedai-speech (Piper voices), LocalAI, Speaches (faster-whisper).

The settings (no secret) are in BOT_DIR/voice.json; the key, like the
model provider's, in the server env file (MAV_VOICE_API_KEY). With the
OpenAI address and no key of its own, the provider's OpenAI key is used.
A voice.json without an engine (written before Piper) keeps meaning
"the server, if one is set up", else Piper.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

import mav_core
import mav_piper
import mav_provider

KEY_ENV = "MAV_VOICE_API_KEY"
TEXT_MAX = 1200  # one sentence or a few at a time: the app sends them as they come
AUDIO_MAX = 12 * 1024 * 1024
NAME_RE = re.compile(r"^[A-Za-z0-9_.:+-]{1,80}$")

PRESETS = {
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "speech_model": "gpt-4o-mini-tts",
        "voice": "onyx",
        "transcribe_model": "gpt-4o-mini-transcribe",
        # Deeper first: onyx, ash, echo, ballad and fable are men's voices.
        "voices": ["onyx", "ash", "echo", "ballad", "fable", "verse", "alloy", "sage", "coral", "nova", "shimmer"],
    },
    "kokoro": {
        "label": "Kokoro, on your machine",
        "base_url": "http://localhost:8880/v1",
        "speech_model": "kokoro",
        "voice": "am_michael",
        "transcribe_model": "",
        "voices": ["am_michael", "am_adam", "am_eric", "am_liam", "am_onyx", "bm_george", "bm_lewis",
                   "bm_daniel", "em_alex", "ff_siwis"],
    },
}
DEFAULTS = {"base_url": "", "speech_model": "", "voice": "", "speed": 1.0, "transcribe_model": ""}
ENGINES = ("browser", "piper", "server")
# How Mav sounds, for the models that take a description (gpt-4o-mini-tts).
STYLE = ("A warm, calm man's voice, friendly and relaxed, at a natural pace, "
         "like a helpful friend talking on the phone.")


def _file():
    return mav_core.BOT_DIR / "voice.json"


def _settings() -> dict:
    data = mav_core.read_json(_file(), {})
    return {**DEFAULTS, **(data if isinstance(data, dict) else {})}


def _is_openai(base: str) -> bool:
    return urllib.parse.urlparse(base).hostname == "api.openai.com"


def _key(cfg: dict) -> tuple[str, str]:
    """The key to send, and where it comes from ("voice", "provider", "")."""
    env = mav_provider.read_env(mav_core.ENV_SERVER)
    if env.get(KEY_ENV):
        return env[KEY_ENV], "voice"
    if _is_openai(cfg.get("base_url", "")) and env.get("OPENAI_API_KEY"):
        return env["OPENAI_API_KEY"], "provider"
    return "", ""


def _server_speaks(cfg: dict) -> bool:
    return bool(cfg["base_url"] and cfg["speech_model"] and cfg["voice"])


VERSION = 2  # voice.json written since Piper is the default


def _engine(cfg: dict) -> str:
    """Who speaks: the one chosen in Settings, else a voice server set up
    before Piper came, else Piper. "Browser" saved by an older Mav (when it
    was the default) is not a choice: Piper takes over."""
    e = cfg.get("engine")
    if e in ENGINES and not (e == "browser" and _version(cfg) < VERSION):
        return e
    return "server" if _server_speaks(cfg) else "piper"


def _version(cfg: dict) -> int:
    try:
        return int(cfg.get("v") or 1)
    except (TypeError, ValueError):
        return 1


def _write(cfg: dict) -> None:
    mav_core.write_json(_file(), {**cfg, "v": VERSION})


def _family(lang: str) -> str:
    return str(lang or "").replace("-", "_").split("_")[0].lower()


def _piper_choices(cfg: dict) -> dict:
    p = cfg.get("piper") if isinstance(cfg.get("piper"), dict) else {}
    v = p.get("voices") if isinstance(p.get("voices"), dict) else {}
    return {k: c for k, c in v.items() if isinstance(c, dict) and c.get("key")}


def _piper_voice(cfg: dict, lang: str, voices: list | None = None) -> tuple[dict, str] | None:
    """The installed Piper voice for a language, and its speaker: the one
    chosen in Settings, else the best one there is (a man's first). Without
    a language: the first chosen, else the first installed."""
    voices = mav_piper.installed() if voices is None else voices
    if not voices:
        return None
    chosen = _piper_choices(cfg)

    def pick(fam):
        c = chosen.get(fam) or {}
        v = next((x for x in voices if x["key"] == c.get("key")), None)
        if v:
            return v, str(c.get("speaker") or "")
        v = next((x for x in voices if x["family"] == fam), None)  # installed() puts men's voices first
        return (v, "") if v else None

    fam = _family(lang)
    if fam:
        return pick(fam)
    for f in chosen:
        if r := pick(f):
            return r
    return voices[0], ""


def _label(v: dict, speaker: str) -> str:
    sid = mav_piper.speaker_id(v, speaker)
    names = {i: n for n, i in (v.get("speaker_ids") or {}).items()}
    return str(names.get(sid, v["name"])).replace("_", " ").title() if sid is not None else v["name"]


def _piper_summary(cfg: dict) -> dict:
    """What Piper can say: {"ready", "langs", "voices": {lang: label}, "voice"}."""
    voices = mav_piper.installed()
    ready = bool(voices) and bool(mav_piper.runtime().get("kind"))
    langs = sorted({v["family"] for v in voices if v["family"]})
    labels, keys = {}, {}
    for fam in langs:
        if picked := _piper_voice(cfg, fam, voices):
            labels[fam] = _label(*picked)
            keys[fam] = picked[0]["key"]
    first = _piper_voice(cfg, "", voices)
    return {"ready": ready, "langs": langs, "voices": labels, "keys": keys, "voice": _label(*first) if first else ""}


def get_settings() -> dict:
    cfg = _settings()
    _, source = _key(cfg)
    base = cfg["base_url"]
    engine = _engine(cfg)
    piper = _piper_summary(cfg) if engine == "piper" else None
    speaks = piper["ready"] if piper else engine == "server" and _server_speaks(cfg)
    return {
        **{k: cfg[k] for k in DEFAULTS},
        "engine": engine,
        "speaks": speaks,
        "listens": bool(base and cfg["transcribe_model"]),
        "has_key": source == "voice",
        "uses_provider_key": source == "provider",
        "presets": PRESETS,
        "piper": {**(piper or {}), "chosen": _piper_choices(cfg)},
    }


def status(warm: str = "", lang: str = "") -> dict:
    """What a member's app needs to know: who speaks, in which languages,
    and whether the server listens. `lang`: the app's language; when Piper
    cannot speak it yet, Mav gets it ready (installs Piper, fetches a voice)
    and `preparing` says how far it is. With `warm` (a language, implies
    `lang`), Piper also loads that voice now, so the first sentence comes
    quickly."""
    cfg = _settings()
    engine = _engine(cfg)
    out = {"speaks": False, "listens": bool(cfg["base_url"] and cfg["transcribe_model"]), "voice": "",
           "engine": engine}
    if engine == "server" and _server_speaks(cfg):
        out.update(speaks=True, voice=cfg["voice"])
    elif engine == "piper":
        p = _piper_summary(cfg)
        out.update(speaks=p["ready"], voice=p["voice"] if p["ready"] else "", langs=p["langs"],
                   voices=p["voices"] if p["ready"] else {})
        fam = _family(lang or warm)
        if not p["ready"] or (fam and fam not in p["langs"]):
            out["preparing"] = mav_piper.prepare(fam)
        if p["ready"] and warm and (picked := _piper_voice(cfg, warm)):
            mav_piper.warm(picked[0]["key"])
    return out


def prepare_at_start() -> None:
    """At start: when Piper speaks for Mav but is not installed yet, install
    it now (with a voice in the system's language), so it is there when the
    app first asks."""
    try:
        if _engine(_settings()) != "piper" or not mav_piper.auto_enabled():
            return
        lang = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
        fam = _family(lang.split(".")[0])
        mav_piper.prepare("" if fam in ("c", "posix") else fam)
    except Exception as exc:  # noqa: BLE001
        print(f"[mav web] getting Piper ready: failed ({exc})", flush=True)


SERVER_KEYS = ("base_url", "speech_model", "voice", "transcribe_model", "speed", "api_key")


def save_settings(payload: dict) -> dict:
    """Save Mav's voice: `engine`, and the voice server's settings when any
    of them is given (all of them together: a missing one is emptied)."""
    cfg = _settings()
    if "engine" in payload:
        engine = str(payload.get("engine") or "")
        if engine not in ENGINES:
            return {"ok": False, "error": "Mav's voice is the browser's, Piper or a voice server."}
        cfg["engine"] = engine
    if any(k in payload for k in SERVER_KEYS):
        res = _server_settings(payload)
        if not res.get("ok"):
            return res
        cfg.update(res["settings"])
    _write(cfg)
    return {"ok": True, **get_settings()}


def _server_settings(payload: dict) -> dict:
    base = str(payload.get("base_url") or "").strip().rstrip("/")
    if base:
        u = urllib.parse.urlparse(base)
        if u.scheme not in ("http", "https") or not u.netloc:
            return {"ok": False, "error": "The voice server address starts with http:// or https://."}
    out = {"base_url": base}
    for k in ("speech_model", "voice", "transcribe_model"):
        v = str(payload.get(k) or "").strip()
        if v and not NAME_RE.match(v):
            return {"ok": False, "error": f"That {k.replace('_', ' ')} name has characters Mav does not expect."}
        out[k] = v
    try:
        out["speed"] = round(min(2.0, max(0.5, float(payload.get("speed") or 1.0))), 2)
    except (TypeError, ValueError):
        return {"ok": False, "error": "The speed is a number between 0.5 and 2."}
    if base and not out["speech_model"] and not out["transcribe_model"]:
        return {"ok": False, "error": "Give a voice model, a transcription model, or both."}
    if out["speech_model"] and not out["voice"]:
        return {"ok": False, "error": "Choose a voice for the voice model."}
    key = payload.get("api_key")
    if key is not None:  # None keeps the key; "" removes it
        key = str(key).strip()
        if any(c.isspace() for c in key):
            return {"ok": False, "error": "A key has no spaces."}
        mav_provider.set_env(mav_core.ENV_SERVER, {KEY_ENV: key})
    return {"ok": True, "settings": out}


# ---------------------------------------------------------------- Piper
def piper_state() -> dict:
    """Piper for Settings: is it installed, the voices here and to fetch,
    which one speaks each language."""
    cfg = _settings()
    return {**mav_piper.state(), "engine": _engine(cfg), "chosen": _piper_choices(cfg),
            **{k: v for k, v in _piper_summary(cfg).items() if k != "voice"}}


def piper_use(payload: dict) -> dict:
    """Choose the voice (and its speaker) Mav speaks a language with."""
    key = str(payload.get("key") or "")
    voice = mav_piper.find(key)
    if not voice:
        return {"ok": False, "error": "Download that voice first."}
    fam = _family(payload.get("lang") or voice["family"])
    if fam != voice["family"]:
        return {"ok": False, "error": "That voice speaks another language."}
    speaker = str(payload.get("speaker") or "")
    if speaker and speaker not in voice["speakers"]:
        return {"ok": False, "error": "That voice has no speaker by that name."}
    cfg = _settings()
    piper = cfg.get("piper") if isinstance(cfg.get("piper"), dict) else {}
    piper["voices"] = {**_piper_choices(cfg), fam: {"key": key, "speaker": speaker}}
    cfg["piper"] = piper
    if payload.get("engine", True):
        cfg["engine"] = "piper"  # choosing a Piper voice means: Piper speaks
    _write(cfg)
    mav_piper.warm(key)
    return {"ok": True, **piper_state()}


def piper_install() -> dict:
    return mav_piper.install()


def piper_download(key: str) -> dict:
    return mav_piper.download(str(key or ""))


def piper_remove(key: str) -> dict:
    key = str(key or "")
    res = mav_piper.remove(key)
    if res.get("ok"):
        cfg = _settings()
        chosen = _piper_choices(cfg)
        kept = {f: c for f, c in chosen.items() if c.get("key") != key}
        if kept != chosen:
            cfg["piper"] = {**(cfg.get("piper") or {}), "voices": kept}
            _write(cfg)
    return res


def _request(path: str, cfg: dict, data: bytes, ctype: str, timeout: float):
    key, _ = _key(cfg)
    req = urllib.request.Request(f"{cfg['base_url']}/{path}", data=data, method="POST")
    req.add_header("Content-Type", ctype)
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 (an address the owner chose)


def _why(exc: Exception) -> str:
    """A failure of the voice server, in words."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            detail = json.loads(exc.read().decode("utf-8", "replace"))
            msg = (detail.get("error") or {}).get("message") if isinstance(detail.get("error"), dict) \
                else detail.get("error") or detail.get("detail")
        except Exception:  # noqa: BLE001
            msg = ""
        if exc.code in (401, 403):
            return "The voice server refused the key."
        return f"The voice server said no ({exc.code}){': ' + str(msg)[:200] if msg else ''}."
    return "The voice server does not answer. Check its address in Settings → Voice."


def _rate(rate) -> float:
    try:
        return min(2.0, max(0.5, float(rate or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def speech(text: str, lang: str = "", rate: float = 1.0) -> tuple[bytes, str] | dict:
    """Audio for `text` (bytes and their type), or {"error": …}. `lang` picks
    Piper's voice; `rate` is the speed chosen on the device (1 = normal)."""
    cfg = _settings()
    engine = _engine(cfg)
    if engine == "piper":
        picked = _piper_voice(cfg, lang)
        if not picked:
            fam = _family(lang)
            return {"error": f"No Piper voice for this language{f' ({fam})' if fam else ''}. "
                             "Settings → General → Mav's voice."}
        voice, speaker = picked
        return mav_piper.say(text, voice["key"], speaker, speed=_rate(rate))
    if engine != "server" or not _server_speaks(cfg):
        return {"error": "No voice server: the app uses the browser's voice."}
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if not text:
        return {"error": "Nothing to say."}
    body = {"model": cfg["speech_model"], "voice": cfg["voice"], "input": text,
            "response_format": "mp3", "speed": round(min(2.0, max(0.5, cfg["speed"] * _rate(rate))), 2)}
    if cfg["speech_model"].startswith("gpt-4o"):
        body["instructions"] = STYLE
    try:
        with _request("audio/speech", cfg, json.dumps(body).encode(), "application/json", 45) as r:
            audio = r.read(AUDIO_MAX + 1)
            ctype = r.headers.get("Content-Type", "audio/mpeg").split(";")[0].strip()
    except Exception as exc:  # noqa: BLE001
        return {"error": _why(exc)}
    if len(audio) > AUDIO_MAX or not audio:
        return {"error": "The voice server sent no usable audio."}
    if not ctype.startswith("audio/"):
        ctype = "audio/mpeg"
    return audio, ctype


EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav"}


def transcribe(audio: bytes, mime: str = "audio/webm", lang: str = "") -> dict:
    """What was said in `audio`: {"text": …} or {"error": …}."""
    cfg = _settings()
    if not (cfg["base_url"] and cfg["transcribe_model"]):
        return {"error": "No transcription server: the app uses the browser's speech recognition."}
    if not audio or len(audio) > AUDIO_MAX:
        return {"error": "That recording is empty or too long."}
    mime = (mime or "audio/webm").split(";")[0].strip().lower()
    fields = {"model": cfg["transcribe_model"], "response_format": "json"}
    lang = (lang or "").split("-")[0].lower()
    if re.fullmatch(r"[a-z]{2}", lang):
        fields["language"] = lang
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="speech.'
                 f'{EXT.get(mime, "webm")}"\r\nContent-Type: {mime}\r\n\r\n'.encode() + audio + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    try:
        with _request("audio/transcriptions", cfg, b"".join(parts),
                      f"multipart/form-data; boundary={boundary}", 60) as r:
            raw = r.read(1024 * 1024).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return {"error": _why(exc)}
    try:
        text = json.loads(raw).get("text", "")
    except (ValueError, AttributeError):
        text = raw  # response_format ignored: plain text
    return {"text": " ".join(str(text or "").split())}


__all__ = ['AUDIO_MAX', 'DEFAULTS', 'ENGINES', 'KEY_ENV', 'PRESETS', 'STYLE', 'TEXT_MAX', 'get_settings',
           'piper_download', 'piper_install', 'piper_remove', 'piper_state', 'piper_use', 'prepare_at_start',
           'save_settings', 'speech', 'status', 'transcribe']
