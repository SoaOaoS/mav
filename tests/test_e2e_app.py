"""The web app end to end, in Chromium against the fake engine.

Sign in, send a message and see the tool steps in order, create a routine,
reload a chat and keep its history, use the phone layout. Skipped when
Playwright is not installed; CI installs it.

Run: python3 -m unittest tests.test_e2e_app -v
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import PASSWORD, Stack, launch, new_context, signed_in, sync_playwright, wait_or_explain, watch_errors  # noqa: E402


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class AppE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(engine_args=("--word-delay", "0.01")).__enter__()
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

    def page(self, **ctx):
        context = signed_in(self.browser, self.stack, **ctx)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url)
        page.wait_for_selector("#chatInput", state="visible", timeout=10000)
        return page

    def send(self, page, text: str) -> None:
        page.fill("#chatInput", text)
        page.click("#sendBtn")

    # ------------------------------------------------------------------ tests
    def test_1_sign_in(self):
        """First visit asks for a password; afterwards it asks to sign in."""
        with Stack() as stack:
            context = new_context(self.browser)
            page = context.new_page()
            page.goto(stack.url)
            page.wait_for_selector("#authGate:not([hidden])", timeout=8000)
            page.fill("#authPassword", PASSWORD)
            page.fill("#authPassword2", PASSWORD)
            page.click("#authSubmit")
            wait_or_explain(page, stack, "#authGate", "hidden")
            context.close()
            # A new device: wrong password first, then the right one.
            context = new_context(self.browser)
            page = context.new_page()
            page.goto(stack.url)
            page.wait_for_selector("#authGate:not([hidden])", timeout=8000)
            self.assertTrue(page.locator("#authPassword2").is_hidden())
            page.fill("#authPassword", "not-the-password")
            page.click("#authSubmit")
            page.wait_for_selector("#authError:not([hidden])", timeout=5000)
            page.fill("#authPassword", PASSWORD)
            page.click("#authSubmit")
            wait_or_explain(page, stack, "#authGate", "hidden")
            context.close()

    def test_2_message_shows_tool_steps_in_order(self):
        page = self.page()
        self.send(page, "please research the best bakeries in Lyon")
        # The helper step and the page it read, then the answer itself.
        page.wait_for_function("document.querySelectorAll('.tool-step').length >= 2", timeout=15000)
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('You said'))",
            timeout=20000)
        numbers = page.locator(".tool-step .tool-n").all_inner_texts()
        self.assertGreaterEqual(len(numbers), 2)
        self.assertEqual(numbers, [str(i + 1) for i in range(len(numbers))])
        # Once the answer has settled, a step opens to show its details.
        page.wait_for_function("!document.querySelector('.msg.is-streaming')", timeout=20000)
        page.wait_for_timeout(300)
        page.locator(".tool-step summary").first.click()
        page.wait_for_selector(".tool-step[open] .tool-body", timeout=3000)

    def test_2b_a_reply_shows_it_is_working_before_its_first_word(self):
        page = self.page()
        self.send(page, "hello, how are you?")
        # The fake engine waits a second before answering: the reply is there
        # at once, saying it is thinking, then the answer replaces it.
        page.wait_for_selector(".msg.is-waiting .thinking-row.is-wait .wait-label", timeout=3000)
        self.assertIn("Thinking", page.locator(".msg.is-waiting .wait-label").inner_text())
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('You said'))",
            timeout=20000)
        self.assertEqual(page.locator(".thinking-row.is-wait").count(), 0)

    def test_3_create_a_routine(self):
        page = self.page()
        page.goto(self.stack.url + "#routines")
        page.click("#routineNew")
        page.wait_for_function("document.activeElement && document.activeElement.name === 'prompt'", timeout=3000)
        page.fill("textarea[name=prompt]", "Tell me if I need an umbrella today.")
        page.fill("input[name=name]", "Umbrella")
        page.fill("input[name=time]", "07:30")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#routineList :text('Umbrella')", timeout=8000)
        jobs_file = self.stack.tmp / "jobs.json"
        job = None
        for _ in range(50):  # the list can show before the file is read back
            jobs = json.loads(jobs_file.read_text()) if jobs_file.exists() else []
            job = next((j for j in jobs if j.get("name") == "Umbrella"), None)
            if job:
                break
            page.wait_for_timeout(100)
        self.assertIsNotNone(job, jobs_file.read_text() if jobs_file.exists() else "no jobs.json")
        self.assertEqual(job["time"], "07:30")
        self.assertEqual(job["prompt"], "Tell me if I need an umbrella today.")
        self.assertNotIn("channels", job)  # no other channel set up: reports go everywhere

    def test_3b_ideas_are_one_click_away(self):
        """Ideas: a routine opens filled in and is saved as is; a one-off
        request lands in the message box, its first blank selected."""
        page = self.page()
        page.click("#suggestions [data-goto='ideas']")
        page.wait_for_selector("#ideaGrid .idea", timeout=5000)
        self.assertGreaterEqual(page.locator("#ideaGrid .idea").count(), 15)
        page.click("#ideaTabs [data-icat='home']")
        page.locator(".idea", has_text="Meal plan and shopping list").locator("[data-idea-use]").click()
        page.wait_for_selector("textarea[name=prompt]", timeout=3000)
        self.assertIn("shopping list", page.input_value("textarea[name=prompt]"))
        self.assertEqual(page.input_value("input[name=name]"), "Weekly meal plan")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#routineList :text('Weekly meal plan')", timeout=8000)

        page.goto(self.stack.url + "#ideas")
        page.click("#ideaTabs [data-icat='travel']")
        page.locator(".idea", has_text="A cheaper flight alert").locator("[data-idea-use]").click()
        page.wait_for_function("document.querySelector('#chatInput').value.startsWith('/watch')", timeout=3000)
        selected = page.evaluate("(() => { const t = document.querySelector('#chatInput');"
                                 " return t.value.slice(t.selectionStart, t.selectionEnd); })()")
        self.assertEqual(selected, "[city]")

    def test_4_reload_keeps_the_history(self):
        page = self.page()
        # A question (a sentence starting with "remember" would go to memory).
        self.send(page, "what rhymes with pistachio?")
        page.wait_for_function("location.hash.startsWith('#chat/')", timeout=10000)
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('You said'))",
            timeout=20000)
        url = page.url
        page.reload()
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('pistachio'))",
            timeout=10000)
        self.assertEqual(page.url, url)
        texts = " ".join(page.locator(".bubble").all_inner_texts())
        self.assertIn("pistachio", texts)
        self.assertIn("You said", texts)
        # The question and its answer each show once after the reload.
        self.assertEqual(page.locator(".msg.me").count(), 1)
        self.assertEqual(texts.count("You said"), 1)

    def test_4a_a_message_sent_while_the_app_starts_waits_for_it(self):
        """Before the app knows it is live, a message must not get the demo's answer."""
        context = signed_in(self.browser, self.stack)
        self.addCleanup(context.close)
        # Hold the first status check back, as a slow server would.
        context.add_init_script(
            "(() => { const f = window.fetch; window.fetch = (u, o) => String(u).includes('api/status')"
            " ? new Promise(r => setTimeout(r, 1500)).then(() => f(u, o)) : f(u, o); })();")
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url)
        page.wait_for_selector("#chatInput", state="visible", timeout=10000)
        # Enter, not a click: a click waits for the start-up screen to go.
        page.fill("#chatInput", "what time is it in Lima?")
        page.press("#chatInput", "Enter")
        # While it starts, the words stay in the box and the send button
        # shows it is on its way: nothing seems to vanish.
        self.assertEqual(page.input_value("#chatInput"), "what time is it in Lima?")
        self.assertIn("is-sending", page.get_attribute("#chatForm", "class") or "")
        page.wait_for_function("location.hash.startsWith('#chat/')", timeout=10000)
        self.assertEqual(page.input_value("#chatInput"), "")
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('You said'))",
            timeout=20000)
        self.assertEqual(page.evaluate("document.body.dataset.mode"), "live")
        self.assertNotIn("live demo", " ".join(page.locator(".bubble").all_inner_texts()))

    def test_4b_a_short_window_still_reaches_the_bottom(self):
        # The new-chat screen taller than the window scrolls, from its top to
        # its bottom, instead of being cut at both ends.
        page = self.page(viewport={"width": 1100, "height": 380})
        page.wait_for_selector("#chat.is-empty #chatInput", state="visible", timeout=8000)
        page.evaluate("document.querySelector('#chat').scrollTop = 1e6")
        cut = page.evaluate("""(() => {
            const chat = document.querySelector('#chat').getBoundingClientRect();
            const kids = [...document.querySelectorAll('#chat > *')].filter(e => e.offsetParent && getComputedStyle(e).position !== 'absolute');
            const last = kids[kids.length - 1].getBoundingClientRect();
            const first = kids[0];
            return { bottom: last.bottom - chat.bottom, top: first.offsetTop };
        })()""")
        self.assertLessEqual(cut["bottom"], 1, "the bottom of the new-chat screen is out of reach")
        self.assertGreaterEqual(cut["top"], 0, "the top of the new-chat screen is cut")

    def test_5_phone_layout(self):
        page = self.page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        self.assertTrue(page.locator("#menuBtn").is_visible())
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
        self.assertFalse(overflow, "the page scrolls sideways on a phone")
        page.click("#menuBtn")
        page.wait_for_function(
            "(() => { const r = document.querySelector('#sidebar').getBoundingClientRect();"
            " return r.left >= -1 && r.right > 100; })()", timeout=3000)
        page.click("#sidebar [data-view='routines']")
        page.wait_for_function("location.hash.startsWith('#routines')", timeout=3000)
        self.send_from_phone(page)

    def send_from_phone(self, page):
        page.goto(self.stack.url)
        page.wait_for_selector("#chatInput", state="visible", timeout=8000)
        self.send(page, "hello from my phone")
        page.wait_for_function(
            "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes('hello from my phone'))",
            timeout=15000)


if __name__ == "__main__":
    unittest.main()
