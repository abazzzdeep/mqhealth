"""State directory, locking and atomic writes. UNIT (real files and processes)."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from mqhealth.core.errors import LockHeld, StateError
from mqhealth.core.state import StateResult, StateStore

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


class StateTests(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="mqh_state_")
        self.dir = os.path.join(self.base, "state")

    def store(self, **kw):
        s = StateStore(self.dir, **kw)
        s.prepare()
        return s

    def test_directory_created_0700_and_files_0600(self):
        s = self.store()
        s.write("errlog", {"offset": 12})
        self.assertEqual(oct(os.stat(self.dir).st_mode & 0o777), "0o700")
        self.assertEqual(oct(os.stat(os.path.join(self.dir, "errlog")).st_mode & 0o777), "0o600")

    def test_unsafe_directories_are_refused(self):
        os.mkdir(self.dir, 0o755)
        os.chmod(self.dir, 0o755)
        with self.assertRaises(StateError):
            StateStore(self.dir).prepare()                         # group/world accessible
        os.chmod(self.dir, 0o700)
        StateStore(self.dir).prepare()                             # now fine
        link = os.path.join(self.base, "link")
        os.symlink(self.dir, link)
        with self.assertRaises(StateError):
            StateStore(link).prepare()                             # symlink
        with self.assertRaises(StateError):
            StateStore("relative/dir").prepare()

    def test_forbidden_roots_and_mq_data_path_are_refused(self):
        with self.assertRaises(StateError):
            StateStore(self.dir, forbidden_roots=[self.base]).prepare()
        s = self.store()
        with self.assertRaises(StateError):
            s.assert_outside([self.base])
        s.assert_outside([os.path.join(self.base, "elsewhere")])   # fine

    def test_round_trip_and_missing(self):
        s = self.store()
        self.assertEqual(s.read("a").status, StateResult.MISSING)
        s.write("a", {"files": {"AMQERR01": {"inode": 5, "offset": 100}}, "n": 1.5, "ok": True, "x": None})
        r = s.read("a")
        self.assertTrue(r.ok)
        self.assertEqual(r.payload["files"]["AMQERR01"]["offset"], 100)

    def test_corrupt_states_are_detected_and_quarantined(self):
        s = self.store()
        s.write("a", {"v": 1})
        path = os.path.join(self.dir, "a")
        with open(path) as fh:
            env = json.load(fh)
        env["payload"]["v"] = 2                                    # tamper: checksum no longer matches
        with open(path, "w") as fh:
            json.dump(env, fh)
        r = s.read("a")
        self.assertEqual((r.status, r.detail), (StateResult.CORRUPT, "checksum mismatch"))
        self.assertTrue([f for f in os.listdir(self.dir) if f.startswith("a.corrupt-")])
        self.assertEqual(s.read("a").status, StateResult.MISSING)  # fresh baseline possible
        for junk in ("{not json", '{"state_version": 99, "payload": {}}', "[]"):
            with open(path, "w") as fh:
                fh.write(junk)
            self.assertEqual(s.read("a").status, StateResult.CORRUPT, junk)

    def test_unreadable_state_is_reported(self):
        s = self.store()
        s.write("a", {"v": 1})
        with mock.patch("builtins.open", side_effect=PermissionError("denied")):
            self.assertEqual(s.read("a").status, StateResult.UNREADABLE)

    def test_atomic_write_failure_leaves_old_content_intact(self):
        s = self.store()
        s.write("a", {"v": "old"})
        with mock.patch("os.replace", side_effect=OSError("disk gone")):
            with self.assertRaises(StateError):
                s.write("a", {"v": "new"})
        self.assertEqual(s.read("a").payload, {"v": "old"})
        self.assertFalse([f for f in os.listdir(self.dir) if ".tmp-" in f])

    def test_sensitive_oversized_and_odd_payloads_are_refused(self):
        s = self.store()
        for bad in ({"message": "x"}, {"a": {"Password": "x"}}, {"token": 1}, {"k": "x" * 513},
                    {"x": object()}, {"x": {1: 2}}):
            with self.assertRaises(StateError, msg=repr(bad)[:40]):
                s.write("a", bad)
        with self.assertRaises(StateError):
            s.write("a", {"big": ["x" * 500] * 3000})
        with self.assertRaises(StateError):
            s.write("../evil", {"v": 1})

    def test_nothing_is_created_outside_the_state_directory(self):
        before = set(os.listdir(self.base))
        s = self.store()
        s.write("a", {"v": 1})
        s.acquire_lock("r1")
        s.release_lock()
        self.assertEqual(set(os.listdir(self.base)) - before, {"state"})

    def test_lock_second_holder_is_refused_and_released_properly(self):
        s1, s2 = self.store(), StateStore(self.dir)
        s1.acquire_lock("run-1")
        with self.assertRaises(LockHeld) as cm:
            s2.acquire_lock("run-2")
        self.assertIn("run-1", str(cm.exception))
        self.assertFalse(s2.lock_available())
        s1.release_lock()
        s2.acquire_lock("run-2")
        s2.release_lock()
        self.assertTrue(s2.lock_available())

    def test_lock_is_freed_when_holder_is_killed(self):
        code = ("import sys,time\nsys.path.insert(0,%r)\nfrom mqhealth.core.state import StateStore\n"
                "s=StateStore(%r)\ns.prepare()\ns.acquire_lock('child')\nprint('locked',flush=True)\ntime.sleep(60)\n"
                % (SRC, self.dir))
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.stdout.readline().strip(), "locked")
        mine = StateStore(self.dir)
        with self.assertRaises(LockHeld):
            mine.acquire_lock("me")
        p.send_signal(signal.SIGKILL)
        p.wait()
        p.stdout.close()
        mine.acquire_lock("me")                                     # no stale lock to clean up
        mine.release_lock()


if __name__ == "__main__":
    unittest.main()
