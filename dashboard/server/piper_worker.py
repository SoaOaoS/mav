"""Mav's Piper worker: keeps voices loaded and turns text into WAV.

mav_piper.py starts it with the Python that has Piper installed (often a
virtualenv of its own), so the Mav server itself stays standard library
only. It uses nothing from Mav.

The worker first writes one line saying whether Piper loaded:

    {"ok": true, "ready": true, "version": "1.9.0", "api": "config"}
    {"ok": false, "error": "Piper is not installed in this Python (…)"}

Then it reads one JSON request per line on stdin and answers each with one
JSON line, followed by the WAV itself when there is one:

    {"id": 7, "op": "say", "text": "Bonjour.", "model": "/…/fr_FR-tom-medium.onnx",
     "speaker": null, "length_scale": 1.0}
    -> {"id": 7, "ok": true, "bytes": 52344, "rate": 22050}\\n<52344 bytes of WAV>
    -> {"id": 7, "ok": false, "error": "…"}\\n

    {"id": 8, "op": "load", "model": "…"}  loads a voice ahead of time
    -> {"id": 8, "ok": true}

Stdout carries only answers: anything a library prints (Python or C) goes
to stderr, which Mav writes to piper.log. The worker stops when stdin
closes, so it never outlives the server that started it.
"""

from __future__ import annotations

import io
import json
import os
import sys
import wave
from collections import OrderedDict

KEEP = 2  # voices kept loaded: one per language you talk in, about 100 MB each


def answers():
    """The real stdout, for answers only. File descriptor 1 is pointed at
    stderr, so a stray print (or espeak-ng writing to it) cannot break the
    stream."""
    fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(fd, "wb", buffering=0)


def import_piper():
    """The Piper package: piper_tts since 1.9, piper before."""
    try:
        import piper_tts as piper  # noqa: PLC0415
    except ImportError:
        import piper  # noqa: PLC0415
    return piper


def piper_version() -> str:
    try:
        from importlib.metadata import version  # noqa: PLC0415

        return version("piper-tts")
    except Exception:  # noqa: BLE001
        return ""


class Voices:
    """Loaded voices, the most recently used last."""

    def __init__(self, piper):
        self.piper = piper
        self.loaded: OrderedDict[str, object] = OrderedDict()

    def get(self, model: str):
        if model in self.loaded:
            self.loaded.move_to_end(model)
            return self.loaded[model]
        if not os.path.isfile(model) or not os.path.isfile(model + ".json"):
            raise FileNotFoundError(f"This voice is not on the computer: {os.path.basename(model)}")
        voice = self.piper.PiperVoice.load(model, config_path=model + ".json", use_cuda=False)
        self.loaded[model] = voice
        while len(self.loaded) > KEEP:
            self.loaded.popitem(last=False)
        return voice

    def say(self, req: dict) -> tuple[bytes, int]:
        voice = self.get(str(req["model"]))
        text = str(req.get("text") or "")
        speaker = req.get("speaker")
        speaker = int(speaker) if speaker is not None else None
        length = req.get("length_scale")
        length = float(length) if length is not None else None
        buf = io.BytesIO()
        wav = wave.open(buf, "wb")
        try:
            if hasattr(voice, "synthesize_wav"):
                # Piper 1.3 and later: the settings travel in a SynthesisConfig.
                config = self.piper.SynthesisConfig(speaker_id=speaker, length_scale=length)
                voice.synthesize_wav(text, wav, syn_config=config)
            else:
                # Piper 1.2: synthesize() writes the WAV and takes them as arguments.
                voice.synthesize(text, wav, speaker_id=speaker, length_scale=length)
        except BaseException:
            try:
                wav.close()
            except wave.Error:
                pass  # nothing was written: the error that matters is Piper's
            raise
        wav.close()
        data = buf.getvalue()
        with wave.open(io.BytesIO(data), "rb") as check:
            rate = check.getframerate()
        return data, rate


def send(out, header: dict, data: bytes = b"") -> None:
    out.write(json.dumps(header).encode() + b"\n" + data)


def main() -> int:
    out = answers()
    try:
        piper = import_piper()
        piper.PiperVoice  # noqa: B018 (a package named piper that is not Piper fails here)
    except Exception as exc:  # noqa: BLE001
        send(out, {"ok": False, "error": f"Piper is not installed in this Python ({exc})."})
        return 3
    voices = Voices(piper)
    send(out, {"ok": True, "ready": True, "version": piper_version(),
               "api": "config" if hasattr(piper, "SynthesisConfig") else "args"})
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        rid = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            op = req.get("op", "say")
            if op == "load":
                voices.get(str(req["model"]))
                send(out, {"id": rid, "ok": True})
            elif op == "say":
                data, rate = voices.say(req)
                send(out, {"id": rid, "ok": True, "bytes": len(data), "rate": rate}, data)
            else:
                send(out, {"id": rid, "ok": False, "error": f"Unknown request: {op}"})
        except Exception as exc:  # noqa: BLE001
            print(f"piper_worker: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            send(out, {"id": rid, "ok": False, "error": str(exc)[:300] or type(exc).__name__})
    return 0


if __name__ == "__main__":
    sys.exit(main())
