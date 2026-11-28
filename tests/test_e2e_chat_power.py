"""Chat tools in the browser: edit a question and send it again, regenerate
an answer cleanly, continue in a new chat from an answer, compact a chat.

Run: python3 -m unittest tests.test_e2e_chat_power -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class ChatPowerE2E(unittest.TestCase):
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
        page.wait_for_selector("#chatInput", state="visible", timeout=10000)
        return page

    def ask(self, page, text):
        n = page.locator(".msg.mav").count()
        page.fill("#chatInput", text)
        page.click("#sendBtn")
        page.wait_for_function(
            "n => document.querySelectorAll('.msg.mav').length > n && !document.querySelector('.msg.mav.is-streaming')"
            " && document.querySelector('#sendBtn') && !document.querySelector('#sendBtn').hidden",
            arg=n, timeout=15000)

    def server_texts(self, page, sid):
        res = page.request.get(self.stack.url + f"api/session?id={sid}").json()
        return [(m["role"], m["text"]) for m in res["messages"]]

    def sid(self, page):
        return page.evaluate("state.chat.id")

    def test_edit_regenerate_fork_compact(self):
        page = self.page()
        self.ask(page, "first question")
        self.ask(page, "second question")
        sid = self.sid(page)

        # Edit the last question: it leaves the chat and comes back in the box.
        page.locator(".msg.me").last.hover()
        page.locator(".msg.me").last.locator("[data-act=edit]").click()
        page.wait_for_function("document.querySelector('#chatInput').value === 'second question'")
        self.assertEqual(page.locator(".msg.me").count(), 1)
        page.fill("#chatInput", "second question, edited")
        page.click("#sendBtn")
        page.wait_for_function("!!document.querySelector('.msg.mav.is-last') && "
                               "document.querySelectorAll('.msg.me').length === 2 && "
                               "!document.querySelector('.msg.mav.is-streaming')", timeout=15000)
        mine = [t for r, t in self.server_texts(page, sid) if r == "me"]
        self.assertEqual(mine, ["first question", "second question, edited"])

        # Regenerate: the question stays once, the answer is new.
        page.wait_for_timeout(300)
        page.locator(".msg.mav.is-last [data-act=retry]").click()
        page.wait_for_function("document.querySelectorAll('.msg.me').length === 2 && "
                               "!document.querySelector('.msg.mav.is-streaming') && "
                               "document.querySelectorAll('.msg.mav').length === 2", timeout=15000)
        page.wait_for_timeout(500)
        mine = [t for r, t in self.server_texts(page, sid) if r == "me"]
        self.assertEqual(mine, ["first question", "second question, edited"])

        # Continue in a new chat from the first answer.
        page.locator(".msg.mav").first.hover()
        page.locator(".msg.mav").first.locator("[data-act=fork]").click()
        page.wait_for_function("s => state.chat.id && state.chat.id !== s", arg=sid, timeout=10000)
        copy = self.sid(page)
        self.assertEqual([r for r, _ in self.server_texts(page, copy)], ["me", "mav"])
        page.wait_for_function("document.querySelectorAll('.msg.me').length === 1")
        self.assertIn("(copy)", page.inner_text("#chatTitle"))

        # Compact the copy: a note says so, the chat goes on.
        page.click("#chatMenuBtn")
        page.click("#compactBtn")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector(".divider:has-text('summarised')", timeout=10000)
        self.ask(page, "and after the summary?")


if __name__ == "__main__":
    unittest.main()
