"""Piper in the browser: the owner chooses it in Settings, downloads a man's
voice from the (fake) Piper voice list, hears it, and Mav then talks with
it. Piper itself is the fake of tests/piper_support.py; the browser's voice
and speech recognition are tests/voice_stub.js.

Run: python3 -m unittest tests.test_e2e_piper -v
"""

import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import ROOT, Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402
from piper_support import VERSION, VoiceList, make_venv, read_log, wait_for  # noqa: E402

STUB = (ROOT / "tests" / "voice_stub.js").read_text()


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class PiperE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="mav-piper-e2e-"))
        cls.log = cls.tmp / "fake.log"
        cls.voices = VoiceList()
        cls.voices.add("fr_FR-tom-medium")
        cls.voices.add("fr_FR-siwis-medium")
        cls.voices.add("fr_FR-upmc-medium", {"jessica": 0, "pierre": 1})
        cls.voices.add("en_US-ryan-medium")
        python = make_venv(cls.tmp / "venv")
        cls.stack = Stack(engine_args=("--word-delay", "0.01"), env={
            "MAV_PIPER_PYTHON": str(python), "MAV_PIPER_VOICES_URL": cls.voices.url,
            "FAKE_PIPER_LOG": str(cls.log)}).__enter__()
        cls.pw = sync_playwright().start()
        try:
            cls.browser = launch(cls.pw)
        except Exception as exc:  # noqa: BLE001
            cls.tearDownClass()
            raise unittest.SkipTest(f"no Chromium: {exc}")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "browser", None):
            cls.browser.close()
        if getattr(cls, "pw", None):
            cls.pw.stop()
        cls.stack.__exit__(None, None, None)
        cls.voices.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, locale="fr-FR"):
        context = signed_in(self.browser, self.stack, locale=locale)
        context.add_init_script(STUB)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url + "#settings/general")
        page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
        page.wait_for_selector("#voiceServerRow:not([hidden])", timeout=10000)
        return page

    def said_by_piper(self):
        return [c["text"] for c in read_log(self.log) if c["op"] == "say"]

    def test_1_the_owner_sets_piper_up_and_mav_talks_with_it(self):
        page = self.page()
        page.click("[data-voice-engine='piper']")
        page.wait_for_selector("#piperPanel:not([hidden])")
        page.wait_for_selector(f"#piperRunTitle:has-text('Piper {VERSION} is ready')", timeout=10000)
        self.assertEqual(page.input_value("#piperLang"), "fr")  # the device's language first
        # Mav's own short list shows while Piper's is fetched, then Piper's.
        page.wait_for_function("!document.querySelector('#piperFoot').textContent.includes('short list')",
                               timeout=10000)
        # The short list: the suggested man's voice first, the woman's behind "More voices".
        page.wait_for_selector("[data-key='fr_FR-tom-medium'] [data-piper-get]")
        keys = page.eval_on_selector_all("#piperVoices [data-key]", "els => els.map(e => e.dataset.key)")
        self.assertEqual(keys, ["fr_FR-tom-medium", "fr_FR-upmc-medium"])
        tom = page.locator("[data-key='fr_FR-tom-medium']")
        self.assertIn("Suggested", tom.inner_text())
        self.assertIn("Man's voice", tom.inner_text())
        page.click("#piperMore")
        page.wait_for_selector("[data-key='fr_FR-siwis-medium']")
        page.click("#piperMore")
        # Download it: once it is here, it speaks French.
        page.click("[data-key='fr_FR-tom-medium'] [data-piper-get]")
        page.wait_for_selector("[data-key='fr_FR-tom-medium'] .piper-used", timeout=15000)
        self.assertTrue((self.stack.tmp / "piper" / "voices" / "fr_FR-tom-medium.onnx").exists())
        page.wait_for_selector("#voiceServerText:has-text('Tom')", timeout=5000)
        # Hear it.
        with page.expect_response(lambda r: r.url.endswith("/api/voice/speech")) as resp:
            page.click("#piperTest")
        self.assertEqual(resp.value.headers["content-type"], "audio/wav")
        self.assertIn("Bonjour, je suis Mav. Voilà ma voix.", self.said_by_piper())
        # Talk: the hello and the answer are Piper's, not the browser's.
        page.click("#voiceFromSettings")
        page.wait_for_function("window.__listening === true", timeout=10000)
        self.assertIn("Oui ? Je t'écoute.", self.said_by_piper())
        self.assertEqual(page.evaluate("window.__said"), [])
        page.evaluate("__hear('quelle heure est-il ?')")
        self.assertTrue(wait_for(lambda: any("You asked me" in t for t in self.said_by_piper()), 15))
        page.wait_for_function("window.__listening === true", timeout=10000)
        self.assertEqual(page.evaluate("window.__said"), [])
        page.click("#voiceClose")

    def test_2_a_language_piper_has_no_voice_for_is_said_by_the_browser(self):
        # After test 1, Piper speaks French only: in English, the browser speaks.
        page = self.page(locale="en-US")
        page.wait_for_selector("[data-voice-engine='piper'][aria-pressed='true']", timeout=5000)
        before = len(self.said_by_piper())
        page.click("#voiceFromSettings")
        page.wait_for_function("window.__listening === true", timeout=10000)
        self.assertEqual(page.evaluate("window.__said[0].text"), "Hi! I'm listening.")
        time.sleep(0.3)
        self.assertEqual(len(self.said_by_piper()), before)
        page.click("#voiceClose")

    def test_3_choosing_a_speaker_and_removing_a_voice(self):
        page = self.page()
        page.wait_for_selector("#piperPanel:not([hidden])", timeout=5000)
        page.click("[data-key='fr_FR-upmc-medium'] [data-piper-get]")
        page.wait_for_selector("[data-key='fr_FR-upmc-medium'] [data-piper-use]", timeout=15000)
        # A voice with two speakers: the man's is chosen first.
        self.assertEqual(page.input_value("[data-piper-speaker='fr_FR-upmc-medium']"), "pierre")
        page.click("[data-key='fr_FR-upmc-medium'] [data-piper-use]")
        page.wait_for_selector("[data-key='fr_FR-upmc-medium'] .piper-used", timeout=5000)
        page.wait_for_selector("#voiceServerText:has-text('Pierre')", timeout=5000)
        page.select_option("[data-piper-speaker='fr_FR-upmc-medium']", "jessica")
        page.wait_for_selector("#voiceServerText:has-text('Jessica')", timeout=5000)
        # Removed (after asking): Tom speaks French again.
        page.click("[data-key='fr_FR-upmc-medium'] [data-piper-remove]")
        page.click("#modal button:has-text('Remove')")
        page.wait_for_selector("[data-key='fr_FR-upmc-medium'] [data-piper-get]", timeout=5000)
        page.wait_for_selector("[data-key='fr_FR-tom-medium'] .piper-used", timeout=5000)
        self.assertFalse((self.stack.tmp / "piper" / "voices" / "fr_FR-upmc-medium.onnx").exists())

    def test_4_back_to_the_browsers_voice(self):
        page = self.page()
        page.click("[data-voice-engine='browser']")
        page.wait_for_selector("#piperPanel", state="hidden")
        page.wait_for_selector("#voiceServerText:has-text(\"this browser's voice\")")
        r = page.request.get(self.stack.url + "api/voice")
        self.assertEqual((r.json()["engine"], r.json()["speaks"]), ("browser", False))
        page.click("[data-voice-engine='piper']")  # and Piper again, voices kept
        page.wait_for_selector("[data-key='fr_FR-tom-medium'] .piper-used", timeout=5000)


if __name__ == "__main__":
    unittest.main()
