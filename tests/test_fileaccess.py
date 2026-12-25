"""Read-only file gateway. UNIT (real files)."""
import inspect
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from mqhealth.core.audit import AuditLog
from mqhealth.core.errors import PathNotAllowed
from mqhealth.core.fileaccess import FileGateway, FileResult


class FileGatewayTests(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="mqh_files_")
        self.root = os.path.join(self.base, "root")
        os.makedirs(os.path.join(self.root, "sub"))
        self.f = os.path.join(self.root, "sub", "a.log")
        with open(self.f, "wb") as fh:
            fh.write(b"0123456789" * 10)
        self.audit = AuditLog("r1")
        self.gw = FileGateway([self.root], self.audit, read_timeout_s=2, max_read_bytes=64)

    def test_api_is_read_only_by_construction(self):
        public = [n for n, _ in inspect.getmembers(FileGateway, inspect.isfunction) if not n.startswith("_")]
        self.assertEqual(sorted(public), ["exists", "listdir", "read_bytes", "resolve", "stat"])
        src = inspect.getsource(FileGateway)
        for banned in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC", "os.unlink", "os.remove",
                       "os.rename", "os.replace", "os.write", "shutil", "mode=\"w", "'w'", "\"w\""):
            self.assertNotIn(banned, src)

    def test_read_with_offset_and_limits(self):
        r = self.gw.read_bytes(self.f, offset=5, max_bytes=10)
        self.assertEqual((r.status, r.data, r.truncated), ("OK", b"5678901234", True))
        r = self.gw.read_bytes(self.f)                                  # clamped to max_read_bytes=64
        self.assertEqual(len(r.data), 64)
        self.assertTrue(r.truncated)
        self.assertEqual(self.gw.read_bytes(self.f, offset=95).data, b"56789")
        self.assertFalse(self.gw.read_bytes(self.f, offset=95).truncated)

    def test_paths_outside_roots_and_traversal_are_rejected(self):
        outside = os.path.join(self.base, "secret.txt")
        with open(outside, "w") as fh:
            fh.write("x")
        for p in (outside, os.path.join(self.root, "..", "secret.txt"), "/etc/passwd", "relative", "/\x00"):
            with self.assertRaises(PathNotAllowed, msg=p):
                self.gw.read_bytes(p)

    def test_symlink_escape_is_rejected_but_symlinked_root_works(self):
        outside = os.path.join(self.base, "secret.txt")
        with open(outside, "w") as fh:
            fh.write("x")
        os.symlink(outside, os.path.join(self.root, "escape"))
        with self.assertRaises(PathNotAllowed):
            self.gw.read_bytes(os.path.join(self.root, "escape"))
        linkroot = os.path.join(self.base, "linkroot")                  # e.g. /var/mqm -> /mnt/mqm
        os.symlink(self.root, linkroot)
        gw2 = FileGateway([linkroot])
        self.assertTrue(gw2.read_bytes(os.path.join(linkroot, "sub", "a.log")).ok)

    def test_non_regular_files_are_refused_without_blocking(self):
        fifo = os.path.join(self.root, "pipe")
        os.mkfifo(fifo)
        t0 = time.time()
        r = self.gw.read_bytes(fifo)
        self.assertLess(time.time() - t0, 1.5)
        self.assertEqual(r.status, FileResult.NOT_REGULAR)
        self.assertEqual(self.gw.read_bytes(os.path.join(self.root, "sub")).status, FileResult.NOT_REGULAR)  # directory

    def test_errors_are_results_not_exceptions(self):
        self.assertEqual(self.gw.read_bytes(os.path.join(self.root, "nope")).status, FileResult.NOT_FOUND)
        with mock.patch("os.open", side_effect=PermissionError("denied")):
            self.assertEqual(self.gw.read_bytes(self.f).status, FileResult.PERMISSION_DENIED)

    def test_blocked_read_times_out(self):
        gate = threading.Event()
        with mock.patch("os.pread", side_effect=lambda *a: gate.wait(10)):
            gw = FileGateway([self.root], self.audit, read_timeout_s=0.3)
            t0 = time.time()
            r = gw.read_bytes(self.f)
            self.assertLess(time.time() - t0, 3)
            self.assertEqual(r.status, FileResult.TIMEOUT)
        gate.set()

    def test_stat_listdir_exists(self):
        self.assertEqual(self.gw.stat(self.f).info["size"], 100)
        self.assertEqual(self.gw.listdir(os.path.join(self.root, "sub")).data, ["a.log"])
        self.assertTrue(self.gw.exists(self.f))
        self.assertFalse(self.gw.exists(os.path.join(self.root, "missing")))

    def test_every_access_is_audited_without_content(self):
        self.gw.read_bytes(self.f, offset=2, max_bytes=5)
        rec = self.audit.file_records[-1]
        self.assertEqual((rec["op"], rec["offset"], rec["bytes"], rec["outcome"], rec["kind"]),
                         ("read", 2, 5, "OK", "file_access"))
        self.assertNotIn("data", rec)
        self.assertNotIn("23456", str(rec))


if __name__ == "__main__":
    unittest.main()
