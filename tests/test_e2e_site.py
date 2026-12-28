"""The website and its documentation (docs/), in Chromium: the scenes of the
home page answer the mouse and the keyboard, the docs search finds pages
through typos and accents, the contents fold and remember it, the phone
menus hold the focus, the theme is one choice for both, and nothing
scrolls sideways at any width.

Run: python3 -m unittest tests.test_e2e_site -v
"""

import functools
import http.server
import socketserver
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from e2e_support import ROOT, launch, sync_playwright, watch_errors  # noqa: E402


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs")))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}/"
        cls.pw = sync_playwright().start()
        try:
            cls.browser = launch(cls.pw)
        except Exception as exc:  # noqa: BLE001
            cls.pw.stop()
            cls.httpd.shutdown()
            raise unittest.SkipTest(f"no Chromium: {exc}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()

    def page(self, path="index.html", width=1280, **ctx):
        context = self.browser.new_context(viewport={"width": width, "height": 900 if width > 700 else 844}, **ctx)
        self.addCleanup(context.close)
        page = context.new_page()
        errors = watch_errors(page)
        self.addCleanup(lambda: self.assertEqual(errors, [], "JavaScript errors on the page"))
        page.goto(self.url + path)
        return page

    def scroll_to(self, page, sel):
        page.evaluate(f"document.querySelector({sel!r}).scrollIntoView({{block: 'center'}})")

    # ------------------------------------------------------------ the home page
    def test_the_hero_tells_its_story_and_can_be_skipped_or_played_again(self):
        page = self.page()
        page.wait_for_function("document.querySelector('#heroScene').dataset.step === 'typing'", timeout=5000)
        self.assertEqual(page.get_attribute(".ws-mav", "data-state"), "listening")
        page.wait_for_function("document.querySelector('#heroScene').dataset.step === 'hit'", timeout=20000)
        self.assertEqual(page.get_attribute(".ws-mav", "data-state"), "notify")
        page.wait_for_function("document.querySelector('#heroScene').dataset.step === 'done'", timeout=8000)
        self.assertEqual(page.inner_text(".ws-replay"), "Rejouer")
        page.click(".ws-replay")
        page.wait_for_function("document.querySelector('#heroScene').dataset.step !== 'done'")
        self.assertEqual(page.inner_text(".ws-replay"), "Passer")
        page.click(".ws-replay")  # skip: straight to how it ends
        self.assertEqual(page.get_attribute("#heroScene", "data-step"), "done")
        self.assertIn("89 €", page.inner_text("[data-price]"))

    def test_with_reduced_motion_the_last_frame_shows_at_once(self):
        page = self.page(reduced_motion="reduce")
        self.assertEqual(page.get_attribute("#heroScene", "data-step"), "done")
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.ws-note')).opacity"), "1")

    def test_the_five_forms_answer_the_mouse_and_the_keyboard(self):
        page = self.page()
        self.scroll_to(page, "#intentions")
        page.click("#it-watch")
        self.assertTrue(page.is_visible("#ip-watch"))
        self.assertFalse(page.is_visible("#ip-ask"))
        page.focus("#it-watch")
        page.keyboard.press("ArrowDown")
        self.assertEqual(page.get_attribute("#it-remember", "aria-selected"), "true")
        self.assertEqual(page.evaluate("document.activeElement.id"), "it-remember")
        page.keyboard.press("Home")
        self.assertEqual(page.get_attribute("#it-ask", "aria-selected"), "true")
        # Choosing a form stops the automatic tour.
        self.assertEqual(page.get_attribute("[data-intent-play]", "aria-pressed"), "true")
        # Remember: the fact can be changed, forgotten, and brought back.
        page.click("#it-remember")
        page.wait_for_function("getComputedStyle(document.querySelector('[data-fact]')).opacity === '1'", timeout=6000)
        page.click("[data-fact-edit]")
        page.fill("[data-fact-text] input", "Végétarien depuis 2019")
        page.keyboard.press("Enter")
        self.assertEqual(page.inner_text("[data-fact-text]"), "Végétarien depuis 2019")
        page.click("[data-fact-forget]")
        self.assertFalse(page.is_visible("[data-fact]"))
        page.click("[data-fact-undo]")
        self.assertTrue(page.is_visible("[data-fact]"))

    def test_a_day_changes_the_light_and_mav(self):
        page = self.page()
        self.scroll_to(page, "#journee")
        page.click("#h-2300")
        self.assertEqual(page.get_attribute("#journee", "data-sky"), "night")
        self.assertEqual(page.get_attribute(".day-mav", "data-state"), "sleeping")
        self.assertTrue(page.is_visible("#hp-2300"))
        page.keyboard.press("ArrowLeft")
        self.assertEqual(page.get_attribute("#journee", "data-sky"), "evening")
        self.assertEqual(page.get_attribute("[data-day-play]", "aria-pressed"), "false")

    def test_an_hour_chosen_first_is_not_played_over(self):
        page = self.page()
        # Chosen before the section is ever seen: scrolling to it later must
        # not start the day over it.
        page.evaluate("document.querySelector('#h-2300').click()")
        self.scroll_to(page, "#journee")
        page.wait_for_timeout(600)
        self.assertTrue(page.is_visible("#hp-2300"))
        self.assertEqual(page.get_attribute("[data-day-play]", "aria-pressed"), "false")

    def test_the_screens_switch_and_follow_the_theme(self):
        page = self.page(color_scheme="light")
        self.scroll_to(page, "#produit")
        page.click("#sc-memory")
        page.wait_for_function("document.querySelector('.screen-img').src.includes('memory-light')")
        self.assertEqual(page.locator(".screen-notes li").count(), 2)
        page.click(".site-nav .theme-btn")
        page.wait_for_function("document.querySelector('.screen-img').src.includes('memory-dark')")
        self.assertEqual(page.evaluate("localStorage.getItem('mav-theme')"), "dark")

    def test_proactivity_decides_what_reaches_you(self):
        page = self.page()
        n = lambda k: int(page.inner_text(f'[data-n="{k}"]'))  # noqa: E731
        self.assertEqual((n("now"), n("digest"), n("none")), (3, 3, 2))  # Normal: critical and important
        page.click('[data-level="quiet"]')
        self.assertEqual((n("now"), n("digest")), (1, 5))
        page.click('[data-level="chatty"]')
        self.assertEqual((n("now"), n("digest")), (6, 0))
        page.check("[data-quiet-hours]", force=True)
        self.assertEqual(n("now"), 1)  # quiet hours: only the critical

    def test_the_map_says_what_leaves_the_machine(self):
        page = self.page()
        out = lambda: page.inner_text("[data-out]")  # noqa: E731
        self.assertIn("fournisseur de modèle", out())
        page.click('.arch [data-model="local"]')
        self.assertIn("Pour répondre : rien", out())
        self.assertNotIn("fournisseur de modèle choisi", out())
        page.check("[data-flow=search]", force=True)
        self.assertIn("recherches", out())
        self.assertIn("GitHub", out())  # always: the check for new versions

    def test_install_tabs_and_copying_a_command(self):
        page = self.page(permissions=["clipboard-read", "clipboard-write"])
        self.scroll_to(page, "#installer")
        page.click("#in-linux")
        self.assertTrue(page.is_visible("#ip-linux"))
        self.assertEqual(page.evaluate("localStorage.getItem('mav-docs-tab-install')"), "installeur")
        page.click("#ip-linux .copy-btn")
        page.wait_for_selector("#ip-linux .copy-btn.is-done")
        self.assertEqual(page.inner_text("#ip-linux .copy-btn [data-label]"), "Copié")
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"),
                         "curl -fsSL https://raw.githubusercontent.com/SoaOaoS/mav/main/get.sh | sudo bash")

    def test_the_phone_menu_holds_and_gives_back_the_focus(self):
        page = self.page(width=390)
        page.click(".menu-btn")
        self.assertTrue(page.evaluate("document.querySelector('#menu').open"))
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("document.querySelector('#menu').open"))
        self.assertTrue(page.evaluate("document.activeElement.classList.contains('menu-btn')"))

    def test_nothing_scrolls_sideways(self):
        for path in ("index.html", "docs/index.html", "docs/installer.html", "docs/api.html", "docs/configuration.html"):
            for width in (320, 375, 390, 430, 768, 1024, 1280, 1440, 1920):
                page = self.page(path, width=width, reduced_motion="reduce")
                wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                self.assertLessEqual(wide, 0, f"{path} at {width}px")
                page.context.close()

    # ---------------------------------------------------------- the documentation
    def test_search_finds_through_typos_and_accents(self):
        page = self.page("docs/routines.html")
        page.keyboard.press("Control+K")
        self.assertTrue(page.evaluate("document.querySelector('.palette').open"))
        self.assertIn("Pour commencer", page.text_content(".pal-results"))
        page.fill(".pal-field input", "rutines")
        page.wait_for_function("document.querySelector('.pal-item[aria-selected=true]')?.textContent.includes('Routines')")
        page.fill(".pal-field input", "memoire")
        page.wait_for_function("document.querySelector('.pal-item[aria-selected=true] .pal-t')?.textContent.trim() === 'La mémoire'")
        self.assertIn("<mark>", page.inner_html(".pal-item[aria-selected=true]"))
        page.keyboard.press("ArrowDown")
        self.assertEqual(page.get_attribute(".pal-field input", "aria-activedescendant"), "pal-o-1")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        page.wait_for_url("**/docs/memoire.html")

    def test_search_says_so_when_nothing_matches_and_closes_with_escape(self):
        page = self.page("docs/index.html")
        page.click(".top-search")
        page.fill(".pal-field input", "zzqx")
        page.wait_for_selector(".pal-empty")
        page.click("[data-try=sauvegarde]")
        page.wait_for_selector(".pal-item")
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("document.querySelector('.palette').open"))
        self.assertTrue(page.evaluate("document.activeElement.classList.contains('top-search')"))

    def test_the_contents_fold_and_remember_it(self):
        page = self.page("docs/api.html")
        page.click('[data-group="ch-demarrer"] .nav-ch button')
        self.assertEqual(page.get_attribute('[data-group="ch-demarrer"] .nav-ch button', "aria-expanded"), "false")
        self.assertFalse(page.is_visible("#ch-demarrer"))
        page.reload()
        self.assertFalse(page.is_visible("#ch-demarrer"))
        # The group of the page you read stays open, whatever was folded.
        page.goto(self.url + "docs/installer.html")
        self.assertTrue(page.is_visible("#ch-demarrer"))

    def test_the_phone_contents_open_close_and_give_back_the_focus(self):
        page = self.page("docs/api.html", width=390)
        page.click(".menu-btn")
        self.assertTrue(page.evaluate("document.querySelector('.side').classList.contains('is-open')"))
        self.assertTrue(page.evaluate("document.querySelector('.main').inert"))
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("document.querySelector('.side').classList.contains('is-open')"))
        self.assertTrue(page.evaluate("document.activeElement.classList.contains('menu-btn')"))

    def test_code_copies_and_tabs_keep_the_choice(self):
        page = self.page("docs/installer.html", permissions=["clipboard-read", "clipboard-write"])
        tab = page.locator('.tabs[data-group="install"] [role=tab]').nth(1)
        tab.click()
        self.assertEqual(tab.get_attribute("aria-selected"), "true")
        self.assertEqual(page.evaluate("localStorage.getItem('mav-docs-tab-install')"), "installeur")
        btn = page.locator(".code .copy:visible").first
        btn.click()
        page.wait_for_selector(".code .copy.is-done")
        self.assertNotIn("$ ", page.evaluate("navigator.clipboard.readText()"))  # the prompt is drawn, not copied

    def test_the_theme_is_one_choice_for_the_site_and_the_docs(self):
        page = self.page("docs/index.html", color_scheme="light")
        page.click(".top .theme-btn")
        # The change goes through a view transition: at the next frame, not at once.
        page.wait_for_function("document.documentElement.dataset.theme === 'dark'", timeout=5000)
        page.goto(self.url + "index.html")
        self.assertEqual(page.get_attribute("html", "data-theme"), "dark")

    def test_old_links_of_the_one_page_docs_still_land(self):
        page = self.page("docs.html#routines")
        page.wait_for_url("**/docs/routines.html#les-rythmes")


if __name__ == "__main__":
    unittest.main()
