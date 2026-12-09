"""Piper on this computer: finding it, its worker process, the voices (on
disk, in Piper's list, downloaded), installing it, and Mav speaking with it.

Piper itself is faked (tests/piper_support.py): a real virtualenv whose
piper_tts package makes a tone, so everything around it is the real thing.

Run: python3 -m unittest tests.test_piper -v
"""

import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server"), str(ROOT / "tests")]

import mav_api  # noqa: E402
import mav_core  # noqa: E402
import mav_piper  # noqa: E402
import mav_voice  # noqa: E402
from piper_support import (  # noqa: E402
    VERSION, VoiceList, add_voice, catalog_entry, compiled_piper, make_venv, read_log, voice_files, wait_for)

SHARED = Path(tempfile.mkdtemp(prefix="mav-piper-test-"))
_venvs: dict = {}


def fake_python(package="piper_tts") -> str:
    """One fake-Piper virtualenv per kind, shared by the tests."""
    if package not in _venvs:
        _venvs[package] = str(make_venv(SHARED / f"venv-{package}", package))
    return _venvs[package]


def tearDownModule():
    mav_piper.WORKER_POOL.stop()
    shutil.rmtree(SHARED, ignore_errors=True)


def wrapper(at: Path, python: str) -> Path:
    """An executable that runs `python` (as a virtualenv's bin/python does)."""
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(f'#!/bin/sh\nexec "{python}" "$@"\n')
    at.chmod(0o755)
    return at


def wav_info(data: bytes) -> tuple[int, int, int, int]:
    with wave.open(io.BytesIO(data)) as w:
        return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()


class PiperCase(unittest.TestCase):
    """A fresh BOT_DIR, Piper's state forgotten, no piper on the PATH."""

    python = "piper_tts"  # which fake Piper MAV_PIPER_PYTHON names ("" for none)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = self.tmp / "fake.log"
        (self.tmp / "server.env").touch()
        env = {"MAV_PIPER_DIR": str(self.tmp / "piper"), "FAKE_PIPER_LOG": str(self.log),
               "PATH": os.pathsep.join([str(self.tmp / "bin"), "/usr/bin", "/bin"]),
               # Never Hugging Face from a test: a list is served when a test needs one.
               "MAV_PIPER_VOICES_URL": "http://127.0.0.1:9",
               # Nor PyPI: Mav does not get Piper ready by itself unless a test says so.
               "MAV_PIPER_AUTO": "0"}
        if self.python:
            env["MAV_PIPER_PYTHON"] = fake_python(self.python)
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(mav_core, "BOT_DIR", self.tmp),
                  mock.patch.object(mav_core, "ENV_SERVER", self.tmp / "server.env")):
            p.start()
            self.addCleanup(p.stop)
        # patch.dict puts the whole environment back after the test.
        for var in ("MAV_PIPER_BIN", "PYTHONPATH") + (() if self.python else ("MAV_PIPER_PYTHON",)):
            os.environ.pop(var, None)
        self.reset()
        self.addCleanup(self.reset)

    @staticmethod
    def reset():
        mav_piper.WORKER_POOL.stop()
        mav_piper.forget()
        mav_piper._catalog.update(at=0.0, voices=None, loading=False, error="", fetched=None)
        mav_piper._downloads.clear()
        mav_piper._install.update(state="idle", error="", hint="", log=[])
        mav_piper._auto.update(state="idle", lang="", key="", step="", error="", hint="", at=0.0)

    @property
    def voices(self) -> Path:
        return mav_piper.voices_dir()

    def calls(self, op="say"):
        return [c for c in read_log(self.log) if c["op"] == op]


# ---------------------------------------------------------------- finding Piper
class Finding(PiperCase):
    python = ""

    def test_without_piper_nothing_pretends(self):
        self.assertEqual(mav_piper.runtime(), {"kind": ""})
        add_voice(self.voices, "fr_FR-tom-medium")
        self.assertIn("not installed", mav_piper.say("Bonjour.", "fr_FR-tom-medium")["error"])

    def test_a_python_named_by_the_env(self):
        with mock.patch.dict(os.environ, {"MAV_PIPER_PYTHON": fake_python()}):
            rt = mav_piper.runtime()
        self.assertEqual((rt["kind"], rt["source"], rt["version"]), ("python", "env", VERSION))

    def test_a_python_without_piper_is_not_it(self):
        with mock.patch.dict(os.environ, {"MAV_PIPER_PYTHON": sys.executable}):
            self.assertEqual(mav_piper.runtime(), {"kind": ""})

    def test_the_virtualenv_mav_installed(self):
        wrapper(mav_piper.venv_python(), fake_python())
        rt = mav_piper.runtime()
        self.assertEqual((rt["kind"], rt["source"]), ("python", "mav"))

    def test_a_piper_command_runs_the_worker_with_its_own_python(self):
        # pipx install piper-tts: `piper` is a script whose first line is its Python.
        (self.tmp / "bin").mkdir()
        cmd = self.tmp / "bin" / "piper"
        cmd.write_text(f"#!{fake_python()}\nimport sys\nfrom piper_tts.__main__ import main\nsys.exit(main())\n")
        cmd.chmod(0o755)
        rt = mav_piper.runtime()
        self.assertEqual((rt["kind"], rt["source"], rt["python"], rt["bin"]),
                         ("python", "command", fake_python(), str(cmd)))

    def test_a_compiled_piper_is_run_as_a_command(self):
        exe = compiled_piper(self.tmp / "bin")
        rt = mav_piper.runtime()
        self.assertEqual((rt["kind"], rt["bin"]), ("command", str(exe)))
        with mock.patch.dict(os.environ, {"MAV_PIPER_BIN": str(exe), "PATH": "/usr/bin:/bin"}):
            self.assertEqual(mav_piper.runtime()["kind"], "command")

    def test_a_worker_whose_python_has_no_piper_says_so(self):
        w = mav_piper.Worker(sys.executable)
        with self.assertRaises(RuntimeError) as cm:
            w.ask({"op": "load", "model": "x"}, 20)
        self.assertIn("Piper is not installed in this Python", str(cm.exception))
        self.assertFalse(w.alive())


# ---------------------------------------------------------------- the worker
class Speaking(PiperCase):
    def setUp(self):
        super().setUp()
        add_voice(self.voices, "fr_FR-tom-medium")
        add_voice(self.voices, "fr_FR-upmc-medium", {"jessica": 0, "pierre": 1}, length_scale=1.2)

    def test_a_sentence_comes_back_as_wav(self):
        audio, ctype = mav_piper.say("  Bonjour,\n je suis   Mav. ", "fr_FR-tom-medium")
        self.assertEqual(ctype, "audio/wav")
        rate, channels, width, frames = wav_info(audio)
        self.assertEqual((rate, channels, width), (22050, 1, 2))
        self.assertGreater(frames, 0)
        self.assertEqual(self.calls()[0]["text"], "Bonjour, je suis Mav.")
        self.assertEqual(self.calls()[0]["api"], "config")

    def test_the_voice_stays_loaded_between_sentences(self):
        for text in ("Un.", "Deux.", "Trois."):
            self.assertIsInstance(mav_piper.say(text, "fr_FR-tom-medium"), tuple)
        self.assertEqual(len(self.calls("load")), 1)
        self.assertEqual(len(self.calls()), 3)
        pid = mav_piper.WORKER_POOL.pid()
        mav_piper.say("Quatre.", "fr_FR-upmc-medium")
        self.assertEqual(mav_piper.WORKER_POOL.pid(), pid)  # one worker, two voices
        self.assertEqual(len(self.calls("load")), 2)

    def test_the_speed_and_the_speaker_reach_piper(self):
        mav_piper.say("Normal.", "fr_FR-tom-medium")
        mav_piper.say("Vite.", "fr_FR-tom-medium", speed=2.0)
        mav_piper.say("Le monsieur.", "fr_FR-upmc-medium")  # a man's voice by default
        mav_piper.say("La dame.", "fr_FR-upmc-medium", "jessica", speed=1.2)
        mav_piper.say("Trop vite.", "fr_FR-tom-medium", speed=9)
        said = [(c["speaker"], c["length_scale"]) for c in self.calls()]
        # Normal speed keeps the voice's own pace; faster shortens each sound.
        self.assertEqual(said, [(None, None), (None, 0.5), (1, None), (0, 1.0), (None, 0.5)])

    def test_a_failure_is_said_and_the_worker_carries_on(self):
        mav_piper.say("Avant.", "fr_FR-tom-medium")
        pid = mav_piper.WORKER_POOL.pid()
        err = mav_piper.say("boom", "fr_FR-tom-medium")
        self.assertIn("the model broke", err["error"])
        self.assertIsInstance(mav_piper.say("Après.", "fr_FR-tom-medium"), tuple)
        self.assertEqual(mav_piper.WORKER_POOL.pid(), pid)

    def test_a_crash_is_said_and_the_next_sentence_starts_a_new_worker(self):
        mav_piper.say("Avant.", "fr_FR-tom-medium")
        pid = mav_piper.WORKER_POOL.pid()
        self.assertIn("Piper stopped", mav_piper.say("crash", "fr_FR-tom-medium")["error"])
        self.assertIsInstance(mav_piper.say("Après.", "fr_FR-tom-medium"), tuple)
        self.assertNotEqual(mav_piper.WORKER_POOL.pid(), pid)

    def test_too_slow_is_given_up_and_forgotten(self):
        with mock.patch.object(mav_piper, "SAY_TIMEOUT", 1.5):
            t = time.monotonic()
            self.assertIn("too long", mav_piper.say("slow", "fr_FR-tom-medium")["error"])
            self.assertLess(time.monotonic() - t, 8)
            # The stuck worker is gone; the next sentence is fine.
            self.assertIsInstance(mav_piper.say("Après.", "fr_FR-tom-medium"), tuple)

    def test_stray_output_never_breaks_the_answers(self):
        audio, _ = mav_piper.say("noise", "fr_FR-tom-medium")
        self.assertTrue(audio.startswith(b"RIFF"))
        self.assertIsInstance(mav_piper.say("Encore.", "fr_FR-tom-medium"), tuple)
        self.assertIn("garbage", (mav_piper.home() / "piper.log").read_text())

    def test_nothing_to_say_or_no_such_voice(self):
        self.assertIn("Nothing", mav_piper.say("   ", "fr_FR-tom-medium")["error"])
        self.assertIn("not on this computer", mav_piper.say("Oui.", "fr_FR-nobody-medium")["error"])
        self.assertEqual(self.calls(), [])

    def test_long_text_is_cut(self):
        mav_piper.say("mot " * 1000, "fr_FR-tom-medium")
        self.assertLessEqual(len(self.calls()[0]["text"]), mav_piper.TEXT_MAX)

    def test_warming_up_loads_the_voice_before_the_first_sentence(self):
        mav_piper.warm("fr_FR-tom-medium")
        self.assertTrue(wait_for(lambda: self.calls("load")))
        self.assertTrue(wait_for(lambda: "fr_FR-tom-medium.onnx" in str(mav_piper.WORKER_POOL.worker.loaded)))
        mav_piper.say("Déjà prêt.", "fr_FR-tom-medium")
        self.assertEqual(len(self.calls("load")), 1)
        mav_piper.warm("fr_FR-tom-medium")  # already loaded: nothing to do
        time.sleep(0.2)
        self.assertEqual(len(self.calls("load")), 1)

    def test_an_idle_worker_gives_its_memory_back(self):
        with mock.patch.object(mav_piper, "IDLE_STOP", 0.4):
            mav_piper.say("Bonjour.", "fr_FR-tom-medium")
            self.assertIsNotNone(mav_piper.WORKER_POOL.pid())
            self.assertTrue(wait_for(lambda: mav_piper.WORKER_POOL.pid() is None, 5))
        self.assertIsInstance(mav_piper.say("Re.", "fr_FR-tom-medium"), tuple)

    def test_removing_a_loaded_voice_lets_it_go(self):
        mav_piper.say("Bonjour.", "fr_FR-tom-medium")
        self.assertTrue(mav_piper.remove("fr_FR-tom-medium")["ok"])
        self.assertIsNone(mav_piper.WORKER_POOL.pid())
        self.assertFalse((self.voices / "fr_FR-tom-medium.onnx").exists())


class OlderPiper(PiperCase):
    python = "piper"

    def test_piper_1_2_works_too(self):
        add_voice(self.voices, "en_US-ryan-medium")
        audio, _ = mav_piper.say("Hello there.", "en_US-ryan-medium", speed=1.25)
        self.assertTrue(audio.startswith(b"RIFF"))
        self.assertEqual([(c["api"], c["length_scale"]) for c in self.calls()], [("args", 0.8)])


class CompiledPiper(PiperCase):
    python = ""

    def test_a_compiled_piper_says_each_sentence_in_one_run(self):
        compiled_piper(self.tmp / "bin")
        add_voice(self.voices, "fr_FR-upmc-medium", {"jessica": 0, "pierre": 1})
        audio, ctype = mav_piper.say("Bonjour, ça va ?", "fr_FR-upmc-medium", speed=0.8)
        self.assertEqual((ctype, wav_info(audio)[0]), ("audio/wav", 16000))
        call = self.calls("cli")[0]
        self.assertEqual(call, {"op": "cli", "text": "Bonjour, ça va ?", "model": "fr_FR-upmc-medium.onnx",
                                "config": "fr_FR-upmc-medium.onnx.json", "speaker": 1, "length_scale": 1.25})
        self.assertIn("the model broke", mav_piper.say("boom", "fr_FR-upmc-medium")["error"])


# ---------------------------------------------------------------- voices on disk
class OnDisk(PiperCase):
    def test_the_voices_here_men_first_and_broken_ones_left_out(self):
        add_voice(self.voices, "fr_FR-siwis-medium")
        add_voice(self.voices, "fr_FR-upmc-medium", {"pierre": 1, "jessica": 0})
        add_voice(self.voices, "fr_FR-tom-medium")
        add_voice(self.voices, "en_US-lessac-medium")
        add_voice(self.voices, "my-own-voice")  # copied by hand: any plain name
        (self.voices / "my-own-voice.onnx.json").write_text(json.dumps(
            {"audio": {"sample_rate": 16000}, "language": {"code": "de_DE"}}))
        (self.voices / "half.onnx").write_bytes(b"x")  # no .onnx.json
        (self.voices / "bad.onnx").write_bytes(b"x")
        (self.voices / "bad.onnx.json").write_text("{not json")
        (self.voices / ".download-x").mkdir()
        (self.voices / ".download-x" / "fr_FR-gilles-low.onnx").write_bytes(b"x")
        got = mav_piper.installed()
        self.assertEqual([v["key"] for v in got],
                         ["my-own-voice", "en_US-lessac-medium", "fr_FR-tom-medium", "fr_FR-upmc-medium",
                          "fr_FR-siwis-medium"])
        upmc = mav_piper.find("fr_FR-upmc-medium")
        self.assertEqual((upmc["speakers"], upmc["man"], upmc["man_speaker"], upmc["lang"], upmc["family"]),
                         (["jessica", "pierre"], True, "pierre", "fr_FR", "fr"))
        self.assertEqual(mav_piper.find("my-own-voice")["family"], "de")
        self.assertFalse(mav_piper.find("fr_FR-siwis-medium")["man"])

    def test_removing_a_voice(self):
        add_voice(self.voices, "fr_FR-tom-medium")
        self.assertTrue(mav_piper.remove("fr_FR-tom-medium")["ok"])
        self.assertEqual(list(self.voices.iterdir()), [])
        self.assertFalse(mav_piper.remove("fr_FR-tom-medium")["ok"])
        self.assertFalse(mav_piper.remove("../../etc/passwd")["ok"])


# ---------------------------------------------------------------- the voice list, downloads
class Downloading(PiperCase):
    def setUp(self):
        super().setUp()
        self.list = VoiceList()
        self.addCleanup(self.list.close)
        os.environ["MAV_PIPER_VOICES_URL"] = self.list.url + "/"
        self.tom = self.list.add("fr_FR-tom-medium")
        self.list.add("fr_FR-siwis-medium")
        self.list.add("fr_FR-upmc-medium", {"jessica": 0, "pierre": 1})
        self.list.add("en_US-ryan-medium")

    def done(self, key):
        return wait_for(lambda: mav_piper.downloads().get(key, {}).get("state") not in (None, "running"), 15)

    def test_the_voice_list_is_read_and_checked(self):
        bad = catalog_entry("fr_FR-evil-medium", {"../../evil.onnx": b"x", "fr/fr_FR/evil/medium/x.onnx.json": b"{}"})
        self.list.catalog["fr_FR-evil-medium"] = bad
        self.list.catalog["not a key"] = catalog_entry("fr_FR-tom-medium", voice_files("fr_FR-tom-medium"))
        self.list.catalog["fr_FR-moved-medium"] = catalog_entry(
            "fr_FR-moved-medium", {"/abs/fr_FR-moved-medium.onnx": b"x", "a/fr_FR-moved-medium.onnx.json": b"x"})
        cat = mav_piper.catalog(wait=True)
        self.assertEqual(cat["source"], "live")
        self.assertEqual(sorted(cat["voices"]),
                         ["en_US-ryan-medium", "fr_FR-siwis-medium", "fr_FR-tom-medium", "fr_FR-upmc-medium"])
        tom = cat["voices"]["fr_FR-tom-medium"]
        self.assertEqual((tom["name"], tom["language"], tom["country"], tom["man"]),
                         ("Tom", "Français", "France", True))
        self.assertEqual(tom["size"], len(self.tom["fr/fr_FR/tom/medium/fr_FR-tom-medium.onnx"]))
        self.assertEqual(cat["voices"]["fr_FR-upmc-medium"]["speakers"], ["jessica", "pierre"])
        # Saved for next time, and fetched again only when it is a week old.
        self.assertTrue((mav_piper.home() / "voices.json").exists())
        hits = self.list.hits.count("voices.json")
        mav_piper.catalog()
        self.assertEqual(self.list.hits.count("voices.json"), hits)

    def test_offline_mav_shows_its_own_short_list(self):
        self.list.close()
        cat = mav_piper.catalog(wait=True)
        self.assertEqual(cat["source"], "builtin")
        self.assertIn("could not be fetched", cat["error"])
        self.assertIn("fr_FR-tom-medium", cat["voices"])
        self.assertTrue(all(v["man"] for v in cat["voices"].values()))

    def test_a_saved_list_is_used_when_offline(self):
        mav_piper.catalog(wait=True)
        self.reset()
        self.list.close()
        cat = mav_piper.catalog()
        self.assertFalse(cat["loading"])  # a week old at most: not fetched again
        self.assertIn("fr_FR-upmc-medium", cat["voices"])
        self.assertNotEqual(cat["source"], "builtin")

    def test_a_voice_is_downloaded_checked_and_ready(self):
        self.assertTrue(mav_piper.download("fr_FR-tom-medium")["ok"])
        self.done("fr_FR-tom-medium")
        d = mav_piper.downloads()["fr_FR-tom-medium"]
        self.assertEqual(d["state"], "done", d)
        self.assertEqual(d["done"], d["total"])
        self.assertEqual((self.voices / "fr_FR-tom-medium.onnx").read_bytes(),
                         self.tom["fr/fr_FR/tom/medium/fr_FR-tom-medium.onnx"])
        self.assertEqual(mav_piper.find("fr_FR-tom-medium")["name"], "Tom")
        self.assertEqual(mav_piper.download("fr_FR-tom-medium"), {"ok": True, "already": True})
        self.assertEqual(sorted(p.name for p in self.voices.iterdir()),
                         ["fr_FR-tom-medium.onnx", "fr_FR-tom-medium.onnx.json"])
        # And Piper speaks with it.
        self.assertIsInstance(mav_piper.say("Bonjour.", "fr_FR-tom-medium"), tuple)

    def test_a_damaged_download_is_thrown_away(self):
        path = "fr/fr_FR/tom/medium/fr_FR-tom-medium.onnx"
        good = self.list.files[path]
        self.list.broken[path] = good[:-1] + b"!"  # same size, wrong MD5
        mav_piper.download("fr_FR-tom-medium")
        self.done("fr_FR-tom-medium")
        d = mav_piper.downloads()["fr_FR-tom-medium"]
        self.assertEqual(d["state"], "error")
        self.assertIn("MD5", d["error"])
        self.assertEqual(list(self.voices.iterdir()), [])  # nothing half-done left
        self.list.broken[path] = good[: len(good) // 2]  # cut short
        mav_piper.download("fr_FR-tom-medium")
        self.done("fr_FR-tom-medium")
        self.assertIn("cut short", mav_piper.downloads()["fr_FR-tom-medium"]["error"])
        del self.list.broken[path]
        mav_piper.download("fr_FR-tom-medium")  # and trying again works
        self.done("fr_FR-tom-medium")
        self.assertEqual(mav_piper.downloads()["fr_FR-tom-medium"]["state"], "done")

    def test_a_missing_file_is_said(self):
        del self.list.files["fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx"]
        mav_piper.download("fr_FR-siwis-medium")
        self.done("fr_FR-siwis-medium")
        self.assertIn("404", mav_piper.downloads()["fr_FR-siwis-medium"]["error"])

    def test_names_that_are_not_in_the_list_are_refused(self):
        self.assertIn("not a Piper voice name", mav_piper.download("../../x")["error"])
        self.assertIn("not in the Piper voice list", mav_piper.download("fr_FR-nobody-medium")["error"])
        self.assertEqual(self.list.hits.count("../../x"), 0)

    def test_a_download_can_be_cancelled(self):
        path = "fr/fr_FR/tom/medium/fr_FR-tom-medium.onnx"
        self.list.slow.add(path)
        mav_piper.download("fr_FR-tom-medium")
        self.assertTrue(wait_for(lambda: mav_piper.downloads().get("fr_FR-tom-medium", {}).get("done", 0) > 0))
        self.assertTrue(mav_piper.remove("fr_FR-tom-medium")["ok"])
        self.assertTrue(wait_for(lambda: "fr_FR-tom-medium" not in mav_piper.downloads()))
        self.assertTrue(wait_for(lambda: list(self.voices.iterdir()) == []))
        self.assertIsNone(mav_piper.find("fr_FR-tom-medium"))


# ---------------------------------------------------------------- installing
class Installing(PiperCase):
    python = ""

    def run_install(self, steps):
        with mock.patch.object(mav_piper, "_install_steps", return_value=steps):
            self.assertTrue(mav_piper.install()["ok"])
            self.assertEqual(mav_piper.install(), {"ok": True, "running": True})
            self.assertTrue(wait_for(lambda: mav_piper.install_state()["state"] != "running", 20))
        return mav_piper.install_state()

    def test_the_steps_make_a_virtualenv_then_install_piper(self):
        steps = mav_piper._install_steps()
        self.assertEqual(steps[0], [sys.executable, "-m", "venv", str(mav_piper.venv_dir())])
        self.assertEqual(steps[-1][0], str(mav_piper.venv_python()))
        self.assertEqual(steps[-1][-1], "piper-tts")

    def test_an_install_that_works(self):
        script = f'#!/bin/sh\nexec "{fake_python()}" "$@"\n'
        at = str(mav_piper.venv_python())
        make = (f"import os; os.makedirs(os.path.dirname({at!r}), exist_ok=True); "
                f"open({at!r}, 'w').write({script!r}); os.chmod({at!r}, 0o755); print('made the virtualenv')")
        st = self.run_install([[sys.executable, "-c", make],
                               [sys.executable, "-c", "print('Successfully installed piper-tts-9.9.9')"]])
        self.assertEqual(st["state"], "done", st)
        self.assertIn("Successfully installed piper-tts-9.9.9", st["log"])
        self.assertEqual(mav_piper.runtime()["source"], "mav")
        self.assertIn("made the virtualenv", (mav_piper.home() / "install.log").read_text())

    def test_failures_come_with_what_to_do(self):
        cases = [
            ("The virtual environment was not created successfully because ensurepip is not available.",
             "python3-venv"),
            ("ERROR: Could not find a version that satisfies the requirement onnxruntime (from versions: none)\n"
             "ERROR: No matching distribution found for onnxruntime", "32-bit"),
            ("OSError: [Errno 28] No space left on device", "disk is full"),
            ("WARNING: Retrying ... Failed to establish a new connection", "online"),
        ]
        for out, hint in cases:
            st = self.run_install([[sys.executable, "-c", f"import sys; print({out!r}); sys.exit(1)"]])
            self.assertEqual(st["state"], "error")
            self.assertIn("could not be installed", st["error"])
            self.assertIn(hint, st["hint"])

    def test_installed_but_not_starting_is_an_error(self):
        st = self.run_install([[sys.executable, "-c", "print('ok')"]])
        self.assertEqual(st["state"], "error")
        self.assertIn("does not start", st["error"])


# ---------------------------------------------------------------- ready by itself
class ReadyByItself(PiperCase):
    """Piper is Mav's voice by default: Mav installs it and fetches a voice
    of the app's language by itself (MAV_PIPER_AUTO, on unless a test or
    the owner turns it off)."""

    python = ""

    def setUp(self):
        super().setUp()
        os.environ["MAV_PIPER_AUTO"] = "1"
        self.list = VoiceList()
        self.addCleanup(self.list.close)
        os.environ["MAV_PIPER_VOICES_URL"] = self.list.url + "/"
        self.list.add("fr_FR-tom-medium")
        self.list.add("fr_FR-siwis-medium")
        self.list.add("sv_SE-nst-medium")
        self.list.add("sv_SE-lisa-low")

    def fake_install(self):
        """Installing Piper, without PyPI: the steps make a virtualenv whose
        Python is the fake Piper."""
        script = f'#!/bin/sh\nexec "{fake_python()}" "$@"\n'
        at = str(mav_piper.venv_python())
        make = (f"import os; os.makedirs(os.path.dirname({at!r}), exist_ok=True); "
                f"open({at!r}, 'w').write({script!r}); os.chmod({at!r}, 0o755)")
        return mock.patch.object(mav_piper, "_install_steps", return_value=[[sys.executable, "-c", make]])

    def settled(self):
        return wait_for(lambda: mav_piper.progress()["state"] not in ("installing", "downloading", "idle"), 30)

    def test_off_it_waits_for_settings(self):
        os.environ["MAV_PIPER_AUTO"] = "0"
        self.assertEqual(mav_piper.prepare("fr-FR")["state"], "off")
        self.assertEqual(mav_piper.install_state()["state"], "idle")

    def test_it_installs_piper_then_fetches_a_mans_voice(self):
        with self.fake_install():
            first = mav_piper.prepare("fr-FR")
            self.assertIn(first["state"], ("installing", "downloading", "ready"))
            self.assertTrue(self.settled())
        st = mav_piper.progress()
        self.assertEqual((st["state"], st["key"]), ("ready", "fr_FR-tom-medium"), st)
        self.assertEqual(mav_piper.runtime()["source"], "mav")
        self.assertEqual([v["key"] for v in mav_piper.installed()], ["fr_FR-tom-medium"])
        self.assertEqual(mav_piper.prepare("fr")["state"], "ready")
        # The voice is loaded right away, for the first sentence.
        self.assertTrue(wait_for(lambda: [c["model"] for c in self.calls("load")] == ["fr_FR-tom-medium.onnx"]))

    def test_a_language_without_a_suggestion_gets_the_best_of_the_list(self):
        self.assertEqual(mav_piper.voice_for("fr"), "fr_FR-tom-medium")
        self.assertEqual(mav_piper.voice_for("sv"), "sv_SE-nst-medium")  # medium before low
        self.assertEqual(mav_piper.voice_for("xx"), "")

    def test_a_failure_says_why_and_is_not_tried_again_at_once(self):
        with mock.patch.object(mav_piper, "_install_steps", return_value=[
                [sys.executable, "-c", "import sys; print('No space left on device'); sys.exit(1)"]]):
            mav_piper.prepare("fr")
            self.assertTrue(self.settled())
            st = mav_piper.progress()
            self.assertEqual(st["state"], "failed")
            self.assertIn("could not be installed", st["error"])
            self.assertIn("disk is full", st["hint"])
            self.assertEqual(mav_piper.prepare("fr")["state"], "failed")  # not again right away

    def test_mavs_voice_says_how_far_it_is(self):
        with self.fake_install():
            st = mav_voice.status(lang="fr-FR")
            self.assertEqual((st["engine"], st["speaks"]), ("piper", False))
            self.assertIn(st["preparing"]["state"], ("installing", "downloading", "ready"))
            self.assertTrue(self.settled())
        st = mav_voice.status(lang="fr-FR")
        self.assertEqual((st["speaks"], st["voices"]), (True, {"fr": "Tom"}))
        self.assertNotIn("preparing", st)

    def test_a_broken_virtualenv_is_made_again(self):
        venv = mav_piper.venv_python()
        venv.parent.mkdir(parents=True)
        venv.write_text("#!/bin/sh\nexit 1\n")
        venv.chmod(0o755)
        steps = mav_piper._install_steps()
        self.assertEqual(steps[0], [sys.executable, "-m", "venv", "--clear", str(mav_piper.venv_dir())])


# ---------------------------------------------------------------- Mav's voice with Piper
class MavsVoice(PiperCase):
    def setUp(self):
        super().setUp()
        add_voice(self.voices, "fr_FR-tom-medium")
        add_voice(self.voices, "fr_FR-upmc-medium", {"jessica": 0, "pierre": 1})
        add_voice(self.voices, "en_US-ryan-medium")

    def test_an_old_voice_json_keeps_its_voice_server(self):
        mav_core.write_json(self.tmp / "voice.json", {"base_url": "http://127.0.0.1:1/v1", "speech_model": "tts-1",
                                                      "voice": "onyx", "transcribe_model": ""})
        s = mav_voice.get_settings()
        self.assertEqual((s["engine"], s["speaks"]), ("server", True))
        (self.tmp / "voice.json").unlink()
        self.assertEqual(mav_voice.get_settings()["engine"], "piper")  # nothing set up: Piper

    def test_the_browser_saved_by_an_older_mav_gives_way_to_piper(self):
        # "browser" was the default before Piper: not a choice the owner made.
        mav_core.write_json(self.tmp / "voice.json", {"engine": "browser"})
        self.assertEqual(mav_voice.get_settings()["engine"], "piper")
        # Chosen now, it stays.
        mav_voice.save_settings({"engine": "browser"})
        self.assertEqual(mav_voice.get_settings()["engine"], "browser")
        self.assertEqual(mav_core.read_json(self.tmp / "voice.json", {})["v"], mav_voice.VERSION)

    def test_with_piper_mav_speaks_each_language_with_its_voice(self):
        self.assertTrue(mav_voice.save_settings({"engine": "piper"})["ok"])
        s = mav_voice.get_settings()
        self.assertEqual((s["engine"], s["speaks"]), ("piper", True))
        audio, ctype = mav_voice.speech("Bonjour.", "fr-FR")
        self.assertEqual(ctype, "audio/wav")
        mav_voice.speech("Hello.", "en-GB", rate=1.25)
        said = [(c["model"], c["length_scale"]) for c in self.calls()]
        # French: Tom, Mav's suggestion over the other man's voice.
        self.assertEqual(said, [("fr_FR-tom-medium.onnx", None), ("en_US-ryan-medium.onnx", 0.8)])
        self.assertIn("No Piper voice for this language (de)", mav_voice.speech("Hallo.", "de-DE")["error"])

    def test_a_member_learns_who_speaks_and_in_which_languages(self):
        mav_voice.save_settings({"engine": "piper"})
        with mav_core.as_user(4242):
            st = mav_voice.status()
        self.assertEqual(st, {"speaks": True, "listens": False, "voice": "Ryan", "engine": "piper",
                              "langs": ["en", "fr"], "voices": {"en": "Ryan", "fr": "Tom"}})

    def test_without_piper_installed_mav_says_it_cannot_speak(self):
        mav_voice.save_settings({"engine": "piper"})
        with mock.patch.dict(os.environ, {"MAV_PIPER_PYTHON": sys.executable}):
            mav_piper.forget()
            self.assertFalse(mav_voice.status()["speaks"])

    def test_choosing_a_voice_and_its_speaker(self):
        self.assertIn("Download", mav_voice.piper_use({"key": "fr_FR-gilles-low", "lang": "fr"})["error"])
        self.assertIn("another language", mav_voice.piper_use({"key": "en_US-ryan-medium", "lang": "fr"})["error"])
        self.assertIn("no speaker", mav_voice.piper_use({"key": "fr_FR-upmc-medium", "speaker": "bob"})["error"])
        r = mav_voice.piper_use({"key": "fr_FR-upmc-medium", "lang": "fr", "speaker": "jessica"})
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["engine"], r["keys"]["fr"], r["voices"]["fr"]), ("piper", "fr_FR-upmc-medium", "Jessica"))
        mav_voice.speech("Bonjour.", "fr")
        self.assertEqual(self.calls()[-1]["speaker"], 0)
        mav_voice.piper_use({"key": "fr_FR-upmc-medium", "lang": "fr"})  # no speaker: the man's
        self.assertEqual(mav_voice.status()["voices"]["fr"], "Pierre")
        mav_voice.speech("Bonjour.", "fr")
        self.assertEqual(self.calls()[-1]["speaker"], 1)
        # Removing the chosen voice forgets the choice: the next best one speaks.
        self.assertTrue(mav_voice.piper_remove("fr_FR-upmc-medium")["ok"])
        self.assertEqual(mav_voice.status()["voices"]["fr"], "Tom")
        self.assertNotIn("fr", mav_voice.get_settings()["piper"]["chosen"])

    def test_switching_who_speaks_keeps_the_voice_server(self):
        r = mav_voice.save_settings({"base_url": "http://127.0.0.1:1/v1", "speech_model": "", "voice": "",
                                     "transcribe_model": "whisper-1"})
        self.assertTrue(r["ok"], r)
        mav_voice.save_settings({"engine": "piper"})
        s = mav_voice.get_settings()
        self.assertEqual((s["engine"], s["listens"], s["transcribe_model"]), ("piper", True, "whisper-1"))
        self.assertFalse(mav_voice.save_settings({"engine": "telepathy"})["ok"])
        mav_voice.save_settings({"engine": "browser"})
        self.assertFalse(mav_voice.get_settings()["speaks"])
        self.assertIn("browser", mav_voice.speech("Bonjour.", "fr")["error"])

    def test_opening_the_talk_screen_warms_the_voice(self):
        mav_voice.save_settings({"engine": "piper"})
        mav_voice.status("fr-FR")
        self.assertTrue(wait_for(lambda: [c["model"] for c in self.calls("load")] == ["fr_FR-tom-medium.onnx"]))

    def test_settings_see_all_of_it(self):
        st = mav_voice.piper_state()
        self.assertEqual(st["runtime"]["kind"], "python")
        self.assertEqual(st["runtime"]["version"], VERSION)
        self.assertEqual([v["key"] for v in st["installed"]],
                         ["en_US-ryan-medium", "fr_FR-tom-medium", "fr_FR-upmc-medium"])
        self.assertNotIn("speaker_ids", st["installed"][0])
        self.assertEqual(st["suggested"]["fr"], "fr_FR-tom-medium")
        self.assertEqual(st["keys"], {"en": "en_US-ryan-medium", "fr": "fr_FR-tom-medium"})
        self.assertTrue(all("files" not in v for v in st["catalog"]))
        json.dumps(st)  # it goes out as JSON


class Routes(unittest.TestCase):
    def test_only_the_owner_sets_piper_up(self):
        for path in ("/api/voice/piper",):
            self.assertNotIn(path, mav_api.MEMBER_GET)
        for path in ("/api/voice/piper/install", "/api/voice/piper/download", "/api/voice/piper/remove",
                     "/api/voice/piper/use", "/api/voice/save"):
            self.assertNotIn(path, mav_api.MEMBER_POST)
        self.assertIn("/api/voice/speech", mav_api.MEMBER_POST)  # everyone hears it

    def test_the_worker_needs_nothing_from_mav(self):
        src = (ROOT / "dashboard" / "server" / "piper_worker.py").read_text()
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+mav_")


if __name__ == "__main__":
    unittest.main()
