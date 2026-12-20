"""Combine installation and queue manager discovery into one result."""

import os

from mqhealth.core.models import Finding, Installation, Status
from mqhealth.discovery.installations import discover_installations
from mqhealth.discovery.queue_managers import CHECK_ID as QM_CHECK, discover_queue_managers


class Environment(object):
    def __init__(self, installations, queue_managers, excluded, findings, discovered_total):
        self.installations = installations
        self.queue_managers = queue_managers
        self.excluded = excluded
        self.findings = findings
        self.discovered_total = discovered_total


def _merge_from_queue_managers(installations, queue_managers):
    by_path = {i.path: i for i in installations}
    for qm in queue_managers:
        path = qm.inst_path
        if not path or not os.path.isabs(path):
            continue
        inst = by_path.get(path)
        if inst is None:
            inst = Installation(name=qm.inst_name, path=path, version=qm.inst_version,
                                sources=["dspmq -o all"])
            by_path[path] = inst
            installations.append(inst)
        else:
            inst.add_source("dspmq -o all")
            if not inst.name:
                inst.name = qm.inst_name


def discover_environment(runner, config, allowlist=None):
    inst_res = discover_installations(runner, allowlist)
    qm_res = discover_queue_managers(runner, inst_res.installations, config.discovery, allowlist)
    installations = list(inst_res.installations)
    _merge_from_queue_managers(installations, qm_res.queue_managers)
    findings = list(inst_res.findings) + list(qm_res.findings)

    discovered_total = len(qm_res.queue_managers) + len(qm_res.excluded)
    listing_failed = any(f.check == QM_CHECK and f.status == Status.UNKNOWN and f.object == "host"
                         for f in qm_res.findings)
    if not qm_res.queue_managers and not listing_failed:
        if discovered_total == 0:
            msg = "no queue managers were discovered on this host"
        else:
            msg = "all %d discovered queue manager(s) are excluded by configuration" % discovered_total
        # Zero queue managers is a fact, not a success: surface it.
        findings.append(Finding(QM_CHECK, "host", Status.WARNING, msg,
                                observed={"discovered": discovered_total}))
    return Environment(installations, qm_res.queue_managers, qm_res.excluded, findings, discovered_total)
