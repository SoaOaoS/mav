"""Voice: Mav's spoken answers said by a voice server, and what you say
written down by a transcription server.

Both are optional. Without them the web app talks with the browser's own
voice and speech recognition (assets/js/voice.js), which needs no setup.
A voice server speaks the OpenAI audio API:

    POST {base}/audio/speech          {model, voice, input, speed} -> audio
    POST {base}/audio/transcriptions  multipart: file, model -> {text}

That is OpenAI itself, or a server on your own machine: Kokoro-FastAPI,
openedai-speech (Piper voices), LocalAI, Speaches (faster-whisper).

The settings (no secret) are in BOT_DIR/voice.json; the key, like the
model provider's, in the server env file (MAV_VOICE_API_KEY). With the
OpenAI address and no key of its own, the provider's OpenAI key is used.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

import mav_core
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


def get_settings() -> dict:
    cfg = _settings()
    _, source = _key(cfg)
    base = cfg["base_url"]
    return {
        **{k: cfg[k] for k in DEFAULTS},
        "speaks": bool(base and cfg["speech_model"] and cfg["voice"]),
        "listens": bool(base and cfg["transcribe_model"]),
        "has_key": source == "voice",
        "uses_provider_key": source == "provider",
        "presets": PRESETS,
    }


def status() -> dict:
    """What a member's app needs to know: can the server speak, listen."""
    s = get_settings()
    return {"speaks": s["speaks"], "listens": s["listens"], "voice": s["voice"] if s["speaks"] else ""}


def save_settings(payload: dict) -> dict:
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
    mav_core.write_json(_file(), out)
    return {"ok": True, **get_settings()}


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


def speech(text: str) -> tuple[bytes, str] | dict:
    """Audio for `text` (bytes and their type), or {"error": …}."""
    cfg = _settings()
    if not (cfg["base_url"] and cfg["speech_model"] and cfg["voice"]):
        return {"error": "No voice server: the app uses the browser's voice."}
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if not text:
        return {"error": "Nothing to say."}
    body = {"model": cfg["speech_model"], "voice": cfg["voice"], "input": text,
            "response_format": "mp3", "speed": cfg["speed"]}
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


__all__ = ['AUDIO_MAX', 'DEFAULTS', 'KEY_ENV', 'PRESETS', 'STYLE', 'TEXT_MAX', 'get_settings', 'save_settings',
           'speech', 'status', 'transcribe']
