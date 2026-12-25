"""The single place where external commands are executed.

Guarantees:
  * the allowlist is consulted first; rejected requests never start a process
  * shell=False, argument vector only, stdin closed unless MQSC is supplied
  * every call has a timeout; on expiry the whole process group is killed
  * the environment is built from an explicit pass-through list
  * every call (and every rejection) is written to the audit trail
  * output size is capped while it is read (memory is bounded); exceeding the cap
    kills the process group and yields Outcome.OUTPUT_TRUNCATED, which is never ok
  * the runner never interprets output; a missing executable, a permission
    error, a timeout and a non-zero exit are distinct outcomes
"""

import hashlib
import logging
import os
import selectors
import signal
import subprocess
import threading
import time
from enum import Enum

from mqhealth.core.errors import CommandNotAllowed
from mqhealth.core.timeutil import iso_from_epoch

log = logging.getLogger("mqhealth.runner")

_KILL_GRACE_S = 5


class Outcome(str, Enum):
    OK = "OK"
    NONZERO_EXIT = "NONZERO_EXIT"
    TIMEOUT = "TIMEOUT"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    NOT_FOUND = "NOT_FOUND"
    OS_ERROR = "OS_ERROR"
    OUTPUT_TRUNCATED = "OUTPUT_TRUNCATED"   # added in 0.2.0.dev0: output exceeded the cap


class CommandRequest(object):
    def __init__(self, tool, args=None, installation_path=None, stdin_text=None,
                 timeout_s=None, purpose="", qmgr=None, max_output_bytes=None):
        self.tool = tool
        self.args = list(args or [])
        self.installation_path = installation_path
        self.stdin_text = stdin_text
        self.timeout_s = timeout_s
        self.purpose = purpose
        self.qmgr = qmgr
        self.max_output_bytes = max_output_bytes   # per-request override of the output cap


class CommandResult(object):
    def __init__(self, id, tool, argv, exec_path, outcome, exit_code=None,
                 stdout="", stderr="", duration_s=0.0, timeout_s=None,
                 truncated=False, detail=None):
        self.id = id
        self.tool = tool
        self.argv = argv
        self.exec_path = exec_path
        self.outcome = outcome
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr
        self.duration_s = duration_s
        self.timeout_s = timeout_s
        self.truncated = truncated
        self.detail = detail

    @property
    def ok(self):
        return self.outcome == Outcome.OK


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _is_executable_file(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _feed_stdin(pipe, data):
    try:
        pipe.write(data)
        pipe.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        try:
            pipe.close()
        except (OSError, ValueError):
            pass


def _read_bounded(proc, stdin_bytes, timeout, cap):
    """Read stdout/stderr incrementally with a hard per-stream cap and an overall deadline.

    Returns (stdout_bytes, stderr_bytes, timed_out, truncated). Memory use is bounded by
    2 * cap plus one read chunk, however much the command writes.
    """
    out, err = bytearray(), bytearray()
    timed_out = truncated = False
    deadline = time.monotonic() + timeout
    sel = selectors.DefaultSelector()
    for stream, buf in ((proc.stdout, out), (proc.stderr, err)):
        os.set_blocking(stream.fileno(), False)
        sel.register(stream, selectors.EVENT_READ, buf)
    if stdin_bytes is not None:
        threading.Thread(target=_feed_stdin, args=(proc.stdin, stdin_bytes), daemon=True).start()
    open_streams = 2
    try:
        while open_streams and not truncated:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            for key, _ in sel.select(timeout=min(remaining, 0.5)):
                try:
                    chunk = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    sel.unregister(key.fileobj)
                    open_streams -= 1
                    continue
                room = cap - len(key.data)
                if len(chunk) > room:
                    key.data.extend(chunk[:max(room, 0)])
                    truncated = True
                    break
                key.data.extend(chunk)
    finally:
        sel.close()
    return bytes(out), bytes(err), timed_out, truncated


class CommandRunner(object):
    def __init__(self, runner_cfg, mq_cfg, allowlist, audit, environ=None):
        self._cfg = runner_cfg
        self._mq = mq_cfg
        self._allow = allowlist
        self._audit = audit
        self._environ = dict(os.environ if environ is None else environ)
        self._bootstrap_dirs = self._compute_bootstrap_dirs()

    # ------------------------------------------------------------------ paths
    def _compute_bootstrap_dirs(self):
        dirs = []

        def add(d):
            if d and d not in dirs:
                dirs.append(d)

        for p in self._mq.bootstrap_paths:
            add(os.path.join(p, "bin"))
            add(p)
        if self._mq.use_env_installation_path:
            envp = self._environ.get("MQ_INSTALLATION_PATH")
            if envp:
                add(os.path.join(envp, "bin"))
        if self._mq.use_path_lookup:
            for d in self._environ.get("PATH", "").split(os.pathsep):
                if d and os.path.isabs(d):
                    add(d)
        return dirs

    @property
    def bootstrap_dirs(self):
        return list(self._bootstrap_dirs)

    def _resolve(self, request):
        """Return (path_or_None, Outcome_or_None, detail)."""
        if request.installation_path:
            candidates = [os.path.join(request.installation_path, "bin", request.tool)]
        else:
            candidates = [os.path.join(d, request.tool) for d in self._bootstrap_dirs]
        exists_not_exec = None
        for c in candidates:
            if _is_executable_file(c):
                return c, None, None
            if os.path.isfile(c) and exists_not_exec is None:
                exists_not_exec = c
        if exists_not_exec:
            return None, Outcome.PERMISSION_DENIED, "not executable by this account: %s" % exists_not_exec
        where = request.installation_path or "bootstrap locations (%d searched)" % len(candidates)
        return None, Outcome.NOT_FOUND, "%s not found in %s" % (request.tool, where)

    def _build_env(self, request):
        env = {}
        for k in self._mq.env_passthrough:
            if k in self._environ:
                env[k] = self._environ[k]
        env.update(self._mq.extra_env)
        env["LC_ALL"] = "C"   # stable, untranslated output for parsing
        env["LANG"] = "C"
        if request.installation_path:
            env["MQ_INSTALLATION_PATH"] = request.installation_path
        return env

    def _cap_for(self, request):
        if request.max_output_bytes:
            return int(request.max_output_bytes)
        by_tool = getattr(self._cfg, "max_output_bytes_by_tool", {}) or {}
        return int(by_tool.get(request.tool, self._cfg.max_output_bytes))

    def _timeout_for(self, request):
        if request.timeout_s:
            return float(request.timeout_s)
        return float(self._cfg.timeouts_s.get(request.tool, self._cfg.default_timeout_s))

    # -------------------------------------------------------------------- run
    def run(self, request):
        cid = self._audit.next_id()
        timeout = self._timeout_for(request)
        try:
            policy = self._allow.check(request.tool, request.args, request.stdin_text)
        except CommandNotAllowed as exc:
            self._audit.record({
                "id": cid, "run_id": self._audit.run_id, "tool": request.tool,
                "argv": [request.tool] + list(request.args), "purpose": request.purpose,
                "qmgr": request.qmgr, "outcome": "REJECTED", "detail": str(exc),
            })
            log.error("command_rejected", extra={"ctx": {"id": cid, "tool": request.tool, "reason": str(exc)}})
            raise

        exec_path, bad_outcome, detail = self._resolve(request)
        argv = [exec_path or request.tool] + request.args
        started_wall = time.time()
        started = time.monotonic()
        stdout = stderr = ""
        exit_code = None
        truncated = False
        outcome = bad_outcome

        if exec_path is not None:
            env = self._build_env(request)
            stdin_bytes = request.stdin_text.encode("utf-8") if request.stdin_text is not None else None
            try:
                proc = subprocess.Popen(
                    argv,
                    stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env=env, shell=False, close_fds=True, start_new_session=True)
            except PermissionError as exc:
                outcome, detail = Outcome.PERMISSION_DENIED, str(exc)
            except FileNotFoundError as exc:
                outcome, detail = Outcome.NOT_FOUND, str(exc)
            except OSError as exc:
                outcome, detail = Outcome.OS_ERROR, str(exc)
            else:
                cap = self._cap_for(request)
                out_b, err_b, timed_out, over_cap = _read_bounded(proc, stdin_bytes, timeout, cap)
                if timed_out or over_cap:
                    self._kill_group(proc)
                else:
                    remaining = max(0.5, timeout - (time.monotonic() - started))
                    try:
                        proc.wait(timeout=remaining)
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        self._kill_group(proc)
                try:
                    proc.wait(timeout=_KILL_GRACE_S)
                except subprocess.TimeoutExpired:  # pragma: no cover - process refuses to die
                    pass
                for stream in (proc.stdout, proc.stderr):
                    try:
                        stream.close()
                    except OSError:
                        pass
                exit_code = proc.returncode
                if timed_out:
                    outcome, detail = Outcome.TIMEOUT, "timed out after %.1fs" % timeout
                elif over_cap:
                    truncated = True
                    outcome, detail = Outcome.OUTPUT_TRUNCATED, "output exceeded %d bytes and was cut off" % cap
                else:
                    outcome = Outcome.OK if exit_code in policy.ok_exit_codes else Outcome.NONZERO_EXIT
                stdout = out_b.decode("utf-8", errors="replace")
                stderr = err_b.decode("utf-8", errors="replace")

        duration = time.monotonic() - started
        self._audit.record({
            "id": cid, "run_id": self._audit.run_id, "started": iso_from_epoch(started_wall),
            "tool": request.tool, "exec_path": exec_path, "argv": argv,
            "installation_path": request.installation_path, "purpose": request.purpose,
            "qmgr": request.qmgr, "timeout_s": timeout, "duration_s": round(duration, 3),
            "outcome": outcome.value, "exit_code": exit_code, "detail": detail,
            "stdout_bytes": len(stdout.encode("utf-8")), "stderr_bytes": len(stderr.encode("utf-8")),
            "stdout_sha256": _sha256(stdout), "truncated": truncated,
            "stdin": request.stdin_text,
        }, stdout=stdout, stderr=stderr)
        log.info("command_finished", extra={"ctx": {
            "id": cid, "tool": request.tool, "qmgr": request.qmgr, "outcome": outcome.value,
            "exit_code": exit_code, "duration_s": round(duration, 3), "purpose": request.purpose}})
        return CommandResult(cid, request.tool, argv, exec_path, outcome, exit_code,
                             stdout, stderr, duration, timeout, truncated, detail)

    @staticmethod
    def _kill_group(proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # start_new_session => pgid == pid
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
