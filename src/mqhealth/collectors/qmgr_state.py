"""Collect the operational state of one queue manager (facts only).

Runs ``dspmq -m <QM> -o all`` from the queue manager's OWN installation, so
the state is authoritative. This module never decides severity and never
treats missing or malformed output as success.
"""

import logging

from mqhealth.core.failures import classify_failure
from mqhealth.core.models import QmgrStateFact, Reason
from mqhealth.core.runner import CommandRequest
from mqhealth.discovery.parsing import parse_dspmq_output

log = logging.getLogger("mqhealth.collector.qmgr_state")


def collect_qmgr_state(runner, qm, allowlist=None):
    res = runner.run(CommandRequest(
        "dspmq", ["-m", qm.name, "-o", "all"], installation_path=qm.inst_path,
        purpose="queue manager state", qmgr=qm.name))

    def failed(reason, detail):
        log.warning("qmgr_state_not_collected", extra={"ctx": {
            "qmgr": qm.name, "reason": reason.value, "detail": detail, "command": res.id}})
        return QmgrStateFact(qm.name, False, inst_name=qm.inst_name, inst_path=qm.inst_path,
                             inst_version=qm.inst_version, failure_reason=reason,
                             failure_detail=detail, command_id=res.id)

    if not res.ok:
        reason, detail = classify_failure(res, allowlist)
        return failed(reason, detail)

    if not res.stdout.strip():
        return failed(Reason.EMPTY_OUTPUT, "dspmq returned no output for this queue manager")

    records, unparsed = parse_dspmq_output(res.stdout)
    match = [r for r in records if r.get("QMNAME") == qm.name]
    if not match:
        return failed(Reason.PARSE_ERROR,
                      "no parsable record for %s in dspmq output (%d line(s) unparsed)"
                      % (qm.name, len(unparsed)))
    rec = match[0]
    state = rec.get("STATUS")
    if not state:
        return failed(Reason.PARSE_ERROR, "dspmq record for %s has no STATUS value" % qm.name)

    return QmgrStateFact(
        qm.name, True, state=state, default=rec.get("DEFAULT"), standby=rec.get("STANDBY"),
        inst_name=rec.get("INSTNAME") or qm.inst_name, inst_path=rec.get("INSTPATH") or qm.inst_path,
        inst_version=rec.get("INSTVER") or qm.inst_version, command_id=res.id)
