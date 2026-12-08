"""The features of "next", in Chromium against the fake engine: shared text
and app shortcuts, the little Mav's states, "Not quite" on the recap,
follow-ups, figures checked against the pages read, one-time reminders,
goals, projects, the fallback setting, and the week's review on Today.

Run: python3 -m unittest tests.test_e2e_next -v
"""

import http.server
import socketserver
import sys
import threading
import unittest
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import ROOT, Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402

SAY = "[...document.querySelectorAll('.bubble')].some(b => b.textContent.includes(%s))"


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class NextE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = Stack(engine_args=("--word-delay", "0.05")).__enter__()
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

    def page(self, path="", context=None):
        context = context or signed_in(self.browser, self.stack)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.stack.url + path)
        page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
        page.wait_for_selector("#chatInput", state="visible", timeout=10000)
        return page

    def type(self, page, text):
        page.fill("#chatInput", text)
        page.dispatch_event("#chatInput", "input")
        page.wait_for_timeout(200)

    def form(self, page):
        return page.get_attribute("#intentForms [aria-checked=true]", "data-form")

    # ------------------------------------------------------------ phone
    def test_shared_text_lands_in_the_box(self):
        page = self.page("?share=text&text=Look%20at%20this%20https%3A%2F%2Fexample.org%2Fflat")
        page.wait_for_function("document.querySelector('#chatInput').value.includes('example.org/flat')", timeout=5000)
        self.assertNotIn("share=", page.url)  # the address is cleaned
        page.wait_for_selector(".toast:has-text('Shared with Mav')", timeout=3000)

    def test_the_remember_shortcut_picks_the_form(self):
        page = self.page("?src=shortcut&intent=remember")
        page.wait_for_function("document.querySelector('#intentForms [aria-checked=true]')?.dataset.form === 'remember'",
                               timeout=5000)

    def test_the_manifest_offers_sharing_and_shortcuts(self):
        page = self.page()
        m = page.request.get(self.stack.url + "manifest.webmanifest").json()
        self.assertEqual(m["share_target"]["action"], "./share-target")
        self.assertEqual([s["short_name"] for s in m["shortcuts"]], ["New chat", "Talk", "Remember", "Routines"])

    # ------------------------------------------------------------ the little Mav
    def test_the_little_mav_sleeps_while_mav_is_out_of_reach(self):
        context = signed_in(self.browser, self.stack)
        page = self.page(context=context)
        context.route("**/api/**", lambda r: r.abort())
        page.evaluate("api.get('sessions', { retries: 0 }).catch(() => {})")
        page.wait_for_function("document.querySelector('#pebble').dataset.state === 'asleep'", timeout=8000)
        context.unroute("**/api/**")
        page.wait_for_function("!document.querySelector('#pebble').dataset.state", timeout=20000)

    # ------------------------------------------------------------ answers
    def test_not_quite_takes_the_question_back_before_the_work(self):
        with Stack(engine_args=("--word-delay", "0.3")) as stack:
            context = signed_in(self.browser, stack)
            self.addCleanup(context.close)
            page = context.new_page()
            page.goto(stack.url)
            page.wait_for_function("document.body.dataset.mode === 'live'", timeout=10000)
            page.fill("#chatInput", "please research the best ramen near the station")
            page.press("#chatInput", "Enter")
            page.wait_for_selector(".md-part.is-recap .recap-fix", timeout=15000)
            page.click(".recap-fix")
            page.wait_for_function("document.querySelector('#chatInput').value.includes('best ramen')", timeout=15000)
            self.assertEqual(page.locator(".msg.me").count(), 0)
            page.wait_for_selector(".toast:has-text('Taken back')", timeout=3000)

    def test_follow_ups_and_checked_figures_end_the_answer(self):
        page = self.page()
        page.fill("#chatInput", "please research the lunch menu")
        page.press("#chatInput", "Enter")
        page.wait_for_selector(".msg.mav:not(.is-streaming) .next-chip", timeout=20000)
        chips = page.locator(".next-chip").all_inner_texts()
        self.assertEqual(chips, ["Make it a weekly routine", "Tell me more"])
        warn = page.inner_text(".fig-check")
        self.assertIn("Not found in the pages read", warn)
        self.assertIn("11:30", warn)
        # Copy leaves the follow-up line out.
        text = page.evaluate("withoutNext(document.querySelector('.msg.mav')._msg.text)")
        self.assertNotIn("[[next:", text)
        page.click(".next-chip:has-text('Tell me more')")
        page.wait_for_function("document.querySelectorAll('.msg.me').length === 2", timeout=10000)

    # ------------------------------------------------------------ reminders, goals
    def test_a_reminder_is_set_from_one_sentence(self):
        page = self.page()
        self.type(page, "remind me tomorrow at 9am to send the invoice")
        self.assertEqual(self.form(page), "remind")
        page.press("#chatInput", "Enter")
        page.wait_for_selector(".toast:has-text('Reminder set for tomorrow')", timeout=5000)
        jobs = page.request.get(self.stack.url + "api/jobs").json()["jobs"]
        job = next(j for j in jobs if j.get("kind") == "reminder")
        self.assertEqual(job["prompt"], "Send the invoice")
        self.assertRegex(job["at"], r"^\d{4}-\d{2}-\d{2} 09:00$")
        self.assertEqual(page.locator(".msg").count(), 0)

    def test_a_goal_gets_its_form_then_shows_on_today(self):
        page = self.page()
        self.type(page, "my goal is to read 12 books by December")
        self.assertEqual(self.form(page), "goal")
        page.press("#chatInput", "Enter")
        page.wait_for_selector("#modal:not([hidden]) input[name=goal_by]", timeout=5000)
        self.assertRegex(page.input_value("input[name=goal_by]"), r"^\d{4}-12-31$")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector(".toast", timeout=5000)
        page.click("#newChat")
        page.wait_for_selector("#deskGoals:not([hidden]) .goal-track", timeout=8000)
        self.assertIn("Read 12 books", page.inner_text("#deskGoals"))

    # ------------------------------------------------------------ projects
    def test_a_project_keeps_its_chats_together(self):
        page = self.page()
        page.click("#projectNew")
        page.fill("#modal input[name=name]", "Moving to Lyon")
        page.fill("#modal textarea[name=context]", "We move on 1 March. Two cats.")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector(".project-chip.is-on:has-text('Moving to Lyon')", timeout=5000)
        self.assertIn("in Moving to Lyon", page.inner_text(".welcome"))
        page.fill("#chatInput", "which areas are close to a tram?")
        page.press("#chatInput", "Enter")
        page.wait_for_function(SAY % "'You said'", timeout=15000)
        sessions = page.request.get(self.stack.url + "api/sessions").json()["sessions"]
        proj = page.request.get(self.stack.url + "api/projects").json()["projects"][0]
        self.assertEqual(sessions[0]["project"], proj["id"])
        # "All chats" leaves the project; picking it again filters the list.
        page.click("#projectLeave")
        page.click(f".project-chip[data-project='{proj['id']}']")
        page.wait_for_function("document.querySelectorAll('#convList .conv-item').length === 1", timeout=5000)

    # ------------------------------------------------------------ settings
    def test_the_fallback_model_is_saved(self):
        page = self.page("#settings/usage")
        page.wait_for_selector("#fallbackModel", state="visible", timeout=8000)
        page.fill("#fallbackModel", "ollama/llama3.1")
        page.click("#fallbackSave")
        page.wait_for_selector(".toast:has-text('Fallback saved')", timeout=5000)
        self.assertEqual(page.request.get(self.stack.url + "api/usage").json()["fallback_model"], "ollama/llama3.1")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class DemoReview(unittest.TestCase):
    """The week's review on Today, in the public demo (no database needed)."""

    def test_learned_this_week_and_a_project_in_the_demo(self):
        httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "docs")))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        with sync_playwright() as pw:
            b = launch(pw)
            page = b.new_page()
            errors = watch_errors(page)
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/demo/")
            page.wait_for_selector("#deskLearned:not([hidden]) .learned", timeout=10000)
            self.assertIn("Prefers trains to planes", page.inner_text("#deskLearned"))
            page.wait_for_selector(".project-chip:has-text('Weekend in Lyon')", timeout=5000)
            b.close()
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
