"""What the web app does when things do not go to plan, in Chromium against
the fake engine: Mav slow or out of reach, a message that cannot start, a
long pasted text, an answer left running in another chat, a second tab.
The rule: never a blank page or a demo on a real install, never a lost
message, and everything resumes by itself.

Run: python3 -m unittest tests.test_e2e_resilience -v
"""

import http.client
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402

BUBBLES_SAY = "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes(%s))"


class StartRoute(unittest.TestCase):
    """POST /api/run/start: the message in the body, the answer read after."""

    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(engine_args=("--word-delay", "0")).__enter__()
        cls.port = int(cls.stack.url.rstrip("/").rsplit(":", 1)[1])

    @classmethod
    def tearDownClass(cls):
        cls.stack.__exit__(None, None, None)

    def req(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_a_long_message_starts_and_streams(self):
        sid = json.loads(self.req("POST", "/api/session/new", {})[1])["id"]
        text = "Summarise this. " + "A line of a long pasted document. " * 3500  # ~120 KB
        st, body = self.req("POST", "/api/run/start", {"session": sid, "prompt": text, "agent": "assistant"})
        self.assertEqual(st, 200, body)
        st, body = self.req("GET", f"/api/stream?session={sid}&from=0")
        self.assertEqual(st, 200)
        self.assertIn(b"event: done", body)
        self.assertIn(b"Summarise this", body)

    def test_it_needs_a_chat_and_a_message(self):
        self.assertEqual(self.req("POST", "/api/run/start", {"prompt": "hi"})[0], 400)
        sid = json.loads(self.req("POST", "/api/session/new", {})[1])["id"]
        self.assertEqual(self.req("POST", "/api/run/start", {"session": sid, "prompt": "  "})[0], 400)


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class ResilienceE2E(unittest.TestCase):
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

    def page(self, context=None, live=True):
        context = context or signed_in(self.browser, self.stack)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url)
        page.wait_for_selector("#chatInput", state="visible", timeout=10000)
        if live:
            page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
        return page

    def send(self, page, text):
        page.fill("#chatInput", text)
        page.press("#chatInput", "Enter")

    def test_a_failed_first_check_does_not_open_the_demo(self):
        context = signed_in(self.browser, self.stack)
        calls = {"n": 0}

        def flaky(route):
            calls["n"] += 1
            if calls["n"] == 1:
                route.fulfill(status=502, body="bad gateway")
            else:
                route.continue_()

        context.route("**/api/status", flaky)
        page = self.page(context, live=False)
        # The status was read on the second try: the model shows.
        page.wait_for_function("document.querySelector('#engineChipText').textContent.includes('llama3.1')",
                               timeout=10000)
        self.assertEqual(page.evaluate("document.body.dataset.mode"), "live")
        self.assertTrue(page.locator("#demoBanner").is_hidden())
        self.assertGreaterEqual(calls["n"], 2)

    def test_a_message_that_cannot_start_is_kept(self):
        context = signed_in(self.browser, self.stack)
        calls = {"n": 0}

        def engine_down_once(route):
            calls["n"] += 1
            if calls["n"] == 1:
                route.fulfill(status=502, content_type="application/json", body='{"error": "engine down"}')
            else:
                route.continue_()

        context.route("**/api/session/new", engine_down_once)
        page = self.page(context)
        self.send(page, "a question while the engine restarts")
        page.wait_for_selector(".msg.me.is-unsent .unsent-note", timeout=10000)
        self.assertIn("isn't answering", page.inner_text(".unsent-note"))
        self.assertIn("a question while the engine restarts", page.inner_text(".msg.me .bubble"))
        page.click("[data-unsent=again]")
        page.wait_for_function(BUBBLES_SAY % "'You said'", timeout=15000)
        self.assertEqual(page.locator(".msg.me").count(), 1)
        self.assertEqual(page.locator(".is-unsent").count(), 0)

    def test_edit_takes_an_unsent_message_back_into_the_box(self):
        context = signed_in(self.browser, self.stack)
        context.route("**/api/run/start", lambda r: r.fulfill(
            status=503, content_type="application/json", body='{"error": "busy"}'))
        page = self.page(context)
        self.send(page, "please keep these words")
        page.wait_for_selector(".msg.me.is-unsent", timeout=10000)
        page.click("[data-unsent=edit]")
        self.assertEqual(page.input_value("#chatInput"), "please keep these words")
        self.assertEqual(page.locator(".msg.me").count(), 0)

    def test_the_banner_says_when_mav_cannot_be_reached(self):
        context = signed_in(self.browser, self.stack)
        page = self.page(context)
        self.assertTrue(page.locator("#netBanner").is_hidden())
        context.route("**/api/**", lambda r: r.abort())
        page.evaluate("api.get('sessions', { retries: 0 }).catch(() => {})")
        page.wait_for_selector("#netBanner:not([hidden])", timeout=8000)
        self.assertIn("Can't reach Mav", page.inner_text("#netBanner"))
        page.click("#netRetry")  # still out of reach: it stays
        page.wait_for_timeout(600)
        self.assertTrue(page.locator("#netBanner").is_visible())
        # Back: the next check notices it alone, and the banner goes.
        context.unroute("**/api/**")
        page.wait_for_selector("#netBanner", state="hidden", timeout=20000)

    def test_a_long_pasted_text_is_answered_in_the_chat(self):
        page = self.page()
        text = "Summarise this text please. " + "A line of a long pasted document. " * 3000
        page.evaluate("t => { const i = document.querySelector('#chatInput'); i.value = t;"
                      " i.dispatchEvent(new Event('input')); }", text)
        page.wait_for_timeout(200)
        # Length alone does not make it a background task.
        self.assertEqual(page.get_attribute("#intentForms [aria-checked=true]", "data-form"), "ask")
        page.press("#chatInput", "Enter")
        page.wait_for_function(BUBBLES_SAY % "'You said'", timeout=20000)

    def test_leaving_a_chat_mid_answer_closes_its_connection(self):
        with Stack(engine_args=("--word-delay", "0.25", "--multi-step")) as stack:
            context = signed_in(self.browser, stack)
            self.addCleanup(context.close)
            page = context.new_page()
            page.goto(stack.url)
            page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
            self.send(page, "a long answer, please")
            page.wait_for_function("location.hash.startsWith('#chat/')", timeout=10000)
            chat = page.evaluate("location.hash")
            page.wait_for_function(BUBBLES_SAY % "'You said'", timeout=15000)
            page.click("#newChat")
            # Still running server-side, but without a connection of its own.
            state = page.evaluate("[...streams.values()].map(s => [s.detached, !!s.ctl, s.done])")
            self.assertEqual(state, [[True, False, False]])
            # The light check settles it once it ends.
            page.wait_for_function("streams.size === 0", timeout=30000)
            page.evaluate(f"location.hash = '{chat}'")
            page.wait_for_function(BUBBLES_SAY % "'point two'", timeout=10000)
            self.assertEqual(page.locator(".msg.mav").count(), 1)

    def test_another_tab_s_answer_shows_on_return(self):
        context = signed_in(self.browser, self.stack)
        one = self.page(context)
        self.send(one, "first tab question")
        one.wait_for_function(BUBBLES_SAY % "'You said'", timeout=15000)
        two = context.new_page()
        two.goto(one.url)
        two.wait_for_function(BUBBLES_SAY % "'first tab question'", timeout=10000)
        self.send(two, "second tab follow up")
        two.wait_for_function("document.querySelectorAll('.msg.mav').length === 2"
                              " && !document.body.classList.contains('is-thinking')", timeout=15000)
        one.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        one.wait_for_function(BUBBLES_SAY % "'second tab follow up'", timeout=10000)

    def test_the_recap_comes_before_the_steps(self):
        page = self.page()
        # ("research…" at the start would be a task for the background.)
        self.send(page, "please research the best ramen near the station")
        page.wait_for_selector(".msg.mav .md-part.is-recap", timeout=15000)
        recap = page.inner_text(".msg.mav .md-part.is-recap")
        self.assertIn("You'd like me to look into", recap)
        # The recap is the first thing in the answer, the steps come after it.
        order = page.evaluate("""[...document.querySelector('.msg.mav .bubble').children]
            .map(c => c.classList.contains('is-recap') ? 'recap' : c.classList.contains('msg-tools') ? 'tools' : 'text')""")
        self.assertEqual(order[:2], ["recap", "tools"])


if __name__ == "__main__":
    unittest.main()
