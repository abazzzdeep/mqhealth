"""Turn a failed CommandResult into a (Reason, detail) pair."""

import re

from mqhealth.core.models import Reason
from mqhealth.core.runner import Outcome

# Heuristic markers of an authorisation problem in MQ/OS output.
_PERMISSION_RE = re.compile(
    r"permission denied|not authori[sz]ed|amq7077|amq8135|amq7017|access denied", re.IGNORECASE)


def _first_line(text, limit=200):
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ""


def classify_failure(result, allowlist=None):
    """Map a non-OK CommandResult to (Reason, short human detail)."""
    out = result.outcome
    if out == Outcome.TIMEOUT:
        return Reason.TIMEOUT, "command timed out after %.1fs" % (result.timeout_s or 0)
    if out == Outcome.PERMISSION_DENIED:
        return Reason.PERMISSION_DENIED, result.detail or "permission denied"
    if out == Outcome.NOT_FOUND:
        return Reason.MQ_NOT_FOUND, result.detail or "executable not found"
    if out == Outcome.OS_ERROR:
        return Reason.COMMAND_FAILED, result.detail or "operating system error"
    # NONZERO_EXIT
    policy = allowlist.policy_for(result.tool) if allowlist is not None else None
    if policy and result.exit_code in policy.exit_code_reasons:
        reason = policy.exit_code_reasons[result.exit_code]
        return reason, "%s exited %s" % (result.tool, result.exit_code)
    text = (result.stderr or "") + "\n" + (result.stdout or "")
    detail = "%s exited %s" % (result.tool, result.exit_code)
    snippet = _first_line(result.stderr) or _first_line(result.stdout)
    if snippet:
        detail += ": " + snippet
    if _PERMISSION_RE.search(text):
        return Reason.PERMISSION_DENIED, detail
    return Reason.COMMAND_FAILED, detail
