"""Discover IBM MQ installations using supported MQ utilities only.

Sources (never mqinst.ini, which IBM states must not be read directly, and
never dspmqinst, which is documented as root-only on Linux):
  1. ``dspmqver -i``   - lists installations on the system
  2. ``dspmqver``      - per-installation detail (version, level, data path)
  3. queue manager listing (INSTPATH/INSTNAME), merged in by the caller

Failures are returned as Findings, never raised: a host where discovery fails
must still produce a snapshot that says so.
"""

import logging
import os

from mqhealth.core.failures import classify_failure
from mqhealth.core.models import Finding, Installation, Reason, Status
from mqhealth.core.runner import CommandRequest
from mqhealth.discovery.parsing import parse_dspmqver_output

log = logging.getLogger("mqhealth.discovery")

CHECK_ID = "discovery.installations"


class InstallationDiscovery(object):
    def __init__(self, installations, findings):
        self.installations = installations
        self.findings = findings


def _finding(status, message, reason=None, evidence=None, observed=None):
    return Finding(CHECK_ID, "host", status, message, reason=reason,
                   evidence=evidence, observed=observed)


def _from_record(rec, source):
    path = rec.get("InstPath")
    name = rec.get("InstName")
    if not path or not os.path.isabs(path):
        return None
    return Installation(name=name, path=path, version=rec.get("Version"),
                        primary=_yes_no(rec.get("Primary")), data_path=rec.get("DataPath"),
                        level=rec.get("Level"), sources=[source])


def _yes_no(v):
    """'Yes'/'No' -> True/False; anything else (e.g. dspmqver prints 'N/A') -> None."""
    if v is None:
        return None
    t = v.strip().lower()
    if t in ("yes", "y", "true"):
        return True
    if t in ("no", "n", "false"):
        return False
    return None


def discover_installations(runner, allowlist=None):
    findings = []
    installs = {}  # path -> Installation (insertion ordered)

    res = runner.run(CommandRequest("dspmqver", ["-i"], purpose="list MQ installations"))
    if res.ok:
        records = parse_dspmqver_output(res.stdout)
        usable = 0
        for rec in records:
            inst = _from_record(rec, "dspmqver -i")
            if inst is None:
                findings.append(_finding(
                    Status.UNKNOWN, "dspmqver -i returned an installation block without a usable InstPath",
                    Reason.PARSE_ERROR, [res.id], {"keys": sorted(rec.keys())}))
                continue
            installs.setdefault(inst.path, inst)
            usable += 1
        if usable == 0 and not findings:
            findings.append(_finding(
                Status.UNKNOWN, "dspmqver -i produced no parsable installation information",
                Reason.EMPTY_OUTPUT if not res.stdout.strip() else Reason.PARSE_ERROR, [res.id]))
    else:
        reason, detail = classify_failure(res, allowlist)
        findings.append(_finding(Status.UNKNOWN, "could not list MQ installations: " + detail,
                                 reason, [res.id]))
        log.warning("installation_listing_failed", extra={"ctx": {"reason": reason.value, "detail": detail}})
        if reason == Reason.MQ_NOT_FOUND:
            # No MQ utility could be located at all: nothing further can be attempted.
            return InstallationDiscovery([], findings)

    # Per-installation detail. Failure here is a finding, not a stop.
    for path, inst in list(installs.items()):
        det = runner.run(CommandRequest("dspmqver", [], installation_path=path,
                                        purpose="installation detail"))
        if not det.ok:
            reason, detail = classify_failure(det, allowlist)
            findings.append(_finding(
                Status.UNKNOWN, "dspmqver failed for installation %s: %s" % (inst.name or path, detail),
                reason, [det.id], {"installation_path": path}))
            continue
        recs = parse_dspmqver_output(det.stdout)
        if not recs:
            findings.append(_finding(
                Status.UNKNOWN, "dspmqver gave no parsable output for installation %s" % (inst.name or path),
                Reason.EMPTY_OUTPUT if not det.stdout.strip() else Reason.PARSE_ERROR,
                [det.id], {"installation_path": path}))
            continue
        rec = recs[0]
        inst.name = rec.get("InstName") or inst.name
        inst.version = rec.get("Version") or inst.version
        inst.level = rec.get("Level") or inst.level
        inst.data_path = rec.get("DataPath") or inst.data_path
        if rec.get("Primary") is not None:
            inst.primary = _yes_no(rec.get("Primary"))
        inst.add_source("dspmqver")
        inst.verified = True

    return InstallationDiscovery(list(installs.values()), findings)
