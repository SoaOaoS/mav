"""Talking with Mav: the voice server settings, its key, speech and
transcription through a server that speaks the OpenAI audio API (a fake
one here), and answers asked for out loud.

Run: python3 -m unittest tests.test_voice -v
"""

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402
import mav_chat  # noqa: E402
import mav_core  # noqa: E402
import mav_provider  # noqa: E402
import mav_voice  # noqa: E402

AUDIO = b"ID3fake-mp3-bytes"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeVoiceServer(http.server.BaseHTTPRequestHandler):
    """POST /v1/audio/speech and /v1/audio/transcriptions, recorded."""

    seen: list = []
    status = 200

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        FakeVoiceServer.seen.append({"path": self.path, "auth": self.headers.get("Authorization", ""),
                                     "type": self.headers.get("Content-Type", ""), "body": body})
        if FakeVoiceServer.status != 200:
            out = json.dumps({"error": {"message": "nope"}}).encode()
            self.send_response(FakeVoiceServer.status)
            self.send_header("Content-Type", "application/json")
        elif self.path.endswith("/audio/speech"):
            out = AUDIO
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
        else:
            out = json.dumps({"text": "  what is on   tomorrow  "}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class VoiceServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeVoiceServer)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        env = self.tmp / "server.env"
        env.touch()
        for p in (mock.patch.object(mav_core, "BOT_DIR", self.tmp), mock.patch.object(mav_core, "ENV_SERVER", env),
                  mock.patch.dict(os.environ, {"MAV_PIPER_AUTO": "0"})):
            p.start()
            self.addCleanup(p.stop)
        self.env = env
        FakeVoiceServer.seen = []
        FakeVoiceServer.status = 200

    def save(self, **kw):
        return mav_voice.save_settings({"base_url": self.base, "speech_model": "tts-1", "voice": "onyx", **kw})

    # ------------------------------------------------------------ settings
    def test_without_a_server_piper_is_the_voice(self):
        s = mav_voice.get_settings()
        self.assertEqual(s["engine"], "piper")
        self.assertEqual((s["speaks"], s["listens"]), (False, False))  # until Piper is installed
        self.assertIn("openai", s["presets"])
        self.assertEqual(s["presets"]["openai"]["voice"], "onyx")  # a man's voice by default
        self.assertIn("error", mav_voice.speech("hello"))
        self.assertIn("error", mav_voice.transcribe(b"x"))

    def test_bad_settings_are_refused_and_nothing_is_kept(self):
        self.assertFalse(mav_voice.save_settings({"base_url": "ftp://x", "speech_model": "a", "voice": "b"})["ok"])
        self.assertFalse(mav_voice.save_settings({"base_url": self.base, "speech_model": "tts-1"})["ok"])
        self.assertFalse(mav_voice.save_settings({"base_url": self.base})["ok"])
        self.assertFalse(self.save(voice="on yx")["ok"])
        self.assertFalse(self.save(api_key="two words")["ok"])
        self.assertFalse(mav_voice.get_settings()["speaks"])

    def test_the_key_goes_to_the_env_file_and_is_never_shown(self):
        r = self.save(api_key="sk-voice-123", transcribe_model="whisper-1", speed=3)
        self.assertTrue(r["ok"], r)
        self.assertEqual(mav_provider.read_env(self.env)[mav_voice.KEY_ENV], "sk-voice-123")
        s = mav_voice.get_settings()
        self.assertTrue(s["has_key"] and s["speaks"] and s["listens"])
        self.assertEqual(s["speed"], 2.0)  # kept within 0.5 to 2
        self.assertNotIn("sk-voice-123", json.dumps(s))
        self.assertNotIn("sk-voice-123", (self.tmp / "voice.json").read_text())
        self.save()  # no api_key: the key stays
        self.assertTrue(mav_voice.get_settings()["has_key"])
        self.save(api_key="")  # "": it goes
        self.assertFalse(mav_voice.get_settings()["has_key"])

    def test_a_member_only_learns_whether_the_server_speaks(self):
        self.save(api_key="sk-x")
        with mav_core.as_user(4242):
            s = mav_voice.status()
        self.assertEqual(s, {"speaks": True, "listens": False, "voice": "onyx", "engine": "server"})

    def test_the_openai_address_uses_the_providers_key(self):
        mav_provider.set_env(self.env, {"OPENAI_API_KEY": "sk-provider"})
        mav_voice.save_settings({"base_url": "https://api.openai.com/v1", "speech_model": "gpt-4o-mini-tts",
                                 "voice": "onyx"})
        s = mav_voice.get_settings()
        self.assertTrue(s["uses_provider_key"])
        self.assertFalse(s["has_key"])
        # Another address never gets the provider's key.
        self.save()
        self.assertFalse(mav_voice.get_settings()["uses_provider_key"])

    # ------------------------------------------------------------ speech
    def test_speech_comes_back_as_audio(self):
        self.save(api_key="sk-voice")
        audio, ctype = mav_voice.speech("  Hello,\n  I'm   Mav.  ")
        self.assertEqual((audio, ctype), (AUDIO, "audio/mpeg"))
        req = FakeVoiceServer.seen[0]
        self.assertEqual(req["path"], "/v1/audio/speech")
        self.assertEqual(req["auth"], "Bearer sk-voice")
        sent = json.loads(req["body"])
        self.assertEqual(sent, {"model": "tts-1", "voice": "onyx", "input": "Hello, I'm Mav.",
                                "response_format": "mp3", "speed": 1.0})

    def test_the_speed_chosen_on_the_device_reaches_the_server(self):
        self.save(speed=1.2)
        mav_voice.speech("Hi.", "en-US", rate=1.25)
        mav_voice.speech("Hi.", "en-US", rate=5)
        self.assertEqual([json.loads(r["body"])["speed"] for r in FakeVoiceServer.seen], [1.5, 2.0])

    def test_a_model_that_takes_a_style_is_told_how_mav_sounds(self):
        self.save(speech_model="gpt-4o-mini-tts")
        mav_voice.speech("Hello.")
        self.assertIn("man's voice", json.loads(FakeVoiceServer.seen[0]["body"])["instructions"])

    def test_long_text_is_cut(self):
        self.save()
        mav_voice.speech("word " * 1000)
        self.assertLessEqual(len(json.loads(FakeVoiceServer.seen[0]["body"])["input"]), mav_voice.TEXT_MAX)

    def test_failures_are_said_in_words(self):
        self.save()
        FakeVoiceServer.status = 401
        self.assertEqual(mav_voice.speech("Hi")["error"], "The voice server refused the key.")
        FakeVoiceServer.status = 500
        self.assertIn("nope", mav_voice.speech("Hi")["error"])
        mav_voice.save_settings({"base_url": f"http://127.0.0.1:{free_port()}/v1", "speech_model": "x", "voice": "y"})
        self.assertIn("does not answer", mav_voice.speech("Hi")["error"])

    # ------------------------------------------------------------ transcription
    def test_a_recording_is_written_down(self):
        self.save(transcribe_model="whisper-1")
        r = mav_voice.transcribe(b"\x1aE\xdf\xa3webm-bytes", "audio/webm;codecs=opus", "fr-FR")
        self.assertEqual(r, {"text": "what is on tomorrow"})
        req = FakeVoiceServer.seen[0]
        self.assertEqual(req["path"], "/v1/audio/transcriptions")
        self.assertTrue(req["type"].startswith("multipart/form-data; boundary="))
        body = req["body"]
        self.assertIn(b'name="model"\r\n\r\nwhisper-1', body)
        self.assertIn(b'name="language"\r\n\r\nfr', body)
        self.assertIn(b'filename="speech.webm"\r\nContent-Type: audio/webm\r\n\r\n\x1aE\xdf\xa3webm-bytes', body)

    def test_an_empty_or_huge_recording_is_refused(self):
        self.save(transcribe_model="whisper-1")
        self.assertIn("error", mav_voice.transcribe(b""))
        self.assertIn("error", mav_voice.transcribe(b"x" * (mav_voice.AUDIO_MAX + 1)))
        self.assertEqual(FakeVoiceServer.seen, [])


class Routes(unittest.TestCase):
    def test_everyone_may_talk_only_the_owner_sets_it_up(self):
        self.assertIn("/api/voice", mav_api.MEMBER_GET)
        self.assertIn("/api/voice/speech", mav_api.MEMBER_POST)
        self.assertIn("/api/voice/transcribe", mav_api.MEMBER_POST)
        self.assertNotIn("/api/voice/save", mav_api.MEMBER_POST)


class Prompts(unittest.TestCase):
    def test_the_voice_prompt_asks_for_speech_not_markdown(self):
        p = mav_chat.voice_prompt()
        self.assertIn("This is a spoken conversation", p)
        self.assertIn("No Markdown", p)
        self.assertIn("[[next:", p)  # and says not to end with follow-up buttons


class OutLoud(unittest.TestCase):
    """An answer asked for out loud gets the voice prompt; others do not."""

    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "dashboard/tools/fake_engine.py"), "--port", str(port), "--word-delay", "0"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(f"{cls.url}/global/health", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.saved = (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META,
                     mav_api.JOBS_FILE, mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR)
        mav_api.OPENCODE_URL = cls.url
        mav_api.ENGINE_EVENTS = mav_api.EngineEvents(cls.url)
        mav_api.SESSIONS_META = cls.tmp / "dash_sessions.json"
        mav_api.JOBS_FILE = cls.tmp / "jobs.json"
        mav_api.DEFAULT_MODEL = "fake/fake-1"
        mav_api.MEMORY = None
        mav_core.BOT_DIR = cls.tmp
        mav_api._agents_cache.update(at=0.0, names=set(), list=[])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META, mav_api.JOBS_FILE,
         mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR) = cls.saved

    def answer(self, voice):
        sent, real = [], mav_core.http_json

        def spy(url, method="GET", body=None, timeout=8):
            if url.endswith("/prompt_async"):
                sent.append(body)
            return real(url, method=method, body=body, timeout=timeout)

        sid = mav_api.create_session()["id"]
        with mock.patch.object(mav_core, "http_json", side_effect=spy), \
             mock.patch.object(mav_api.mav_store, "record_usage"), mock.patch.object(mav_api.mav_store, "record_speed"):
            run = mav_api.mav_stream.start_run("what's on tomorrow?", sid, "assistant", voice=voice)
            run._thread.join(20)
        return sent[0]["system"], run.text

    def test_out_loud_the_answer_is_written_to_be_heard(self):
        system, text = self.answer(True)
        self.assertTrue(system.startswith(mav_chat.general_prompt()))
        self.assertIn("This is a spoken conversation", system)
        self.assertIn("I'll keep it short", text)
        self.assertNotIn("**", text)

    def test_in_the_chat_it_is_not(self):
        system, text = self.answer(False)
        self.assertNotIn("spoken conversation", system)
        self.assertIn("**assistant**", text)


if __name__ == "__main__":
    unittest.main()
