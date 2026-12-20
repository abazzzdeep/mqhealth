"""Turn a queue manager state fact into a Finding.

Default policy (expected_state = "running"):
  Running                               OK
  Running as standby / Running elsewhere INFO   (HA placement; the active
                                                 instance is NOT verified from
                                                 this host)
  Starting / Quiescing / Ending ...     WARNING (transitional)
  Ended normally/immediately/pre-emptively  CRITICAL (down, though deliberate)
  Ended unexpectedly                    CRITICAL (always, in every mode)
  Status not available                  UNKNOWN
  anything else                         UNKNOWN (UNEXPECTED_VALUE, raw value kept)

expected_state "stopped" makes Ended* OK and Running a WARNING;
"any" reports known non-crash states as INFO.
Per-state overrides come from checks.qmgr_state.severity.
"""

from mqhealth.core.models import Finding, Reason, Status

CHECK_ID = "qmgr.state"


def _norm(text):
    return " ".join(text.lower().replace("pre-emptively", "preemptively").split())


RUNNING = _norm("Running")
STANDBY_STATES = frozenset([_norm("Running as standby"), _norm("Running elsewhere")])
TRANSITIONAL = frozenset(_norm(s) for s in (
    "Starting", "Quiescing", "Ending immediately", "Ending pre-emptively"))
ENDED_DELIBERATE = frozenset(_norm(s) for s in (
    "Ended normally", "Ended immediately", "Ended pre-emptively"))
ENDED_UNEXPECTED = _norm("Ended unexpectedly")
NOT_AVAILABLE = _norm("Status not available")


def evaluate_qmgr_state(fact, config):
    """Return a Finding. Never raises for a bad fact; a bad fact is UNKNOWN."""
    ev = [fact.command_id] if fact.command_id else []
    if not fact.collected:
        return Finding(CHECK_ID, fact.name, Status.UNKNOWN,
                       "state could not be determined: %s" % (fact.failure_detail or "unknown failure"),
                       reason=fact.failure_reason or Reason.INTERNAL_ERROR, evidence=ev)

    expected = config.expected_state_for(fact.name)
    key = _norm(fact.state)
    observed = {"state": fact.state, "standby": fact.standby, "default": fact.default}
    exp = {"state": expected}

    def finding(status, message, reason=None):
        return Finding(CHECK_ID, fact.name, status, message, reason=reason,
                       observed=observed, expected=exp, evidence=ev)

    override = config.qmgr_state_severity.get(key)
    if override:
        return finding(Status(override), "state is '%s' (severity set by configuration)" % fact.state)

    if key == NOT_AVAILABLE:
        return finding(Status.UNKNOWN, "queue manager reports 'Status not available'",
                       Reason.STATUS_NOT_AVAILABLE)
    if key == ENDED_UNEXPECTED:
        return finding(Status.CRITICAL,
                       "queue manager ended unexpectedly (not a controlled shutdown)")
    if key in STANDBY_STATES:
        return finding(Status.INFO,
                       "'%s': not the active instance on this host; the active instance "
                       "is not verified from here" % fact.state, Reason.NOT_ACTIVE_HERE)
    if key in TRANSITIONAL:
        return finding(Status.WARNING, "queue manager is in a transitional state: '%s'" % fact.state)
    if key == RUNNING:
        if expected == "stopped":
            return finding(Status.WARNING, "queue manager is running but is expected to be stopped")
        return finding(Status.OK if expected == "running" else Status.INFO, "queue manager is running")
    if key in ENDED_DELIBERATE:
        if expected == "stopped":
            return finding(Status.OK, "queue manager is stopped, as expected ('%s')" % fact.state)
        if expected == "any":
            return finding(Status.INFO, "queue manager is stopped ('%s')" % fact.state)
        return finding(Status.CRITICAL, "queue manager is not running ('%s')" % fact.state)

    return finding(Status.UNKNOWN, "unrecognised queue manager state %r" % fact.state,
                   Reason.UNEXPECTED_VALUE)
