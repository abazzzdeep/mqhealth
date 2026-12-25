"""Use-case orchestration: wires config, runner, discovery, collectors,
evaluation and snapshot together. The CLI calls only into this module."""

import logging
import time
import uuid

from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.core.allowlist import Allowlist
from mqhealth.core.audit import AuditLog
from mqhealth.core.fileaccess import FileGateway
from mqhealth.core.modules import REGISTRY
from mqhealth.core.state import StateStore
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
    """Return (snapshot_dict, exit_code).

    If state.dir is configured, an exclusive lock is held for the whole run (LockHeld -> exit 75).
    """
    started = utc_now()
    timings = {}
    store = None
    state_info = {"configured": False}
    if config.state.dir:
        store = StateStore(config.state.dir, config.state.forbidden_roots)
        store.prepare()
        store.acquire_lock(run_id)
        state_info = {"configured": True, "lock_acquired": True}
    try:
        log.info("collect_started", extra={"ctx": {"config": config.source_path}})
        t0 = time.monotonic()
        env = discover_environment(runner, config, allowlist)
        timings["discovery_s"] = round(time.monotonic() - t0, 3)

        data_paths = [i.data_path for i in env.installations if i.data_path]
        if store:
            store.assert_outside(data_paths)          # never keep state under an MQ data path
        gateway = FileGateway(data_paths + list(config.files.extra_roots), audit,
                              config.files.read_timeout_s, config.files.max_read_bytes)
        modules = {}

        per_qm = []
        t0 = time.monotonic()
        if config.checks.qmgr_state.enabled:
            modules["qmgr_state"] = {"status": "ran"}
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
            modules["qmgr_state"] = {"status": "disabled"}
            log.warning("check_disabled", extra={"ctx": {"check": QMGR_CHECK}})
        timings["qmgr_state_s"] = round(time.monotonic() - t0, 3)

        for spec in REGISTRY:                          # empty in M0: hook for M1 and later
            modules[spec.name] = {"status": "disabled"} if not spec.enabled(config) else {"status": "pending"}

        finished = utc_now()
        timings["total_s"] = round((finished - started).total_seconds(), 3)
        snapshot = build_snapshot(run_id, started, finished, env, per_qm, env.findings, audit,
                                  extras={"modules": modules, "timings": timings, "state": state_info,
                                          "host": {}})
        code = snapshot["run"]["exit_code"]
        log.info("collect_finished", extra={"ctx": {
            "exit_code": code, "worst": snapshot["summary"]["worst_status"],
            "queue_managers": len(per_qm), "commands": len(snapshot["commands"])}})
        return snapshot, code
    finally:
        if store:
            store.release_lock()


def discovery_exit_code(env):
    return exit_code_for([f.status for f in env.findings])
