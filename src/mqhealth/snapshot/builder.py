"""Assemble the structured JSON snapshot (schema_version 1)."""

import getpass
import platform
import socket

from mqhealth import SCHEMA_VERSION, __version__
from mqhealth.core.models import Status, exit_code_for, worst_status
from mqhealth.core.timeutil import iso


def _current_user():
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - no passwd entry, etc.
        return None


def build_snapshot(run_id, started, finished, environment, per_qm, run_findings, audit, mode="collect",
                   extras=None):
    """per_qm: list of (QueueManagerRef, QmgrStateFact, Finding).

    extras (additive, 0.2.0.dev0): optional dict with host / modules / timings / state. Every
    Phase 1 key is unchanged; schema_version stays 1.
    """
    extras = extras or {}
    all_findings = list(run_findings)
    qms = []
    for ref, fact, finding in per_qm:
        all_findings.append(finding)
        qms.append({
            "name": ref.name,
            "installation": ({"name": fact.inst_name, "path": fact.inst_path, "version": fact.inst_version}
                             if fact.inst_path or fact.inst_name else None),
            "facts": {"qmgr_state": fact.to_dict()},
            "findings": [finding.to_dict()],
        })

    counts = {s.value: 0 for s in Status}
    for f in all_findings:
        counts[f.status.value] += 1
    statuses = [f.status for f in all_findings]
    worst = worst_status(statuses)

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "mqhealth.snapshot",
        "run": {
            "id": run_id, "mode": mode, "started": iso(started), "finished": iso(finished),
            "duration_s": round((finished - started).total_seconds(), 3),
            "exit_code": exit_code_for(statuses),
        },
        "collector": {
            "name": "mqhealth", "version": __version__, "host": socket.gethostname(),
            "user": _current_user(), "python": platform.python_version(),
        },
        "summary": {
            "counts": counts,
            "worst_status": worst.value if worst else None,
            "queue_managers_checked": len(per_qm),
            "queue_managers_excluded": len(environment.excluded),
            "audit_write_failures": audit.write_failures,
        },
        "installations": [i.to_dict() for i in environment.installations],
        "queue_managers": qms,
        "findings": [f.to_dict() for f in run_findings],
        "commands": audit.records,
        # --- additive keys (0.2.0.dev0): consumers must ignore keys they do not know ---
        "host": extras.get("host", {}),
        "modules": extras.get("modules", {}),
        "timings": extras.get("timings", {}),
        "file_access": audit.file_records,
        "state": extras.get("state", {"configured": False}),
    }
