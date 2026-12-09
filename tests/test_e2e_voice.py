"""Talking with Mav, out loud, in Chromium against the fake engine. The
browser's voice and speech recognition are simulated (tests/voice_stub.js):
the tests speak with __hear("…") and read what Mav said in __said.

Run: python3 -m unittest tests.test_e2e_voice -v
"""

import http.server
import io
import json
import math
import socketserver
import struct
import sys
import threading
import unittest
import wave
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import ROOT, Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402

STUB = (ROOT / "tests" / "voice_stub.js").read_text()
PHASE = "document.querySelector('#voice').dataset.phase === %r"
SAID = "window.__said.some(s => s.text.includes(%r))"


def tone(seconds=0.4, rate=16000) -> bytes:
    """A short WAV: what the fake voice server says."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / rate * 2 * math.pi * 220)))
                               for i in range(int(seconds * rate))))
    return buf.getvalue()


class VoiceServer(http.server.BaseHTTPRequestHandler):
    said: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        VoiceServer.said.append(body.get("input", ""))
        out = tone()
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class VoiceE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(engine_args=("--word-delay", "0.02")).__enter__()
        cls.pw = sync_playwright().start()
        try:
            cls.browser = launch(cls.pw)
        except Exception as exc:  # noqa: BLE001
            cls.pw.stop()
            cls.stack.__exit__(None, None, None)
            raise unittest.SkipTest(f"no Chromium: {exc}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.stack.__exit__(None, None, None)

    def page(self, locale="fr-FR", **ctx):
        context = signed_in(self.browser, self.stack, locale=locale, **ctx)
        context.add_init_script(STUB)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url)
        page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
        return page

    def talk(self, page):
        """Open the voice screen; Mav says hello, then listens."""
        page.click("#chatVoice")
        page.wait_for_selector("#voice:not([hidden])", timeout=3000)
        page.wait_for_function("window.__listening === true", timeout=8000)

    def said(self, page):
        return [s["text"] for s in page.evaluate("window.__said")]

    def test_a_conversation_out_loud(self):
        page = self.page()
        self.talk(page)
        hello = page.evaluate("window.__said[0]")
        self.assertEqual(hello["text"], "Oui ? Je t'écoute.")
        self.assertEqual(hello["voice"], "Thomas")  # a man's voice, in French, over the default one
        page.wait_for_selector("#voiceStatus:has-text('Listening')")
        self.assertTrue(page.evaluate("__hear('quel temps fera-t-il demain à Lyon ?')"))
        self.assertIn("quel temps fera-t-il demain", page.inner_text("#voiceYou"))
        # The answer is asked for out loud (the voice prompt reached the
        # engine), and said a sentence at a time while it is written.
        page.wait_for_function(SAID % "That's all for now.", timeout=15000)
        lines = self.said(page)[1:]
        self.assertEqual(lines[0], "You asked me: quel temps fera-t-il demain à Lyon.")
        self.assertGreaterEqual(len(lines), 3)
        # Hands-free: it listens again.
        page.wait_for_function("window.__listening === true", timeout=5000)
        # It is an ordinary chat: all of it is there after.
        page.click("#voiceClose")
        page.wait_for_selector("#voice", state="hidden", timeout=3000)
        self.assertIn("quel temps fera-t-il demain", page.inner_text(".msg.me"))
        self.assertIn("I'll keep it short", page.inner_text(".msg.mav"))
        self.assertFalse(page.evaluate("window.__listening === true"))

    def test_a_tap_interrupts_and_mav_listens(self):
        page = self.page()
        self.talk(page)
        page.evaluate("window.__sayMs = 4000")
        page.evaluate("__hear('raconte-moi une histoire')")
        page.wait_for_function(PHASE % "speaking", timeout=15000)
        n = len(self.said(page))
        page.click("#voiceStage")
        page.wait_for_function(PHASE % "listening", timeout=3000)
        page.wait_for_timeout(600)
        self.assertEqual(len(self.said(page)), n)  # nothing more is said

    def test_saying_goodbye_ends_it(self):
        page = self.page()
        self.talk(page)
        page.evaluate("__hear('au revoir')")
        page.wait_for_selector("#voice", state="hidden", timeout=5000)
        self.assertEqual(self.said(page)[-1], "À plus tard !")
        self.assertEqual(page.locator(".msg").count(), 0)  # nothing asked

    def test_silence_twice_then_it_waits_for_a_tap(self):
        page = self.page()
        self.talk(page)
        page.evaluate("__quiet()")
        page.wait_for_function("window.__listening === true", timeout=3000)
        page.evaluate("__quiet()")
        page.wait_for_function(PHASE % "idle", timeout=3000)
        self.assertEqual(page.inner_text("#voiceStatus"), "Tap Mav to talk")
        page.click("#voiceMic")
        page.wait_for_function("window.__listening === true", timeout=3000)

    def test_typing_instead_mav_still_answers_out_loud(self):
        page = self.page(locale="en-US")
        self.talk(page)
        self.assertEqual(page.evaluate("window.__said[0].voice"), "Microsoft Guy Online (Natural) - English (United States)")
        page.click("#voiceType")
        page.fill("#voiceInput", "what time is it in Lima")
        page.press("#voiceInput", "Enter")
        page.wait_for_function(SAID % "You asked me: what time is it in Lima.", timeout=15000)

    def test_the_voice_and_its_speed_are_chosen_on_the_device(self):
        page = self.page()
        self.talk(page)
        page.click("#voiceTune")
        options = page.locator("#voiceChoice option").all_inner_texts()
        self.assertEqual(options[0], "Automatic: Thomas")
        self.assertIn("Thomas · man's voice", options)
        self.assertIn("Amélie · woman's voice", options)
        page.select_option("#voiceChoice", "amelie")
        page.fill("#voiceRate", "1.2")
        page.dispatch_event("#voiceRate", "input")
        page.click("#voiceTest")
        page.wait_for_function(SAID % "Salut, c'est Mav", timeout=5000)
        last = page.evaluate("window.__said.at(-1)")
        self.assertEqual((last["voice"], last["rate"]), ("Amélie", 1.2))

    def test_markdown_is_never_read_out(self):
        page = self.page()
        said = page.evaluate("""spokenText(
          "## Plan\\n- **Train** at 9:10 [SNCF](https://sncf.com) 🚆\\n- Lunch\\n\\n| a | b |\\n|---|---|\\n"
          + "```py\\nprint(1)\\n```\\nSee https://x.org now.\\n[[next: Book it | More]]")""")
        self.assertEqual(said, "Plan. Train at 9:10 SNCF. Lunch. See now.")

    def test_a_helper_works_while_the_call_goes_on(self):
        page = self.page(locale="en-US")
        self.talk(page)
        page.evaluate("__hear('look up a ramen place near the station')")
        # Mav answers at once and hands the search to a helper...
        page.wait_for_function(SAID % "I'll look into it", timeout=15000)
        self.assertFalse(any("[[task" in t or "ramen place near" in t for t in self.said(page)))
        page.wait_for_selector("#voiceHelpers .vh", timeout=8000)
        # ...whose report it tells, as soon as nobody is talking.
        page.wait_for_function(SAID % "The helper found three good options", timeout=20000)
        page.click("#voiceHangup")
        page.wait_for_selector("#voice", state="hidden", timeout=3000)
        # In the chat: how the question came, the work handed over, the report.
        self.assertEqual(page.inner_text(".msg.me .via-tag"), "Said on a call")
        self.assertEqual(page.text_content(".md-task-main strong"), "Handed to a helper")
        card = page.locator(".msg.me.via-task")
        self.assertEqual(card.locator(".hc-main strong").text_content(), "Helper's report")
        card.locator("[data-act=report]").click()
        self.assertIn("Ichiran", card.locator(".helper-report").inner_text())
        page.reload()
        page.wait_for_selector(".msg.me.via-task", timeout=8000)
        self.assertEqual(page.locator(".msg.me .via-tag[data-via=voice]").count(), 1)

    def test_talking_over_mav_cuts_it_off(self):
        page = self.page()
        self.talk(page)
        page.evaluate("window.__sayMs = 6000")
        page.evaluate("__hear('raconte-moi une longue histoire')")
        page.wait_for_function(PHASE % "speaking", timeout=15000)
        # What it was saying goes with the next words.
        page.evaluate("interruptVoice()")
        page.wait_for_function(PHASE % "listening", timeout=3000)
        page.evaluate("window.__sayMs = 250")
        sent = []
        page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/run/start") else None)
        page.evaluate("__hear('non, plutôt une courte')")
        page.wait_for_function(SAID % "You asked me: non, plutôt une courte", timeout=15000)
        self.assertTrue(sent and sent[-1].get("cut", "").startswith("You asked me"), sent)
        self.assertEqual(sent[-1]["via"], "voice")

    def test_while_piper_gets_ready_mavs_words_are_written_not_said(self):
        page = self.page()
        prep = {"speaks": False, "listens": False, "voice": "", "engine": "piper", "langs": [],
                "preparing": {"state": "downloading", "lang": "fr", "key": "fr_FR-tom-medium",
                              "done": 30, "total": 60, "error": "", "hint": ""}}
        page.route("**/api/voice?*", lambda route: route.fulfill(json={**prep, "status": prep}))
        page.click("#chatVoice")
        page.wait_for_function("document.querySelector('#voiceSaid').textContent.includes(\"t'écoute\")",
                               timeout=5000)
        self.assertIn("Je prépare ma voix… 50 %", page.inner_text("#voicePrep"))
        page.wait_for_function("window.__listening === true", timeout=8000)
        self.assertEqual(self.said(page), [])  # never the browser's voice meanwhile

    def test_how_a_message_came_is_shown_under_it(self):
        page = self.page()
        page.evaluate("send('remind me to water the plants', { via: 'dictation' })")
        page.wait_for_selector(".msg.mav:not(.is-streaming)", timeout=10000)
        self.assertEqual(page.inner_text(".msg.me .via-tag"), "Dictated")
        page.reload()
        page.wait_for_selector(".msg.me .via-tag[data-via=dictation]", timeout=8000)

    def test_the_voice_server_speaks_when_there_is_one(self):
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), VoiceServer)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        VoiceServer.said = []
        page = self.page()
        r = page.request.post(self.stack.url + "api/voice/save", data={
            "base_url": f"http://127.0.0.1:{httpd.server_address[1]}/v1", "speech_model": "tts-1", "voice": "onyx"})
        self.assertTrue(r.json()["ok"], r.text())
        self.addCleanup(lambda: page.request.post(self.stack.url + "api/voice/save", data={"base_url": ""}))
        audio = page.request.post(self.stack.url + "api/voice/speech", data={"text": "Hi."})
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        page.click("#chatVoice")
        page.wait_for_function("window.__listening === true", timeout=10000)
        self.assertIn("Oui ? Je t'écoute.", VoiceServer.said)
        self.assertEqual(self.said(page), [])  # not the browser's voice


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class DemoVoice(unittest.TestCase):
    def test_the_demo_talks_too(self):
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "docs")))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        with sync_playwright() as pw:
            b = launch(pw)
            ctx = b.new_context(locale="en-US")
            ctx.add_init_script(STUB)
            page = ctx.new_page()
            errors = watch_errors(page)
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/demo/")
            page.wait_for_selector("#chatVoice", state="visible", timeout=10000)
            page.click("#chatVoice")
            page.wait_for_function("window.__listening === true", timeout=8000)
            page.evaluate("__hear('do I need an umbrella?')")
            page.wait_for_function("window.__said.length >= 3", timeout=15000)
            spoken = " ".join(s["text"] for s in page.evaluate("window.__said")[1:])
            self.assertNotRegex(spoken, r"[*|#`]")
            b.close()
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
