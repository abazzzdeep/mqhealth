"""Explicit read-only command allowlist.

Nothing is executed unless (a) the tool name is listed here, (b) every
argument passes that tool's validator and (c) any stdin passes validation.
Anything else raises CommandNotAllowed *before* a process is created.

Phase 1 permits:
  dspmq     status/listing flags only (-m, -o <view>, -s, -x, -n)
  dspmqver  version/installation display only (-i, -a, -f N, -p N)
  runmqsc   exactly one queue manager name, with stdin made only of
            single-line DISPLAY statements (no ';' chaining, no continuations)

The tool name is a bare file name, never a path; the runner derives the
directory from a discovered installation, so a caller cannot smuggle in an
arbitrary executable.
"""

import re

from mqhealth.core.errors import CommandNotAllowed
from mqhealth.core.models import Reason

# MQ queue manager names: A-Z a-z 0-9 . / _ % , at most 48 characters.
QM_NAME_RE = re.compile(r"^[A-Za-z0-9._%/]{1,48}$")

_DSPMQ_VIEWS = frozenset(["all", "status", "installation", "default", "standby", "ha", "dr", "nativeha"])
_DSPMQ_FLAGS = frozenset(["-s", "-x", "-n"])
_DSPMQVER_FLAGS = frozenset(["-i", "-a"])
_DIGITS_RE = re.compile(r"^[0-9]{1,6}$")

# One statement per line, starting with DISPLAY/DIS followed by an object keyword.
_MQSC_STATEMENT_RE = re.compile(r"^(DISPLAY|DIS)\s+[A-Za-z]+([\s(].*)?$", re.IGNORECASE)
_PRINTABLE_RE = re.compile(r"^[\x20-\x7e]*$")
MQSC_MAX_LINES = 100
MQSC_MAX_LINE_LENGTH = 2000


def _reject(tool, why):
    raise CommandNotAllowed("%s: %s" % (tool, why))


def validate_mqsc(text):
    """Accept only a script made of single-line DISPLAY statements."""
    if text is None or not text.strip():
        raise CommandNotAllowed("runmqsc: empty MQSC input")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) > MQSC_MAX_LINES:
        raise CommandNotAllowed("runmqsc: too many MQSC lines")
    for raw in lines:
        line = raw.strip()
        if len(line) > MQSC_MAX_LINE_LENGTH or not _PRINTABLE_RE.match(line):
            raise CommandNotAllowed("runmqsc: non-printable or oversized MQSC line")
        if line.endswith("+") or line.endswith("-"):
            raise CommandNotAllowed("runmqsc: line continuation is not permitted")
        body = line[:-1] if line.endswith(";") else line
        if ";" in body:
            raise CommandNotAllowed("runmqsc: multiple statements on one line are not permitted")
        if not _MQSC_STATEMENT_RE.match(body):
            raise CommandNotAllowed("runmqsc: only DISPLAY statements are permitted (got %r)" % line[:60])


def _validate_dspmq(args, stdin_text):
    if stdin_text is not None:
        _reject("dspmq", "stdin is not permitted")
    i = 0
    while i < len(args):
        a = args[i]
        if a in _DSPMQ_FLAGS:
            i += 1
        elif a == "-m":
            if i + 1 >= len(args) or not QM_NAME_RE.match(args[i + 1]):
                _reject("dspmq", "-m requires a valid queue manager name")
            i += 2
        elif a == "-o":
            if i + 1 >= len(args) or args[i + 1] not in _DSPMQ_VIEWS:
                _reject("dspmq", "-o requires one of %s" % ", ".join(sorted(_DSPMQ_VIEWS)))
            i += 2
        else:
            _reject("dspmq", "argument not permitted: %r" % (a,))


def _validate_dspmqver(args, stdin_text):
    if stdin_text is not None:
        _reject("dspmqver", "stdin is not permitted")
    i = 0
    while i < len(args):
        a = args[i]
        if a in _DSPMQVER_FLAGS:
            i += 1
        elif a in ("-f", "-p"):
            if i + 1 >= len(args) or not _DIGITS_RE.match(args[i + 1]):
                _reject("dspmqver", "%s requires a numeric value" % a)
            i += 2
        else:
            _reject("dspmqver", "argument not permitted: %r" % (a,))


def _validate_runmqsc(args, stdin_text):
    if len(args) != 1 or not QM_NAME_RE.match(args[0]):
        _reject("runmqsc", "exactly one valid queue manager name is required, and no options")
    validate_mqsc(stdin_text)


class ToolPolicy(object):
    def __init__(self, name, validator, ok_exit_codes, exit_code_reasons=None):
        self.name = name
        self.validator = validator
        self.ok_exit_codes = frozenset(ok_exit_codes)
        self.exit_code_reasons = dict(exit_code_reasons or {})


def default_policies():
    return {
        # dspmq: 0 = completed, 5 = "queue manager running" (documented return codes).
        # 58 = inconsistent use of installations.
        "dspmq": ToolPolicy("dspmq", _validate_dspmq, (0, 5),
                            {58: Reason.INSTALLATION_MISMATCH}),
        "dspmqver": ToolPolicy("dspmqver", _validate_dspmqver, (0,)),
        "runmqsc": ToolPolicy("runmqsc", _validate_runmqsc, (0,)),
    }


class Allowlist(object):
    def __init__(self, policies=None):
        self._policies = dict(policies if policies is not None else default_policies())

    def policy_for(self, tool):
        return self._policies.get(tool)

    def check(self, tool, args, stdin_text=None):
        """Return the ToolPolicy or raise CommandNotAllowed."""
        if not isinstance(tool, str) or "/" in tool or "\\" in tool or tool in ("", ".", ".."):
            raise CommandNotAllowed("tool must be a bare command name, got %r" % (tool,))
        policy = self._policies.get(tool)
        if policy is None:
            raise CommandNotAllowed("%s: not on the read-only allowlist" % tool)
        if not isinstance(args, (list, tuple)) or not all(isinstance(a, str) for a in args):
            raise CommandNotAllowed("%s: arguments must be a list of strings" % tool)
        policy.validator(list(args), stdin_text)
        return policy
