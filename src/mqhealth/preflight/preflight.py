"""Preflight: report which checks can run on this host, and what limits them.

Read-only. By default it only inspects files (existence / executability) and
runs the same allowlisted ``dspmq``/``dspmqver`` queries as ``collect``.
With ``probe_mqsc=True`` it also sends ONE statement, ``DISPLAY QMSTATUS``, to
each running queue manager through ``runmqsc`` to learn whether MQSC-based
checks will be permitted for this account. That probe is opt-in.
"""

import logging
import os

from mqhealth import SCHEMA_VERSION, __version__
from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.core.failures import classify_failure
from mqhealth.core.models import Reason, Status
from mqhealth.core.runner import CommandRequest
from mqhealth.core.state import StateStore
from mqhealth.discovery.environment import discover_environment
from mqhealth.evaluation.qmgr_state import RUNNING, _norm, evaluate_qmgr_state

log = logging.getLogger("mqhealth.preflight")

TOOLS = ("dspmq", "dspmqver", "runmqsc")

# Checks planned for later releases; reported honestly as not implemented.
PLANNED_CHECKS = [
    ("queue.depth", "mqsc"), ("channel.status", "mqsc"), ("xmitq.depth", "mqsc"),
    ("listener.status", "mqsc"), ("filesystem.usage", "filesystem"),
    ("errorlog.recent", "filesystem"), ("certificate.expiry", "key repository"),
]


def _account(mq_cfg):
    info = {"uid": None, "user": None, "groups": [], "is_root": None, "in_admin_group": None,
            "admin_group": mq_cfg.admin_group}
    try:
        uid = os.getuid()
        info["uid"] = uid
        info["is_root"] = (uid == 0)
        import grp
        import pwd
        pw = pwd.getpwuid(uid)
        info["user"] = pw.pw_name
        names = []
        for gid in os.getgrouplist(pw.pw_name, pw.pw_gid):
            try:
                names.append(grp.getgrgid(gid).gr_name)
            except KeyError:
                names.append(str(gid))
        info["groups"] = sorted(set(names))
        info["in_admin_group"] = mq_cfg.admin_group in names
    except (ImportError, AttributeError, KeyError, OSError):
        pass  # non-POSIX or restricted environment: leave unknown (None)
    return info


def _tool_report(install_path):
    out = {}
    for tool in TOOLS:
        p = os.path.join(install_path, "bin", tool)
        out[tool] = {"path": p, "present": os.path.isfile(p),
                     "executable": os.path.isfile(p) and os.access(p, os.X_OK)}
    return out


def _mqsc_probe(runner, qm, allowlist):
    res = runner.run(CommandRequest(
        "runmqsc", [qm.name], installation_path=qm.inst_path, stdin_text="DISPLAY QMSTATUS\n",
        purpose="preflight MQSC permission probe", qmgr=qm.name))
    if res.ok and "QMNAME(" in res.stdout.upper().replace(" ", ""):
        return {"attempted": True, "status": "ok", "reason": None, "detail": None, "command_id": res.id}
    if res.ok:
        return {"attempted": True, "status": "unknown", "reason": Reason.PARSE_ERROR.value,
                "detail": "runmqsc exited normally but returned no queue manager status", "command_id": res.id}
    reason, detail = classify_failure(res, allowlist)
    return {"attempted": True, "status": "failed", "reason": reason.value, "detail": detail, "command_id": res.id}


def _state_block(config, data_paths):
    """Readiness of the optional state directory. Creates nothing except the lock file in an existing directory."""
    if not config.state.dir:
        return {"configured": False}
    store = StateStore(config.state.dir, config.state.forbidden_roots)
    store.add_forbidden_roots(data_paths)
    problems = store.problems()
    block = {"configured": True, "exists": store.exists(), "problems": problems,
             "directory_ok": not problems, "lock_available": None}
    if store.exists() and not problems:
        block["lock_available"] = store.lock_available()
    return block


def run_preflight(config, runner, allowlist, probe_mqsc=False):
    env = discover_environment(runner, config, allowlist)
    issues = [f.to_dict() for f in env.findings]

    installations = []
    for inst in env.installations:
        d = inst.to_dict()
        d["tools"] = _tool_report(inst.path)
        installations.append(d)

    qms, states = [], []
    for qm in env.queue_managers:
        try:
            fact = collect_qmgr_state(runner, qm, allowlist)
            finding = evaluate_qmgr_state(fact, config)
            state_check = {"available": fact.collected, "status": finding.status.value,
                           "reason": finding.reason.value if finding.reason else None,
                           "detail": fact.failure_detail, "observed_state": fact.state}
            running = fact.collected and _norm(fact.state) == RUNNING
        except Exception as exc:  # noqa: BLE001 - isolate per queue manager
            log.exception("preflight_qmgr_failed", extra={"ctx": {"qmgr": qm.name}})
            state_check = {"available": False, "status": Status.UNKNOWN.value,
                           "reason": Reason.INTERNAL_ERROR.value, "detail": str(exc), "observed_state": None}
            running = False
        states.append(state_check["available"])

        if not probe_mqsc:
            probe = {"attempted": False, "status": "not_attempted",
                     "detail": "run with --probe-mqsc to test MQSC access"}
        elif not running:
            probe = {"attempted": False, "status": "skipped",
                     "detail": "queue manager is not in the Running state"}
        else:
            try:
                probe = _mqsc_probe(runner, qm, allowlist)
            except Exception as exc:  # noqa: BLE001
                probe = {"attempted": True, "status": "failed", "reason": Reason.INTERNAL_ERROR.value,
                         "detail": str(exc)}
        qms.append({"name": qm.name,
                    "installation": {"name": qm.inst_name, "path": qm.inst_path, "version": qm.inst_version},
                    "state_check": state_check, "mqsc_probe": probe})

    # Aggregate availability of the one implemented check.
    if not states:
        state_avail, state_note = "unavailable", "no queue managers to check"
    elif all(states):
        state_avail, state_note = "available", None
    elif any(states):
        state_avail, state_note = "limited", "state could not be read for some queue managers"
    else:
        state_avail, state_note = "unavailable", "state could not be read for any queue manager"

    # Queue managers that are not running are skipped, not failed: judge access
    # only on the probes that were actually attempted.
    probes = [q["mqsc_probe"]["status"] for q in qms if q["mqsc_probe"]["status"] != "skipped"]
    if not probe_mqsc:
        mqsc_summary = "not_attempted"
    elif not probes:
        mqsc_summary = "unverified"
    elif all(p == "ok" for p in probes):
        mqsc_summary = "ok"
    elif any(p == "ok" for p in probes):
        mqsc_summary = "partial"
    elif any(p == "failed" for p in probes):
        mqsc_summary = "failed"
    else:
        mqsc_summary = "unverified"

    checks = [{"id": "qmgr.state", "status": state_avail, "note": state_note}]
    for cid, needs in PLANNED_CHECKS:
        entry = {"id": cid, "status": "not_implemented", "note": None, "needs": needs}
        if needs == "mqsc":
            entry["mqsc_access"] = mqsc_summary
        checks.append(entry)

    data_paths = sorted({i.data_path for i in env.installations if i.data_path})
    readiness = [{"path": os.path.join(p, "errors"),
                  "readable": os.access(os.path.join(p, "errors"), os.R_OK | os.X_OK)}
                 for p in data_paths]

    limited = (state_avail != "available" or bool(issues) or mqsc_summary in ("failed", "partial"))
    nothing = (not env.installations and not env.queue_managers) or state_avail == "unavailable"
    return {
        "schema_version": SCHEMA_VERSION, "kind": "mqhealth.preflight", "tool_version": __version__,
        "account": _account(config.mq),
        "bootstrap_search_dirs": runner.bootstrap_dirs,
        "installations": installations,
        "queue_managers": qms,
        "queue_managers_excluded": env.excluded,
        "checks": checks,
        "system_error_dirs": readiness,
        "state": _state_block(config, data_paths),
        "issues": issues,
        "result": "nothing_usable" if nothing else ("limited" if limited else "ready"),
    }
