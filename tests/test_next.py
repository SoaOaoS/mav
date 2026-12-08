"""The features of "next": one-time reminders, goals, figures checked
against the pages read, projects, the fallback model, the review of what
Mav learned, follow-ups. Against the fake engine where an answer is needed.

Run: python3 -m unittest tests.test_next -v
"""

import asyncio
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_api  # noqa: E402
import mav_chat  # noqa: E402
import mav_core  # noqa: E402
import mav_projects  # noqa: E402
import mav_routines  # noqa: E402
import ocjobs  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OneTimeReminders(unittest.TestCase):
    def job(self, **kw):
        return {"name": "Garage", "prompt": "Call the garage", "at": "2026-12-10 14:00", "kind": "reminder", **kw}

    def test_it_runs_once_at_its_time(self):
        j = self.job()
        self.assertTrue(ocjobs.validate(j))
        self.assertFalse(ocjobs.due(j, datetime(2026, 12, 10, 13, 59), None))
        self.assertTrue(ocjobs.due(j, datetime(2026, 12, 10, 14, 0), None))
        # Off at that time: delivered when the worker is back, once.
        self.assertTrue(ocjobs.due(j, datetime(2026, 12, 11, 8, 0), None))
        self.assertFalse(ocjobs.due(j, datetime(2026, 12, 11, 8, 0), "2026-12-10 14:00"))
        self.assertEqual(ocjobs.run_slot(j, datetime(2026, 12, 11, 8, 0)), datetime(2026, 12, 10, 14, 0))

    def test_a_bad_date_is_refused(self):
        self.assertFalse(ocjobs.validate(self.job(at="next thursday")))

    def test_the_worker_delivers_its_words_without_a_model(self):
        import mav_worker
        sent = []
        with mock.patch.object(mav_worker, "notify", side_effect=lambda *a, **k: sent.append((a, k))), \
             mock.patch.object(mav_worker, "run_prompt") as model:
            asyncio.run(mav_worker.run_job(self.job()))
        model.assert_not_called()
        (title, body), kw = sent[0]
        self.assertEqual(title, "⏰ Garage")
        self.assertEqual(body, "Call the garage")
        self.assertTrue(kw["force"])  # even in the quiet hours: you chose the time


class SavedSchedules(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(mav_core, "JOBS_FILE", self.tmp / "jobs.json")
        self.p.start()
        self.addCleanup(self.p.stop)

    def jobs(self):
        return mav_core.read_json(mav_core.JOBS_FILE, [])

    def test_once_is_a_reminder(self):
        r = mav_routines.save_job({"name": "Invoice", "prompt": "Send the invoice", "at": "2026-12-09T09:00"})
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["job"]["at"], r["job"]["kind"]), ("2026-12-09 09:00", "reminder"))
        self.assertNotIn("time", r["job"])
        r = mav_routines.save_job({"name": "Bad", "prompt": "x", "schedule_mode": "once", "at": "tomorrow"})
        self.assertFalse(r["ok"])

    def test_a_goal_needs_its_date_and_keeps_its_start(self):
        r = mav_routines.save_job({"name": "Semi", "prompt": "Run a half-marathon", "kind": "goal",
                                   "time": "18:00", "days": ["sun"]})
        self.assertFalse(r["ok"])
        r = mav_routines.save_job({"name": "Semi", "prompt": "Run a half-marathon", "kind": "goal",
                                   "goal_by": "2027-06-30", "time": "18:00", "days": ["sun"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["job"]["goal_by"], "2027-06-30")
        self.assertIn("goal_since", r["job"])

    def test_editing_keeps_a_briefing_and_frees_a_reminder(self):
        mav_core.write_json(mav_core.JOBS_FILE, [
            {"name": "Daily briefing", "kind": "briefing", "prompt": "Brief me", "time": "07:30", "days": ["mon"]},
            {"name": "Garage", "kind": "reminder", "prompt": "Call", "at": "2026-12-10 14:00"},
        ])
        mav_routines.save_job({"name": "Daily briefing", "original": "Daily briefing", "prompt": "Brief me",
                               "time": "08:00", "days": ["mon"]})
        mav_routines.save_job({"name": "Garage", "original": "Garage", "prompt": "Call", "time": "09:00",
                               "days": ["mon"], "kind": "routine"})
        by = {j["name"]: j for j in self.jobs()}
        self.assertEqual(by["Daily briefing"]["kind"], "briefing")
        self.assertNotIn("kind", by["Garage"])
        self.assertNotIn("at", by["Garage"])


class Goals(unittest.TestCase):
    def test_a_check_in_says_the_time_left(self):
        import mav_worker
        text = mav_worker.goal_checkin({"prompt": "Run a half-marathon", "goal_by": "2027-06-30"},
                                       today=datetime(2027, 6, 20))
        self.assertIn("Run a half-marathon", text)
        self.assertIn("10 days left", text)
        self.assertIn("next step", text)


class Figures(unittest.TestCase):
    PAGE = "Lyon: ☀️ +19°C. Menu à 24,50 € le midi. Ouvert de 11h30 à 14:00. Hausse de 3,2 %. Prix 1 299 €."

    def test_found_in_the_pages_read(self):
        c = mav_chat.check_figures("19 °C, un menu à 24,50 €, ouvert à 11:30, hausse de 3.2 %, 1 299 €.", [self.PAGE])
        self.assertEqual(c, {"checked": 5, "found": 5, "missing": []})

    def test_what_was_not_read_is_named(self):
        c = mav_chat.check_figures("Le menu coûte 22 € et ferme à 15h00.", [self.PAGE])
        self.assertEqual(c["found"], 0)
        self.assertEqual(c["missing"], ["22 €", "15h00"])

    def test_nothing_to_check(self):
        self.assertIsNone(mav_chat.check_figures("Pas de chiffre.", [self.PAGE]))
        self.assertIsNone(mav_chat.check_figures("19 °C", []))

    def test_only_reading_tools_count(self):
        parts = [{"type": "tool", "tool": "webfetch", "state": {"output": "24,50 €"}},
                 {"type": "tool", "tool": "task", "state": {"output": "a helper's own words: 99 €"}},
                 {"type": "tool", "tool": "brave_search", "state": {"output": "results"}}]
        self.assertEqual(mav_chat.reading_outputs(parts), ["24,50 €", "results"])


class Projects(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, value in (("BOT_DIR", self.tmp), ("SESSIONS_META", self.tmp / "dash_sessions.json")):
            p = mock.patch.object(mav_core, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_project_is_named_listed_and_its_chats_follow(self):
        self.assertFalse(mav_projects.save_project({"name": "  "})["ok"])
        p = mav_projects.save_project({"name": "Moving to Lyon", "context": "We move on 1 March. Two cats."})["project"]
        self.assertFalse(mav_projects.save_project({"name": "moving to lyon"})["ok"])  # one name, once
        mav_chat.set_session_meta("ses_a", user=0)
        self.assertTrue(mav_projects.set_chat_project("ses_a", p["id"])["ok"])
        self.assertFalse(mav_projects.set_chat_project("ses_a", "prj_nope")["ok"])
        listed = mav_projects.list_projects()["projects"]
        self.assertEqual([(x["name"], x["chats"]) for x in listed], [("Moving to Lyon", 1)])
        ctx = mav_projects.context_for("ses_a")
        self.assertIn('project "Moving to Lyon"', ctx)
        self.assertIn("Two cats", ctx)
        self.assertEqual(mav_projects.context_for("ses_other"), "")
        # Deleted: its chats stay, outside any project.
        self.assertTrue(mav_projects.delete_project(p["id"])["ok"])
        self.assertEqual(mav_chat.session_meta("ses_a").get("project"), "")

    def test_someone_else_s_project_is_not_seen(self):
        p = mav_projects.save_project({"name": "Mine"})["project"]
        with mock.patch.object(mav_core, "uid", return_value=7):
            self.assertEqual(mav_projects.list_projects()["projects"], [])
            self.assertFalse(mav_projects.delete_project(p["id"])["ok"])


class WithTheFakeEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "dashboard/tools/fake_engine.py"), "--port", str(port), "--word-delay", "0"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            try:
                urllib.request.urlopen(f"{cls.url}/global/health", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.saved = (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META,
                     mav_api.JOBS_FILE, mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR)
        mav_api.OPENCODE_URL = cls.url
        mav_api.ENGINE_EVENTS = mav_api.EngineEvents(cls.url)
        mav_api.SESSIONS_META = cls.tmp / "dash_sessions.json"
        mav_api.JOBS_FILE = cls.tmp / "jobs.json"
        mav_api.DEFAULT_MODEL = "fake/fake-1"
        mav_api.MEMORY = None
        mav_core.BOT_DIR = cls.tmp
        mav_api._agents_cache.update(at=0.0, names=set(), list=[])

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        (mav_api.OPENCODE_URL, mav_api.ENGINE_EVENTS, mav_api.SESSIONS_META, mav_api.JOBS_FILE,
         mav_api.DEFAULT_MODEL, mav_api.MEMORY, mav_core.BOT_DIR) = cls.saved

    def turn(self, sid, prompt):
        return [mav_api._parse_sse(c) for c in mav_api.stream_answer(prompt, sid, "assistant")]

    def test_a_project_chat_sends_its_context_with_the_general_prompt(self):
        sent, real = [], mav_core.http_json

        def spy(url, method="GET", body=None, timeout=8):
            if url.endswith("/prompt_async"):
                sent.append(body)
            return real(url, method=method, body=body, timeout=timeout)

        p = mav_projects.save_project({"name": "Trip", "context": "Two people, vegetarian."})["project"]
        sid = mav_api.create_session()["id"]
        mav_projects.set_chat_project(sid, p["id"])
        with mock.patch.object(mav_core, "http_json", side_effect=spy):
            self.turn(sid, "where do we eat tonight?")
        self.assertTrue(sent[0]["system"].startswith(mav_chat.general_prompt()))
        self.assertIn("Two people, vegetarian.", sent[0]["system"])

    def test_figures_are_checked_live_and_in_a_reloaded_chat(self):
        sid = mav_api.create_session()["id"]
        events = self.turn(sid, "please research the lunch menu")
        check = next(d for e, d in events if e == "check")
        self.assertEqual(check["missing"], ["11:30"])  # 24,50 € was in the page, 11:30 was not
        msg = [m for m in mav_api.session_messages(sid) if m["role"] == "mav"][-1]
        self.assertEqual(msg["check"], check)
        self.assertIn("[[next:", msg["text"])  # the follow-ups the answer ends with

    def test_the_fallback_answers_when_the_model_fails(self):
        sid = mav_api.create_session()["id"]
        mav_chat.set_session_meta(sid, model="fake/broken")
        usage = mock.MagicMock()
        usage.fallback_model.return_value = "fake/fake-1"
        with mock.patch.object(mav_core, "USAGE", usage), \
             mock.patch.object(mav_api.mav_store, "budget_blocked", return_value=False), \
             mock.patch.object(mav_api.mav_store, "record_usage"), \
             mock.patch.object(mav_api.mav_store, "record_speed"):
            events = self.turn(sid, "hello there")
        kinds = [e for e, _ in events]
        self.assertEqual(kinds[-1], "done", events[-3:])
        starts = [d for e, d in events if e == "start"]
        self.assertEqual(starts[-1]["route"]["kind"], "fallback")
        self.assertIn("You said", events[-1][1]["text"])

    def test_without_a_fallback_the_failure_is_said(self):
        sid = mav_api.create_session()["id"]
        mav_chat.set_session_meta(sid, model="fake/broken")
        usage = mock.MagicMock()
        usage.fallback_model.return_value = ""
        with mock.patch.object(mav_core, "USAGE", usage), \
             mock.patch.object(mav_api.mav_store, "budget_blocked", return_value=False), \
             mock.patch.object(mav_api.mav_store, "record_usage"), \
             mock.patch.object(mav_api.mav_store, "record_speed"):
            events = self.turn(sid, "hello there")
        self.assertEqual(events[-1][0], "error")
        self.assertIn("Provider unreachable", events[-1][1]["message"])

    def test_a_used_up_budget_goes_to_the_fallback(self):
        sid = mav_api.create_session()["id"]
        usage = mock.MagicMock()
        usage.fallback_model.return_value = "fake/fake-1"
        with mock.patch.object(mav_core, "USAGE", usage), \
             mock.patch.object(mav_api.mav_store, "budget_blocked", return_value=True), \
             mock.patch.object(mav_api.mav_store, "record_usage"), \
             mock.patch.object(mav_api.mav_store, "record_speed"):
            events = self.turn(sid, "hello there")
        start = next(d for e, d in events if e == "start")
        self.assertEqual(start["route"], {"kind": "fallback", "why": "the monthly budget is used up", "model": "fake/fake-1"})
        self.assertEqual(events[-1][0], "done")


class FallbackSetting(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_it_is_stored_and_checked(self):
        import ocusage
        u = ocusage.Usage(self.tmp / "usage.json")
        self.assertEqual(u.fallback_model(), "")
        u.set_fallback_model("ollama/llama3.1")
        self.assertEqual(u.fallback_model(), "ollama/llama3.1")
        self.assertEqual(u.summary()["fallback_model"], "ollama/llama3.1")
        with self.assertRaises(ValueError):
            u.set_fallback_model("llama3.1")

    def test_a_local_ollama_is_added_next_to_the_main_provider(self):
        import mav_engine
        import ocusage
        cfg = self.tmp / "opencode.json"
        cfg.write_text('{"model": "anthropic/claude-x"}')
        with mock.patch.object(mav_core, "_opencode_config_path", return_value=cfg), \
             mock.patch.object(mav_core, "USAGE", ocusage.Usage(self.tmp / "usage.json")), \
             mock.patch.object(mav_engine, "mark_pending"):
            r = mav_engine.fallback_set({"model": "llama3.1", "ollama_url": "http://localhost:11434"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["fallback_model"], "ollama/llama3.1")
        data = mav_core.read_json(cfg, {})
        self.assertEqual(data["model"], "anthropic/claude-x")  # the main model does not change
        self.assertEqual(data["provider"]["ollama"]["options"]["baseURL"], "http://localhost:11434/v1")
        self.assertIn("llama3.1", data["provider"]["ollama"]["models"])


class MemoryReview(unittest.TestCase):
    def test_sunday_nudge_only_with_something_new(self):
        import mav_worker
        sent = []
        with mock.patch.object(mav_worker, "notify", side_effect=lambda *a, **k: sent.append(a)), \
             mock.patch.object(mav_worker, "learned_this_week", return_value=0):
            self.assertFalse(mav_worker.memory_review_nudge(datetime(2026, 12, 13, 19)))
        with mock.patch.object(mav_worker, "notify", side_effect=lambda *a, **k: sent.append(a)), \
             mock.patch.object(mav_worker, "learned_this_week", return_value=3):
            self.assertFalse(mav_worker.memory_review_nudge(datetime(2026, 12, 12, 19)))  # a Saturday
            self.assertTrue(mav_worker.memory_review_nudge(datetime(2026, 12, 13, 19)))
        self.assertEqual(sent[0][0], "🧠 What Mav learned this week")
        self.assertIn("3 things", sent[0][1])

    def test_the_count_reads_since_the_last_review(self):
        import mav_worker
        calls = []

        def q(sql, params=()):
            calls.append((sql, params))
            return [{"value": "1765000000"}] if "preferences" in sql else [{"n": 2}]

        with mock.patch.object(mav_worker.memory, "_q", side_effect=q):
            n = mav_worker.learned_this_week(0, now=1765100000)
        self.assertEqual(n, 2)
        self.assertEqual(calls[1][1], (0, 1765000000))  # later than a week ago, so the review counts


if __name__ == "__main__":
    unittest.main()
