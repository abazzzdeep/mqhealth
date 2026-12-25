"""Command audit trail.

Every command the runner executes (or rejects) produces one record: what was
run, against which installation, for what purpose, how long it took, the exit
code, and a SHA-256 of the output. Records are kept in memory (so the snapshot
can reference them) and optionally appended as JSON lines to a file.

Output text is NOT stored unless audit.store_output is enabled, because
command output can contain host and object names.
"""

import json
import logging
import os

from mqhealth.core.errors import MqHealthError

log = logging.getLogger("mqhealth.audit")

_MAX_STORED_OUTPUT = 8192


class AuditLog(object):
    def __init__(self, run_id, path=None, store_output=False):
        self.run_id = run_id
        self.path = path
        self.store_output = store_output
        self.write_failures = 0
        self._counter = 0
        self._records = []
        self._file_records = []
        if path:
            self._check_writable()

    def _check_writable(self):
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, mode=0o750, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            os.close(fd)
        except OSError as exc:
            raise MqHealthError("audit file is not writable (%s): %s" % (self.path, exc))

    def next_id(self):
        self._counter += 1
        return "c%04d" % self._counter

    @property
    def records(self):
        return list(self._records)

    @property
    def file_records(self):
        return list(self._file_records)

    def record_file_access(self, entry):
        """Audit a read-only file access (path, offset, bytes, outcome - never content)."""
        entry = dict(entry)
        entry["kind"] = "file_access"
        entry["run_id"] = self.run_id
        self._file_records.append(entry)
        if not self.path:
            return
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
            finally:
                os.close(fd)
        except OSError as exc:
            self.write_failures += 1
            log.error("audit_write_failed", extra={"ctx": {"path": self.path, "error": str(exc)}})

    def record(self, entry, stdout="", stderr=""):
        self._records.append(entry)
        if not self.path:
            return
        line = dict(entry)
        if self.store_output:
            line["stdout"] = stdout[:_MAX_STORED_OUTPUT]
            line["stderr"] = stderr[:_MAX_STORED_OUTPUT]
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (json.dumps(line, sort_keys=True) + "\n").encode("utf-8"))
            finally:
                os.close(fd)
        except OSError as exc:
            self.write_failures += 1
            log.error("audit_write_failed", extra={"ctx": {"path": self.path, "error": str(exc)}})
