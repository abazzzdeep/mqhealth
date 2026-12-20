"""Atomic snapshot writer: temp file in the target directory, then rename."""

import json
import os
import re
import tempfile

from mqhealth.core.errors import SnapshotWriteError
from mqhealth.core.timeutil import stamp, utc_now


def snapshot_filename(host, run_id, when=None):
    when = when or utc_now()
    safe_host = re.sub(r"[^A-Za-z0-9._-]", "_", host or "unknown")
    return "snapshot_%s_%s_%s.json" % (safe_host, stamp(when), run_id[:8])


def write_snapshot(snapshot, directory, file_mode=0o600):
    """Write the snapshot and return its final path."""
    try:
        os.makedirs(directory, mode=0o750, exist_ok=True)
        final = os.path.join(directory, snapshot_filename(snapshot["collector"]["host"], snapshot["run"]["id"]))
        fd, tmp = tempfile.mkstemp(prefix=".tmp_snapshot_", dir=directory)
    except OSError as exc:
        raise SnapshotWriteError("cannot prepare snapshot directory %s: %s" % (directory, exc))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, file_mode)
        os.replace(tmp, final)
    except (OSError, TypeError, ValueError) as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise SnapshotWriteError("cannot write snapshot %s: %s" % (final, exc))
    return final
