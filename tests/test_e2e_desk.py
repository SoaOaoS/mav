"""Today and the intent bar, in the browser against the fake engine.

What you write takes a form Mav guesses (Ask, Delegate, Every…, Watch,
Remember) and shows before acting; anything but a question is done without
a chat.

Run: python3 -m unittest tests.test_e2e_desk -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class DeskE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(engine_args=("--word-delay", "0")).__enter__()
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

    def page(self):
        context = signed_in(self.browser, self.stack)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url)
        page.wait_for_selector("#chat.is-empty #chatInput", state="visible", timeout=10000)
        return page

    def form(self, page):
        return page.get_attribute("#intentForms [aria-checked=true]", "data-form")

    def type(self, page, text):
        page.fill("#chatInput", text)
        page.dispatch_event("#chatInput", "input")
        page.wait_for_timeout(200)

    def test_the_form_follows_what_you_write(self):
        page = self.page()
        self.assertEqual(self.form(page), "ask")
        self.type(page, "remember that I am vegetarian")
        self.assertEqual(self.form(page), "remember")
        self.assertIn("memory", page.inner_text("#intentWhy"))
        self.type(page, "every monday at 8, send me the tech news")
        self.assertEqual(self.form(page), "routine")
        self.type(page, "tell me when https://example.org/tv drops under 400")
        self.assertEqual(self.form(page), "watch")
        self.type(page, "what time is it in Tokyo?")
        self.assertEqual(self.form(page), "ask")
        # A click wins over the guess, until the box is emptied.
        page.click("#intentForms [data-form=task]")
        self.type(page, "what time is it in Tokyo? and in Lima?")
        self.assertEqual(self.form(page), "task")
        self.type(page, "")
        self.type(page, "hello")
        self.assertEqual(self.form(page), "ask")

    def test_remember_and_routine_need_no_chat(self):
        page = self.page()
        self.type(page, "remember that I am allergic to peanuts")
        page.click("#sendBtn")
        # Straight to memory (here without a database, so memory says it is
        # off): a toast either way, never a chat.
        page.wait_for_selector(".toast", timeout=5000)
        self.assertEqual(page.locator(".msg").count(), 0)
        self.assertTrue(page.evaluate("!state.chat.id"))

        self.type(page, "every friday at 18:00, remind me to water the plants")
        page.click("#sendBtn")
        page.wait_for_selector("#modal:not([hidden]) textarea[name=prompt]", timeout=5000)
        self.assertIn("water the plants", page.input_value("textarea[name=prompt]"))
        self.assertEqual(page.input_value("input[name=time]"), "18:00")

    def test_sending_at_once_reads_it_the_same_way(self):
        """Enter right after pasting, before the guess has run: same form."""
        page = self.page()
        page.fill("#chatInput", "remember that I sleep late on Sundays")
        page.press("#chatInput", "Enter")
        page.wait_for_selector(".toast", timeout=5000)
        self.assertEqual(page.locator(".msg").count(), 0)
        self.assertTrue(page.evaluate("!state.chat.id"))
        # And a question pasted and sent at once still opens a chat.
        page.fill("#chatInput", "what time is it in Lima?")
        page.press("#chatInput", "Enter")
        page.wait_for_function("location.hash.startsWith('#chat/')", timeout=10000)

    def test_delegate_starts_a_background_task(self):
        page = self.page()
        self.type(page, "research the best e-bikes under 2000 euros and compare them")
        self.assertEqual(self.form(page), "task")
        page.click("#sendBtn")
        page.wait_for_selector(".toast:has-text('Delegated')", timeout=5000)
        acts = page.request.get(self.stack.url + "api/actions").json()["actions"]
        self.assertTrue(any("e-bikes" in (a.get("name") or "") for a in acts), acts)
        # Today shows it running, with a link to its chat.
        page.wait_for_selector("#deskRunning:not([hidden]) .desk-item", timeout=5000)

    def test_the_little_mav_watches_then_becomes_the_answer(self):
        page = self.page()
        self.assertTrue(page.locator("#pebble").is_visible())
        page.click("#chatInput")
        page.keyboard.type("where can I eat ramen tonight?", delay=10)
        # Its eye follows the caret (to the left, below it).
        ex = page.evaluate("parseFloat(getComputedStyle(document.querySelector('#pebble')).getPropertyValue('--ex'))")
        self.assertLess(ex, 0)
        self.assertEqual(page.get_attribute("#pebble", "data-mood"), "curious")  # a question
        page.keyboard.press("Enter")
        # It leaves the box, then turns into the reply's avatar.
        page.wait_for_selector(".pebble-ghost", state="attached", timeout=3000)
        page.wait_for_selector(".msg.mav.is-born", timeout=10000)
        page.wait_for_selector(".pebble-ghost", state="detached", timeout=3000)
        self.assertTrue(page.locator("#pebble").is_hidden())  # not a new chat any more
        self.assertEqual(page.locator(".msg.mav .agent-av.is-pebble").count(), 1)

    def test_no_flight_for_who_asked_for_less_motion(self):
        context = signed_in(self.browser, self.stack, reduced_motion="reduce")
        self.addCleanup(context.close)
        page = context.new_page()
        page.goto(self.stack.url)
        page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
        page.fill("#chatInput", "hello there")
        page.press("#chatInput", "Enter")
        page.wait_for_function("document.querySelectorAll('.msg.mav').length === 1", timeout=10000)
        self.assertEqual(page.locator(".pebble-ghost").count(), 0)
        self.assertEqual(page.locator(".msg.mav.is-arriving").count(), 0)


if __name__ == "__main__":
    unittest.main()
