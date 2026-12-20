"""Discover queue managers with ``dspmq -o all`` and map them to installations."""

import fnmatch
import logging

from mqhealth.core.failures import classify_failure
from mqhealth.core.models import Finding, QueueManagerRef, Reason, Status
from mqhealth.core.runner import CommandRequest
from mqhealth.discovery.parsing import parse_dspmq_output

log = logging.getLogger("mqhealth.discovery")

CHECK_ID = "discovery.queue_managers"


class QueueManagerDiscovery(object):
    def __init__(self, queue_managers, excluded, findings):
        self.queue_managers = queue_managers  # selected by include/exclude
        self.excluded = excluded              # names filtered out by configuration
        self.findings = findings


def _selected(name, include, exclude):
    inc = any(fnmatch.fnmatchcase(name, p) for p in include)
    exc = any(fnmatch.fnmatchcase(name, p) for p in exclude)
    return inc and not exc


def discover_queue_managers(runner, installations, discovery_cfg, allowlist=None):
    findings = []
    # None = bootstrap utility first; then each known installation in turn.
    attempts = [None] + [i.path for i in installations]
    res = None
    last_failure = None
    for inst_path in attempts:
        res = runner.run(CommandRequest(
            "dspmq", ["-o", "all"], installation_path=inst_path, purpose="list queue managers"))
        if res.ok:
            last_failure = None
            break
        last_failure = (res, classify_failure(res, allowlist))
        log.warning("queue_manager_listing_failed", extra={"ctx": {
            "installation_path": inst_path, "reason": last_failure[1][0].value}})
        if last_failure[1][0] == Reason.MQ_NOT_FOUND and inst_path is None and not installations:
            break

    if last_failure is not None:
        fres, (reason, detail) = last_failure
        findings.append(Finding(CHECK_ID, "host", Status.UNKNOWN,
                                "could not list queue managers: " + detail, reason=reason,
                                evidence=[fres.id]))
        return QueueManagerDiscovery([], [], findings)

    records, unparsed = parse_dspmq_output(res.stdout)
    if unparsed:
        findings.append(Finding(
            CHECK_ID, "host", Status.UNKNOWN,
            "%d line(s) of dspmq output could not be parsed" % len(unparsed),
            reason=Reason.PARSE_ERROR, evidence=[res.id],
            observed={"unparsed_sample": unparsed[:3]}))

    refs, excluded, seen = [], [], set()
    for rec in records:
        name = rec["QMNAME"]
        if name in seen:
            findings.append(Finding(CHECK_ID, name, Status.UNKNOWN, "queue manager listed more than once",
                                    reason=Reason.PARSE_ERROR, evidence=[res.id]))
            continue
        seen.add(name)
        if not _selected(name, discovery_cfg.queue_managers.include, discovery_cfg.queue_managers.exclude):
            excluded.append(name)
            continue
        refs.append(QueueManagerRef(
            name=name, listed_status=rec.get("STATUS"), default=rec.get("DEFAULT"),
            standby=rec.get("STANDBY"), inst_name=rec.get("INSTNAME"),
            inst_path=rec.get("INSTPATH"), inst_version=rec.get("INSTVER")))

    return QueueManagerDiscovery(refs, excluded, findings)
