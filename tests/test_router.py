"""Which model answers each message (mav_router), and how the answer path
uses it. No engine, no database.

Run: python3 -m unittest tests.test_router -v
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402
import mav_router  # noqa: E402
import ocusage  # noqa: E402

FAST, MAIN = mav_router.FAST, mav_router.MAIN


class Rules(unittest.TestCase):
    def test_short_questions_go_fast(self):
        for q in ("What's the weather in Lyon tomorrow?", "Traduis « merci beaucoup » en espagnol",
                  "¿A qué hora abre el Prado?", "How many grams in a cup of flour?"):
            self.assertEqual(mav_router.choose(q)[0], FAST, q)

    def test_real_work_goes_to_the_main_model(self):
        cases = {
            "Compare these three phone plans for me": "real work",
            "Rédige une lettre de motivation pour un poste d'infirmier": "real work",
            "Analiza mis gastos de este mes": "real work",
            "What does https://example.org/pricing say about refunds?": "a page to read",
            "Why does this fail?\n```python\nprint(x)\n```": "code",
            "x" * 700: "a long request",
        }
        for q, why in cases.items():
            self.assertEqual(mav_router.choose(q), (MAIN, why), q[:40])

    def test_files_and_long_chats_go_to_the_main_model(self):
        self.assertEqual(mav_router.choose("what is this?", files=[{"url": "file:///a.pdf"}]), (MAIN, "a file to read"))
        self.assertEqual(mav_router.choose("and tomorrow?", turns=8), (MAIN, "a long conversation"))
        self.assertEqual(mav_router.choose("ok", turns=1)[0], FAST)


class Routing(unittest.TestCase):
    def setUp(self):
        self.usage = ocusage.Usage(Path(tempfile.mkdtemp()) / "usage.json")
        self.p = [mock.patch.object(mav_api.mav_core, "USAGE", self.usage),
                  mock.patch.object(mav_api.mav_core, "DEFAULT_MODEL", "anthropic/claude-sonnet-4-5")]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_off_by_default_and_needs_a_fast_model(self):
        self.assertEqual(self.usage.routing(), "off")
        self.assertEqual(mav_api.route_for("hi", [], []), {})
        self.usage.set_routing("auto")
        self.assertEqual(mav_api.route_for("hi", [], []), {})  # no fast model yet
        self.usage.set_small_model("anthropic/claude-sonnet-4-5")  # the same model: nothing to pick
        self.assertEqual(mav_api.route_for("hi", [], []), {})

    def test_picks_and_says_why(self):
        self.usage.set_small_model("anthropic/claude-haiku-4-5")
        self.usage.set_routing("auto")
        self.assertEqual(mav_api.route_for("What time is it in Tokyo?", [], []),
                         {"kind": FAST, "why": "a short question", "model": "anthropic/claude-haiku-4-5"})
        self.assertEqual(mav_api.route_for("Plan my trip to Lisbon in detail", [], []),
                         {"kind": MAIN, "why": "real work", "model": ""})
        history = [{"info": {"role": "assistant"}}] * 7
        self.assertEqual(mav_api.route_for("ok", [], history)["kind"], MAIN)
        self.assertEqual(self.usage.summary(30)["routing"], "auto")
        with self.assertRaises(ValueError):
            self.usage.set_routing("sometimes")


if __name__ == "__main__":
    unittest.main()
