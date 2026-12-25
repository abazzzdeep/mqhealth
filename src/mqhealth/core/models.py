"""Shared data types: result statuses, failure reasons, findings, facts."""

from enum import Enum


class Status(str, Enum):
    OK = "OK"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"  # the check could not be completed - never "fine"
    INFO = "INFO"        # informational, no action implied


class Reason(str, Enum):
    TIMEOUT = "TIMEOUT"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    COMMAND_FAILED = "COMMAND_FAILED"
    PARSE_ERROR = "PARSE_ERROR"
    EMPTY_OUTPUT = "EMPTY_OUTPUT"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_SUPPORTED = "NOT_SUPPORTED"
    NOT_ACTIVE_HERE = "NOT_ACTIVE_HERE"
    MQ_NOT_FOUND = "MQ_NOT_FOUND"
    INSTALLATION_MISMATCH = "INSTALLATION_MISMATCH"
    STATUS_NOT_AVAILABLE = "STATUS_NOT_AVAILABLE"
    UNEXPECTED_VALUE = "UNEXPECTED_VALUE"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    # --- added in 0.2.0.dev0 (M0) ---
    OUTPUT_TRUNCATED = "OUTPUT_TRUNCATED"        # command output exceeded the configured cap
    INCOMPLETE_OUTPUT = "INCOMPLETE_OUTPUT"      # MQSC completion trailer missing or count mismatch
    MQSC_ERROR = "MQSC_ERROR"                    # MQ rejected the command (message id kept)
    QMGR_NOT_AVAILABLE = "QMGR_NOT_AVAILABLE"    # e.g. runmqsc against a stopped queue manager
    STATE_UNAVAILABLE = "STATE_UNAVAILABLE"      # state missing-after-init, corrupt or unreadable


_WORST_FIRST = [Status.CRITICAL, Status.UNKNOWN, Status.WARNING, Status.OK, Status.INFO]


def worst_status(statuses):
    present = set(statuses)
    for s in _WORST_FIRST:
        if s in present:
            return s
    return None


def exit_code_for(statuses):
    """Nagios-style: CRITICAL=2, UNKNOWN=3, WARNING=1, otherwise 0."""
    present = set(statuses)
    if Status.CRITICAL in present:
        return 2
    if Status.UNKNOWN in present:
        return 3
    if Status.WARNING in present:
        return 1
    return 0


def _val(x):
    return x.value if isinstance(x, Enum) else x


class Finding(object):
    """A judgement about one object, with the evidence (command ids) behind it."""

    def __init__(self, check, obj, status, message, reason=None,
                 observed=None, expected=None, evidence=None):
        self.check = check
        self.object = obj
        self.status = status
        self.message = message
        self.reason = reason
        self.observed = observed or {}
        self.expected = expected or {}
        self.evidence = list(evidence or [])

    def to_dict(self):
        return {
            "check": self.check,
            "object": self.object,
            "status": _val(self.status),
            "reason": _val(self.reason),
            "message": self.message,
            "observed": self.observed,
            "expected": self.expected,
            "evidence": self.evidence,
        }


class Installation(object):
    def __init__(self, name=None, path=None, version=None, primary=None,
                 data_path=None, level=None, sources=None, verified=False):
        self.name = name
        self.path = path
        self.version = version
        self.primary = primary
        self.data_path = data_path
        self.level = level
        self.sources = list(sources or [])
        self.verified = verified  # True once an MQ utility from this path ran successfully

    def add_source(self, source):
        if source not in self.sources:
            self.sources.append(source)

    def to_dict(self):
        return {
            "name": self.name,
            "path": self.path,
            "version": self.version,
            "level": self.level,
            "primary": self.primary,
            "data_path": self.data_path,
            "sources": self.sources,
            "verified": self.verified,
        }


class QueueManagerRef(object):
    """A queue manager as listed by dspmq (listing-time status is NOT authoritative)."""

    def __init__(self, name, listed_status=None, default=None, standby=None,
                 inst_name=None, inst_path=None, inst_version=None):
        self.name = name
        self.listed_status = listed_status
        self.default = default
        self.standby = standby
        self.inst_name = inst_name
        self.inst_path = inst_path
        self.inst_version = inst_version


class QmgrStateFact(object):
    """What was observed (or why nothing could be observed) for one queue manager."""

    def __init__(self, name, collected, state=None, default=None, standby=None,
                 inst_name=None, inst_path=None, inst_version=None,
                 failure_reason=None, failure_detail=None, command_id=None):
        self.name = name
        self.collected = collected
        self.state = state
        self.default = default
        self.standby = standby
        self.inst_name = inst_name
        self.inst_path = inst_path
        self.inst_version = inst_version
        self.failure_reason = failure_reason
        self.failure_detail = failure_detail
        self.command_id = command_id

    def to_dict(self):
        return {
            "collected": self.collected,
            "state": self.state,
            "default": self.default,
            "standby": self.standby,
            "failure_reason": _val(self.failure_reason),
            "failure_detail": self.failure_detail,
            "command_id": self.command_id,
        }
