"""A fake Piper for the tests: a real virtualenv whose `piper_tts` (or older
`piper`) package makes a short tone instead of speech, voice files, and a
fake Piper voice list served over HTTP.

The fake writes what it was asked to $FAKE_PIPER_LOG, one JSON line per
call, and misbehaves on purpose for a few words:
  boom   raises (a synthesis error)
  crash  exits at once (the worker dies)
  slow   sleeps 30 s (a timeout)
  noise  prints to stdout and writes to file descriptor 1 (stray output)
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

VERSION = "9.9.9"

NEW_API = r'''
import json, math, os, struct, sys, time

print("fake piper_tts imported")  # stray stdout while loading: harmless


def _log(**kw):
    path = os.environ.get("FAKE_PIPER_LOG")
    if path:
        with open(path, "a") as f:
            f.write(json.dumps(kw) + "\n")


class SynthesisConfig:
    def __init__(self, speaker_id=None, length_scale=None, noise_scale=None, noise_w_scale=None,
                 normalize_audio=True, volume=1.0, sentence_silence=0.0):
        self.speaker_id = speaker_id
        self.length_scale = length_scale


class _Config:
    def __init__(self, d):
        self.sample_rate = d["audio"]["sample_rate"]
        self.num_speakers = d.get("num_speakers", 1)


def _act(text):
    if text == "boom":
        raise RuntimeError("the model broke")
    if text == "crash":
        os._exit(9)
    if text == "slow":
        time.sleep(30)
    if text == "noise":
        print("garbage on stdout")
        os.write(1, b"garbage on fd 1\n")


def _tone(wav, rate, text, length_scale):
    wav.setframerate(rate)
    wav.setsampwidth(2)
    wav.setnchannels(1)
    n = int(rate * 0.01 * len(text) * (length_scale or 1.0))
    wav.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i / 9))) for i in range(n)))


class PiperVoice:
    @staticmethod
    def load(model_path, config_path=None, use_cuda=False, **kw):
        _log(op="load", model=os.path.basename(str(model_path)), config=os.path.basename(str(config_path)))
        with open(config_path or f"{model_path}.json") as f:
            v = PiperVoice()
            v.config = _Config(json.load(f))
        v.model = os.path.basename(str(model_path))
        return v

    def synthesize_wav(self, text, wav_file, syn_config=None, set_wav_format=True, include_alignments=False):
        _act(text)
        c = syn_config or SynthesisConfig()
        _log(op="say", api="config", text=text, model=self.model, speaker=c.speaker_id, length_scale=c.length_scale)
        _tone(wav_file, self.config.sample_rate, text, c.length_scale)
'''

# Piper 1.2: synthesize(text, wav_file, speaker_id=…, length_scale=…), no SynthesisConfig.
OLD_API = NEW_API.split("class SynthesisConfig:")[0].replace("fake piper_tts", "fake piper") + r'''
class _Config:
    def __init__(self, d):
        self.sample_rate = d["audio"]["sample_rate"]


class PiperVoice:
    @staticmethod
    def load(model_path, config_path=None, use_cuda=False):
        _log(op="load", model=os.path.basename(str(model_path)), config=os.path.basename(str(config_path)))
        with open(config_path or f"{model_path}.json") as f:
            v = PiperVoice()
            v.config = _Config(json.load(f))
        v.model = os.path.basename(str(model_path))
        return v

    def synthesize(self, text, wav_file, speaker_id=None, length_scale=None, noise_scale=None, noise_w=None,
                   sentence_silence=0.0):
        _act(text)
        _log(op="say", api="args", text=text, model=self.model, speaker=speaker_id, length_scale=length_scale)
        _tone(wav_file, self.config.sample_rate, text, length_scale)
''' + NEW_API[NEW_API.index("def _act(text):"):NEW_API.index("class PiperVoice:")]

# A compiled piper (the older C++ release): text on stdin, flags as Piper's.
CLI = r'''
import argparse, io, json, math, os, struct, sys, wave
p = argparse.ArgumentParser()
p.add_argument("-m"); p.add_argument("-c"); p.add_argument("-f"); p.add_argument("-s", type=int)
p.add_argument("--length_scale", type=float)
a = p.parse_args()
text = sys.stdin.read().strip()
path = os.environ.get("FAKE_PIPER_LOG")
if path:
    with open(path, "a") as f:
        f.write(json.dumps({"op": "cli", "text": text, "model": os.path.basename(a.m), "config": os.path.basename(a.c),
                            "speaker": a.s, "length_scale": a.length_scale}) + "\n")
if text == "boom":
    print("error: the model broke", file=sys.stderr); sys.exit(1)
with wave.open(a.f, "wb") as w:
    w.setframerate(16000); w.setsampwidth(2); w.setnchannels(1)
    w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i / 9))) for i in range(1600)))
'''


def make_venv(where: Path, package: str = "piper_tts") -> Path:
    """A virtualenv (no pip, so it takes a moment) with the fake Piper in it.
    Returns its python."""
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(where)], check=True)
    py = where / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = subprocess.run([str(py), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          capture_output=True, text=True, check=True).stdout.strip()
    pkg = Path(site) / package
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text(NEW_API if package == "piper_tts" else OLD_API)
    dist = Path(site) / f"piper_tts-{VERSION}.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: piper-tts\nVersion: {VERSION}\n")
    return py


def compiled_piper(where: Path) -> Path:
    """A `piper` that is not a Python script (as the C++ release is)."""
    where.mkdir(parents=True, exist_ok=True)
    (where / "fake_cli.py").write_text(CLI)
    exe = where / "piper"
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{where / "fake_cli.py"}" "$@"\n')
    exe.chmod(0o755)
    return exe


def voice_config(key: str, speakers: dict | None = None, rate: int = 22050, length_scale: float = 1.0) -> dict:
    lang = key.split("-")[0]
    return {"audio": {"sample_rate": rate, "quality": key.rsplit("-", 1)[-1]},
            "espeak": {"voice": lang.split("_")[0]},
            "language": {"code": lang, "family": lang.split("_")[0]},
            "num_symbols": 256, "num_speakers": len(speakers) if speakers else 1,
            "speaker_id_map": speakers or {}, "inference": {"length_scale": length_scale},
            "phoneme_id_map": {"_": [0]}}


def add_voice(voices: Path, key: str, speakers: dict | None = None, **kw) -> None:
    voices.mkdir(parents=True, exist_ok=True)
    (voices / f"{key}.onnx").write_bytes(b"fake onnx model " + key.encode())
    (voices / f"{key}.onnx.json").write_text(json.dumps(voice_config(key, speakers, **kw)))


def read_log(path: Path) -> list[dict]:
    try:
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    except FileNotFoundError:
        return []


def wait_for(cond, timeout: float = 10.0, step: float = 0.05):
    end = time.time() + timeout
    while time.time() < end:
        got = cond()
        if got:
            return got
        time.sleep(step)
    return cond()


# ---------------------------------------------------------------- the voice list
def catalog_entry(key: str, files: dict, speakers: dict | None = None) -> dict:
    """An entry of Piper's voices.json for `files` {relative path: bytes}."""
    fam, region = key.split("-")[0].split("_")
    return {
        "key": key, "name": key.split("-")[1], "quality": key.rsplit("-", 1)[-1],
        "language": {"code": f"{fam}_{region}", "family": fam, "region": region,
                     "name_native": {"fr": "Français", "en": "English"}.get(fam, fam),
                     "country_english": {"FR": "France", "US": "United States"}.get(region, region)},
        "num_speakers": len(speakers) if speakers else 1, "speaker_id_map": speakers or {},
        "files": {rel: {"size_bytes": len(data), "md5_digest": hashlib.md5(data).hexdigest()}  # noqa: S324
                  for rel, data in files.items()},
        "aliases": [],
    }


def voice_files(key: str, speakers: dict | None = None, model: bytes | None = None) -> dict:
    fam, region = key.split("-")[0].split("_")
    name, quality = key.split("-")[1], key.rsplit("-", 1)[-1]
    base = f"{fam}/{fam}_{region}/{name}/{quality}/{key}"
    return {f"{base}.onnx": model or (b"onnx " + key.encode()) * 2000,
            f"{base}.onnx.json": json.dumps(voice_config(key, speakers)).encode()}


class VoiceList:
    """Piper's voice list and files over HTTP: .files {path: bytes},
    .catalog (voices.json), .slow (paths sent a little at a time),
    .broken {path: bytes sent instead}."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.catalog: dict = {}
        self.slow: set[str] = set()
        self.broken: dict[str, bytes] = {}
        self.hits: list[str] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                path = self.path.split("?")[0].lstrip("/")
                outer.hits.append(path)
                if path == "voices.json":
                    data = json.dumps(outer.catalog).encode()
                elif path in outer.files:
                    data = outer.broken.get(path, outer.files[path])
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    if path in outer.slow:
                        for i in range(0, len(data), 1024):
                            self.wfile.write(data[i:i + 1024])
                            self.wfile.flush()
                            time.sleep(0.05)
                    else:
                        self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def add(self, key: str, speakers: dict | None = None, **kw) -> dict:
        files = voice_files(key, speakers, **kw)
        self.files.update(files)
        self.catalog[key] = catalog_entry(key, files, speakers)
        return files

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


__all__ = ["VERSION", "VoiceList", "add_voice", "catalog_entry", "compiled_piper", "make_venv", "read_log",
           "voice_config", "voice_files", "wait_for"]
