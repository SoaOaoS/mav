"""Shared-file safety, private permissions, auth caching and input parsing.

Run: python3 -m unittest tests.test_core_fixes -v
"""

import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "bot"), str(ROOT / "dashboard" / "server")]

import mav_auth  # noqa: E402
import mav_fs  # noqa: E402
import ocfs  # noqa: E402


class AtomicWrites(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_both_helpers_write_and_keep_the_mode(self):
        for mod in (ocfs, mav_fs):
            p = self.tmp / f"{mod.__name__}.json"
            mod.write_json(p, {"a": 1}, mode=0o600)
            self.assertEqual(json.loads(p.read_text()), {"a": 1})
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            mod.write_json(p, {"a": 2})  # no mode: the old one is kept
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)

    def test_no_temporary_file_is_left_behind(self):
        p = self.tmp / "x.json"
        ocfs.write_json(p, [1, 2])
        self.assertEqual(sorted(f.name for f in self.tmp.iterdir()), ["x.json"])

    def test_concurrent_writers_never_leave_a_broken_file(self):
        p = self.tmp / "jobs.json"
        ocfs.write_json(p, [])
        errors, seen = [], []

        def writer(n):
            try:
                for i in range(40):
                    ocfs.write_json(p, [{"name": f"w{n}-{i}", "pad": "x" * 2000}])
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        def reader():
            for _ in range(200):
                try:
                    seen.append(json.loads(p.read_text()))
                except ValueError as exc:
                    errors.append(exc)

        threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
        threads.append(threading.Thread(target=reader))
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertTrue(all(isinstance(x, list) for x in seen))


class PrivateFilesStayPrivate(unittest.TestCase):
    def test_chown_user_does_not_open_a_private_file(self):
        import mav_core  # noqa: PLC0415

        d = Path(tempfile.mkdtemp())
        private, shared = d / "opencode.json", d / "jobs.json"
        private.write_text("{}")
        shared.write_text("[]")
        os.chmod(private, 0o600)
        os.chmod(shared, 0o644)
        env = {"MAV_USER_HOME": str(d), "MAV_INSTALL_USER": ""}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            mav_core._chown_user(private)
            mav_core._chown_user(shared)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(shared.stat().st_mode), 0o664)


class AuthCache(unittest.TestCase):
    def test_a_password_changed_elsewhere_is_seen_at_once(self):
        path = Path(tempfile.mkdtemp()) / "auth.json"
        a = mav_auth.Auth(path)
        a.set_password("first-password")
        token = a.issue()
        self.assertTrue(a.valid(token))
        # `mav password` runs in another process: another Auth object.
        mav_auth.Auth(path).set_password("second-password")
        self.assertFalse(a.valid(token))
        self.assertTrue(a.check_password("second-password"))

    def test_callers_cannot_damage_the_cache(self):
        path = Path(tempfile.mkdtemp()) / "auth.json"
        a = mav_auth.Auth(path)
        a.set_password("first-password")
        a._load()["secret"] = "broken"
        self.assertTrue(a.check_password("first-password"))
        self.assertTrue(a.valid(a.issue()))


class QueryNumbers(unittest.TestCase):
    def test_bad_numbers_fall_back(self):
        import mav_api  # noqa: PLC0415

        self.assertEqual(mav_api._int("12"), 12)
        self.assertEqual(mav_api._int("x", 7), 7)
        self.assertEqual(mav_api._int(None, 3), 3)
        self.assertEqual(mav_api._int("", 3), 3)
        self.assertEqual(mav_api._int([1]), 0)


if __name__ == "__main__":
    unittest.main()
