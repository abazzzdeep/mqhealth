"""Application-owned state directory: locking and atomic, checksummed state files.

Rules enforced here:
  * the directory is created 0700, owned by the current user, never a symlink, never group/world
    writable, and never under an MQ data path or a configured forbidden root (the tool must not
    write into MQ data or error-log directories);
  * only one run at a time: an exclusive non-blocking flock on <dir>/mqhealth.lock. The OS drops the
    lock when the process dies (including SIGKILL), so there are no stale lock files to clean up.
    flock is not reliable on network filesystems: keep the directory on local disk;
  * state files are 0600, written atomically (temp file + fsync + rename + directory fsync) inside a
    checksummed envelope, and capped in size;
  * state may hold only plain JSON primitives, short strings and no sensitive-looking keys, so a
    module cannot accidentally persist message text or secrets.
Read results: OK, MISSING (normal first run), CORRUPT (bad JSON, checksum mismatch, unknown
version - the file is renamed *.corrupt-<time> for diagnosis), UNREADABLE (e.g. permissions).
CORRUPT/UNREADABLE must make dependent checks UNKNOWN (Reason.STATE_UNAVAILABLE).
"""

import fcntl
import hashlib
import json
import os
import re
import stat

from mqhealth import __version__
from mqhealth.core.errors import LockHeld, StateError
from mqhealth.core.timeutil import iso, stamp, utc_now

LOCK_NAME = "mqhealth.lock"
STATE_VERSION = 1
MAX_STATE_BYTES = 1048576
MAX_STRING = 512
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SENSITIVE_KEYS = frozenset(["message", "text", "password", "passwd", "passphrase", "secret", "key", "token"])


class StateResult(object):
    OK, MISSING, CORRUPT, UNREADABLE = "OK", "MISSING", "CORRUPT", "UNREADABLE"

    def __init__(self, status, payload=None, detail=None):
        self.status = status
        self.payload = payload
        self.detail = detail

    @property
    def ok(self):
        return self.status == self.OK


def _under(path, root):
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _checksum(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _validate_payload(obj, path="payload"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise StateError("%s: keys must be strings" % path)
            if k.lower() in _SENSITIVE_KEYS:
                raise StateError("%s: key %r is not allowed in state files" % (path, k))
            _validate_payload(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _validate_payload(v, "%s[%d]" % (path, i))
    elif isinstance(obj, str):
        if len(obj) > MAX_STRING:
            raise StateError("%s: string longer than %d characters" % (path, MAX_STRING))
    elif obj is None or isinstance(obj, (bool, int, float)):
        pass
    else:
        raise StateError("%s: unsupported type %s" % (path, type(obj).__name__))


class StateStore(object):
    def __init__(self, directory, forbidden_roots=()):
        self.directory = directory
        self.forbidden_roots = list(forbidden_roots)
        self._lock_fd = None

    # ------------------------------------------------------------ safety checks
    def add_forbidden_roots(self, roots):
        self.forbidden_roots.extend(r for r in roots if r)

    def problems(self):
        """Return a list of reasons the directory is unsafe (empty list = safe). Writes nothing."""
        out = []
        d = self.directory
        if not os.path.isabs(d):
            return ["state directory must be an absolute path"]
        try:
            st = os.lstat(d)
        except FileNotFoundError:
            return []                       # will be created on first use
        except OSError as exc:
            return ["cannot inspect state directory: %s" % exc]
        if stat.S_ISLNK(st.st_mode):
            out.append("state directory is a symbolic link")
        elif not stat.S_ISDIR(st.st_mode):
            out.append("state path is not a directory")
        else:
            if st.st_uid != os.geteuid():
                out.append("state directory is not owned by the current user")
            if st.st_mode & 0o077:
                out.append("state directory permissions are %s; must be 0700" % oct(st.st_mode & 0o777))
        for root in self.forbidden_roots:
            if _under(d, root):
                out.append("state directory is inside a forbidden location (%s)" % root)
        return out

    def exists(self):
        return os.path.isdir(self.directory)

    def prepare(self):
        """Create the directory if needed (0700) and verify it is safe; raise StateError otherwise."""
        problems = self.problems()
        if problems:
            raise StateError("; ".join(problems))
        if not os.path.exists(self.directory):
            parent = os.path.dirname(self.directory.rstrip(os.sep)) or os.sep
            try:
                os.makedirs(parent, exist_ok=True)
                os.mkdir(self.directory, 0o700)
            except OSError as exc:
                raise StateError("cannot create state directory %s: %s" % (self.directory, exc))
            problems = self.problems()
            if problems:
                raise StateError("; ".join(problems))

    def assert_outside(self, roots):
        """Called after discovery with MQ data paths: state must never live under them."""
        for root in roots:
            if root and _under(self.directory, root):
                raise StateError("state directory %s is inside the MQ data path %s" % (self.directory, root))

    # ----------------------------------------------------------------- locking
    def acquire_lock(self, run_id):
        lock_path = os.path.join(self.directory, LOCK_NAME)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            holder = ""
            try:
                holder = os.pread(fd, 512, 0).decode("utf-8", "replace").strip()
            except OSError:
                pass
            os.close(fd)
            raise LockHeld("another mqhealth run holds the lock%s" % (" (%s)" % holder if holder else ""))
        info = json.dumps({"pid": os.getpid(), "run_id": run_id, "started": iso(utc_now())})
        os.ftruncate(fd, 0)
        os.pwrite(fd, info.encode("utf-8"), 0)
        self._lock_fd = fd

    def lock_available(self):
        """True if the lock could be taken right now (it is released immediately)."""
        lock_path = os.path.join(self.directory, LOCK_NAME)
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return True
        except (BlockingIOError, OSError):
            return False
        finally:
            os.close(fd)

    def release_lock(self):
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(self._lock_fd)
                self._lock_fd = None

    # ------------------------------------------------------------------- files
    def _path(self, name):
        if not _NAME_RE.match(name):
            raise StateError("invalid state file name %r" % (name,))
        return os.path.join(self.directory, name)

    def read(self, name):
        path = self._path(name)
        try:
            with open(path, "rb") as fh:
                raw = fh.read(MAX_STATE_BYTES + 1)
        except FileNotFoundError:
            return StateResult(StateResult.MISSING)
        except OSError as exc:
            return StateResult(StateResult.UNREADABLE, detail=str(exc))
        problem = None
        env = None
        if len(raw) > MAX_STATE_BYTES:
            problem = "state file exceeds the size limit"
        else:
            try:
                env = json.loads(raw.decode("utf-8"))
                if not isinstance(env, dict) or env.get("state_version") != STATE_VERSION or "payload" not in env:
                    problem = "unknown state format or version"
                elif env.get("sha256") != _checksum(env["payload"]):
                    problem = "checksum mismatch"
            except (ValueError, UnicodeDecodeError):
                problem = "not valid JSON"
        if problem:
            try:
                os.rename(path, "%s.corrupt-%s" % (path, stamp(utc_now())))
            except OSError:
                pass
            return StateResult(StateResult.CORRUPT, detail=problem)
        return StateResult(StateResult.OK, payload=env["payload"])

    def write(self, name, payload):
        _validate_payload(payload)
        path = self._path(name)
        envelope = {"state_version": STATE_VERSION, "written_by": __version__,
                    "written_at": iso(utc_now()), "sha256": _checksum(payload), "payload": payload}
        data = (json.dumps(envelope, indent=1) + "\n").encode("utf-8")
        if len(data) > MAX_STATE_BYTES:
            raise StateError("state payload exceeds %d bytes" % MAX_STATE_BYTES)
        tmp = "%s.tmp-%d" % (path, os.getpid())
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
            dfd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise StateError("cannot write state file %s: %s" % (name, exc))
