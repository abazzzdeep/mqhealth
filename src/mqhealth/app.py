"""Use-case orchestration: wires config, runner, discovery, collectors,
evaluation and snapshot together. The CLI calls only into this module."""

import logging
import uuid

from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.core.allowlist import Allowlist
from mqhealth.core.audit import AuditLog
from mqhealth.core.models import Finding, QmgrStateFact, Reason, Status, exit_code_for
from mqhealth.core.runner import CommandRunner
from mqhealth.core.timeutil import utc_now
from mqhealth.discovery.environment import discover_environment
from mqhealth.evaluation.qmgr_state import CHECK_ID as QMGR_CHECK, evaluate_qmgr_state
from mqhealth.snapshot.builder import build_snapshot

log = logging.getLogger("mqhealth.app")


def new_run_id():
    return uuid.uuid4().hex


def build_runner(config, run_id, environ=None):
    allowlist = Allowlist()
    audit = AuditLog(run_id, config.audit.file, config.audit.store_output)
    runner = CommandRunner(config.runner, config.mq, allowlist, audit, environ)
    return runner, allowlist, audit


def run_collect(config, runner, allowlist, audit, run_id):
    """Return (snapshot_dict, exit_code)."""
    started = utc_now()
    log.info("collect_started", extra={"ctx": {"config": config.source_path}})
    env = discover_environment(runner, config, allowlist)

    per_qm = []
    if config.checks.qmgr_state.enabled:
        for qm in env.queue_managers:
            try:
                fact = collect_qmgr_state(runner, qm, allowlist)
                finding = evaluate_qmgr_state(fact, config)
            except Exception as exc:  # noqa: BLE001 - one queue manager must not stop the run
                log.exception("qmgr_check_crashed", extra={"ctx": {"qmgr": qm.name}})
                fact = QmgrStateFact(qm.name, False, inst_name=qm.inst_name, inst_path=qm.inst_path,
                                     inst_version=qm.inst_version, failure_reason=Reason.INTERNAL_ERROR,
                                     failure_detail="%s: %s" % (type(exc).__name__, exc))
                finding = Finding(QMGR_CHECK, qm.name, Status.UNKNOWN,
                                  "internal error while checking: %s" % exc, reason=Reason.INTERNAL_ERROR)
            per_qm.append((qm, fact, finding))
    else:
        log.warning("check_disabled", extra={"ctx": {"check": QMGR_CHECK}})

    finished = utc_now()
    snapshot = build_snapshot(run_id, started, finished, env, per_qm, env.findings, audit)
    code = snapshot["run"]["exit_code"]
    log.info("collect_finished", extra={"ctx": {
        "exit_code": code, "worst": snapshot["summary"]["worst_status"],
        "queue_managers": len(per_qm), "commands": len(snapshot["commands"])}})
    return snapshot, code


def discovery_exit_code(env):
    return exit_code_for([f.status for f in env.findings])
