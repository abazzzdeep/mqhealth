"""Read-only file gateway.

The API is read-only by construction: stat, listdir, exists and read_bytes. There is no write,
delete, rename or open-for-write function. Paths are resolved with realpath and must stay inside an
allowed root (so '..' tricks and symlink escapes are rejected, while a symlinked data directory
*inside* a root keeps working). Only regular files are read, opened O_NONBLOCK so a FIFO can never
block the run. Reads run in a worker thread with a timeout because a stale network mount can block
forever; a timed-out read is abandoned and reported as TIMEOUT (the blocked thread cannot be killed -
a documented limitation). Every access is audited (path, offset, bytes, outcome; never content).
"""

import os
import stat
import threading

from mqhealth.core.errors import PathNotAllowed


class FileResult(object):
    OK, NOT_FOUND, PERMISSION_DENIED, NOT_REGULAR, TIMEOUT, ERROR = (
        "OK", "NOT_FOUND", "PERMISSION_DENIED", "NOT_REGULAR", "TIMEOUT", "ERROR")

    def __init__(self, status, path, data=None, info=None, detail=None, truncated=False):
        self.status = status
        self.path = path
        self.data = data
        self.info = info
        self.detail = detail
        self.truncated = truncated

    @property
    def ok(self):
        return self.status == self.OK


class FileGateway(object):
    def __init__(self, roots, audit=None, read_timeout_s=10, max_read_bytes=1048576):
        self.roots = [os.path.realpath(r) for r in roots if r]
        self._audit = audit
        self.read_timeout_s = read_timeout_s
        self.max_read_bytes = max_read_bytes

    def resolve(self, path):
        if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
            raise PathNotAllowed("path must be an absolute path: %r" % (path,))
        real = os.path.realpath(path)
        for root in self.roots:
            if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
                return real
        raise PathNotAllowed("path is outside the permitted read roots: %s" % path)

    def _record(self, op, path, status, offset=None, nbytes=None):
        if self._audit is not None:
            self._audit.record_file_access({"op": op, "path": path, "offset": offset,
                                            "bytes": nbytes, "outcome": status})

    def _with_timeout(self, fn):
        box = {}

        def work():
            try:
                box["value"] = fn()
            except BaseException as exc:  # noqa: BLE001 - reported to the caller as a result
                box["error"] = exc

        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(self.read_timeout_s)
        if t.is_alive():
            return None, "timeout"
        if "error" in box:
            return None, box["error"]
        return box["value"], None

    @staticmethod
    def _from_oserror(exc):
        if isinstance(exc, FileNotFoundError):
            return FileResult.NOT_FOUND
        if isinstance(exc, PermissionError):
            return FileResult.PERMISSION_DENIED
        return FileResult.ERROR

    def stat(self, path):
        real = self.resolve(path)
        value, err = self._with_timeout(lambda: os.stat(real))
        if err == "timeout":
            self._record("stat", real, FileResult.TIMEOUT)
            return FileResult(FileResult.TIMEOUT, real, detail="stat timed out")
        if err is not None:
            status = self._from_oserror(err)
            self._record("stat", real, status)
            return FileResult(status, real, detail=str(err))
        info = {"size": value.st_size, "mtime": value.st_mtime, "inode": value.st_ino,
                "mode": stat.S_IMODE(value.st_mode), "is_file": stat.S_ISREG(value.st_mode),
                "is_dir": stat.S_ISDIR(value.st_mode)}
        self._record("stat", real, FileResult.OK)
        return FileResult(FileResult.OK, real, info=info)

    def exists(self, path):
        return self.stat(path).ok

    def listdir(self, path):
        real = self.resolve(path)
        value, err = self._with_timeout(lambda: sorted(os.listdir(real)))
        if err == "timeout":
            self._record("listdir", real, FileResult.TIMEOUT)
            return FileResult(FileResult.TIMEOUT, real, detail="listdir timed out")
        if err is not None:
            status = self._from_oserror(err)
            self._record("listdir", real, status)
            return FileResult(status, real, detail=str(err))
        self._record("listdir", real, FileResult.OK, nbytes=len(value))
        return FileResult(FileResult.OK, real, data=value)

    def read_bytes(self, path, offset=0, max_bytes=None):
        real = self.resolve(path)
        limit = min(max_bytes or self.max_read_bytes, self.max_read_bytes)

        def do_read():
            fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK)
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    return ("NOT_REGULAR", None, st.st_size)
                data = os.pread(fd, limit, offset)
                return ("OK", data, st.st_size)
            finally:
                os.close(fd)

        value, err = self._with_timeout(do_read)
        if err == "timeout":
            self._record("read", real, FileResult.TIMEOUT, offset)
            return FileResult(FileResult.TIMEOUT, real, detail="read timed out (blocked filesystem?)")
        if err is not None:
            status = self._from_oserror(err)
            self._record("read", real, status, offset)
            return FileResult(status, real, detail=str(err))
        status, data, size = value
        if status == "NOT_REGULAR":
            self._record("read", real, FileResult.NOT_REGULAR, offset)
            return FileResult(FileResult.NOT_REGULAR, real, detail="not a regular file")
        self._record("read", real, FileResult.OK, offset, len(data))
        return FileResult(FileResult.OK, real, data=data, info={"size": size},
                          truncated=(offset + len(data)) < size)
