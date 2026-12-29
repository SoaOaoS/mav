"""Settings → Agents and a chat with Claude Code, in a real browser: connect
it, connect GitHub, allow a repository, run a task, talk to it in a chat.

Run: python3 -m unittest tests.test_e2e_agents -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "bot"), str(Path(__file__).resolve().parent)]

import agents_support  # noqa: E402
from agents_support import GITLAB_PAT, PAT, GitHub, GitLab, Runner  # noqa: E402
from e2e_support import Stack, launch, signed_in, sync_playwright, watch_errors  # noqa: E402

SHOTS = os.environ.get("MAV_E2E_SHOTS")  # a folder, to look at the screens


@unittest.skipIf(sync_playwright is None, "playwright not installed")
@unittest.skipUnless(agents_support.sandbox_works(), "needs bubblewrap, git and cryptography")
class AgentsE2E(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gh = GitHub(Path(tmp.name))
        self.addCleanup(self.gh.close)
        self.runner = Runner(self.gh.url)
        self.addCleanup(self.runner.close)
        self.stack = Stack(engine_args=("--word-delay", "0"), env={
            "MAV_RUNNER_URL": self.runner.url, "MAV_RUNNER_TOKEN": agents_support.TOKEN}).__enter__()
        self.addCleanup(self.stack.__exit__, None, None, None)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        try:
            browser = launch(pw)
        except Exception as exc:  # noqa: BLE001
            self.skipTest(f"no Chromium: {exc}")
        self.addCleanup(browser.close)
        # Under the page's own Content-Security-Policy, as people have it.
        self.context = signed_in(browser, self.stack, bypass_csp=False, viewport={"width": 1280, "height": 900})
        self.page = self.context.new_page()
        self.page.set_default_timeout(15000)
        self.errors = watch_errors(self.page)
        self.blocked: list = []
        self.page.on("console", lambda m: "Content Security Policy" in m.text and self.blocked.append(m.text))
        self.addCleanup(lambda: self.assertEqual((self.errors, self.blocked), ([], [])))

    def shot(self, name: str) -> None:
        if SHOTS:
            self.page.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)

    def test_from_connecting_to_working_on_a_repository(self):
        page = self.page
        page.goto(self.stack.url + "#settings/cli")
        card = page.locator('.cli-card[data-provider="claude"]')
        card.locator('[data-status="disconnected"]').wait_for()

        # Sign in: a refused code says so, a good one connects.
        card.locator('[data-cli="connect"]').click()
        page.wait_for_selector("#cliSignIn")
        self.assertTrue(page.get_attribute("#cliSignIn", "href").startswith("https://claude.ai/"))
        self.shot("signin")
        page.fill("#cliCode", "good-code#abc")
        page.click("#modalFoot .btn-primary")
        card.locator('[data-status="connected"]').wait_for()

        # Codex: a code to type on its page, then the window closes by itself.
        codex = page.locator('.cli-card[data-provider="codex"]')
        codex.locator('[data-cli="connect"]').click()
        page.wait_for_selector(".cli-code:has-text('ABCD-12345')")
        page.keyboard.press("Escape")

        # GitHub, by token. It is nowhere in the page afterwards.
        page.wait_for_selector("#modal", state="hidden")
        page.locator('[data-git="github"] [data-cli="git-connect"]').click()
        page.fill("#gitToken", PAT)
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector('[data-git="github"] .badge.ok')
        self.assertNotIn(PAT, page.content())

        page.click("#cliGrantAdd")
        page.check("#grRepos input[value='sam/app']")
        page.select_option("#grMode", "write")
        self.shot("grant")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#cliGrants .badge:has-text('Read and write')")

        page.click("#cliSpaceAdd")
        page.check("#wsRepos input[value='sam/app']")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#cliSpaces :text('sam/app')")

        # A choice on the card is saved.
        page.select_option("#cli-claude-model", "opus")
        page.wait_for_selector(".toast:has-text('Saved.')")

        # A task from the screen, followed line by line.
        page.fill("#cliRunPrompt", "SAY: Looking at it.\nBASH: cat hello.txt\nARGS:")
        page.select_option("#cliRunSpace", "github:sam/app")
        page.click("#cliRunGo")
        page.wait_for_selector('#cliConsoleState[data-status="done"]')
        said = page.text_content("#cliConsoleOut")
        self.assertIn("Looking at it.", said)
        self.assertIn("hello", said)
        self.assertIn('"opus"', said)
        page.wait_for_selector("#cliRuns .badge.ok")

        page.fill("#cliMd", "# Rules\n\n- Be brief.")
        page.click("#cliMdSeg [data-v=preview]")
        page.wait_for_selector("#cliMdPreview li:has-text('Be brief.')")
        page.click("#cliMdSave")
        page.wait_for_selector("#cliMdState:has-text('Saved.')")
        self.shot("agents")

        # In a chat: choose it, its repository, talk to it.
        page.goto(self.stack.url + "#")
        page.click("#composerAgent")
        page.click('#agentMenu [data-agent="claude-code"]')
        page.fill("#chatInput", "SAY: Hello from the agent")
        page.click("#sendBtn")
        page.wait_for_selector(".msg.mav:not(.is-streaming) .bubble:has-text('Hello from the agent')")
        page.evaluate("cliChatDialog()")
        page.wait_for_selector("#chatSpacePick")
        page.select_option("#chatSpacePick", "github:sam/app")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#modal", state="hidden")
        page.fill("#chatInput", "SAY: Changing it\nBASH: echo more >> hello.txt")
        page.click("#sendBtn")
        page.wait_for_selector(".cli-work:has-text('1 file changed')")
        self.shot("chat")

        # It fails: what it wrote stays, and there is a way on.
        page.fill("#chatInput", "SAY: Trying\nFAIL: You've hit your usage limit")
        page.click("#sendBtn")
        page.wait_for_selector(".msg.is-last .cli-fallback")
        self.assertIn("usage limit", page.text_content(".msg.is-last .bubble"))
        self.shot("failed")
        page.reload()
        page.wait_for_selector(".msg.is-last [data-fallback=mav]")
        page.click(".msg.is-last [data-fallback=mav]")
        page.wait_for_selector(".msg.mav.is-last .bubble:has-text('You said')")
        self.assertEqual(page.locator(".msg.me").count(), 3)

    def test_a_gitlab_at_home(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        gl = GitLab(Path(tmp.name))
        self.addCleanup(gl.close)
        page = self.page
        page.goto(self.stack.url + "#settings/cli")
        card = page.locator('[data-git="gitlab"]')
        card.locator(":text('Hosting your own GitLab?')").wait_for()
        card.locator('[data-cli="git-server"]').click()
        page.fill("#gsUrl", "http://gitlab.lan")
        self.assertTrue(page.is_visible("#gsPlain"))
        # Its certificate is not known: said there, and it can be given.
        page.fill("#gsUrl", gl.url)
        self.assertFalse(page.is_visible("#gsPlain"))
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#gsState:has-text('certificate authority')")
        page.wait_for_selector("#modalFoot .btn-primary:has-text('Save anyway')")
        self.shot("gitlab")
        page.fill("#gsCa", gl.ca)
        page.wait_for_selector("#modalFoot .btn-primary:text-is('Save')")
        page.click("#modalFoot .btn-primary")
        page.wait_for_selector("#modal", state="hidden")
        card.locator(f":text('{gl.url.removeprefix('https://')}')").wait_for()

        card.locator('[data-cli="git-connect"]').click()
        page.wait_for_selector("#gitToken")
        page.wait_for_selector("#modalBody :text('personal, project or bot token')")
        self.assertTrue(page.get_attribute("#modalBody a", "href").startswith(gl.url))
        page.fill("#gitToken", GITLAB_PAT)
        page.click("#modalFoot .btn-primary")
        card.locator(".badge.ok").wait_for()
        page.locator('[data-git="gitlab"]').scroll_into_view_if_needed()
        self.shot("gitlab-connected")

    def test_on_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.stack.url + "#settings/cli")
        self.page.wait_for_selector("#cliProviders .cli-card")
        wide = self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        self.assertLessEqual(wide, 0)
        self.shot("phone")


if __name__ == "__main__":
    unittest.main()
