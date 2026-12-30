"""Parser for ``runmqsc`` output, and a helper that runs DISPLAY statements safely.

Evidence base (be explicit about what is proven):
  * LIVE, seen by the developer: IBM MQ 9.4.0.17 output for a single ``DISPLAY QMSTATUS`` (header,
    indexed command echo, an AMQ8705I object block, three trailer lines) and a single
    ``DISPLAY LSSTATUS(<missing>)`` reply (AMQ8147E plus trailer, supplied inline; echo line
    without an index in that paste).
  * LIVE (2026-12-29 capture, tests/fixtures/live_mq_9.4.0.17_runmqsc_*.txt): every message id in
    MESSAGE_CLASSES, runmqsc exit codes 0/10/20, multi-command sessions (per-command isolation),
    a 50-queue listing with wrapped attribute lines, the stopped-queue-manager reply (rc=20).
  * NOT VERIFIED: the wording of plural/other trailer variants, and what an empty wildcard
    ``DISPLAY LSSTATUS(*)`` prints. Nothing here invents them; unknown shapes make the response
    incomplete or UNPARSED, which callers must treat as failure (UNKNOWN), never as success.

Completeness rule: a response is ``complete`` only if the "N MQSC command(s) read." line is
present, N equals the number of statements sent, every statement has a parsed block, and both
other trailer lines ("... syntax error." and "... processed.") are present. A truncated or cut-off
response therefore can never look complete.
"""

import re
from enum import Enum

from mqhealth.core.failures import classify_failure
from mqhealth.core.models import Reason
from mqhealth.core.runner import CommandRequest


class CommandStatus(str, Enum):
    OBJECTS = "OBJECTS"                          # at least one object/informational block with attributes
    NO_MATCH = "NO_MATCH"                        # an empty result (e.g. no channel status found)
    NOT_FOUND = "NOT_FOUND"                      # a named object does not exist
    SYNTAX_ERROR = "SYNTAX_ERROR"                # MQSC syntax error
    QMGR_NOT_AVAILABLE = "QMGR_NOT_AVAILABLE"
    ERROR = "ERROR"                              # another E/S message
    UNPARSED = "UNPARSED"                        # block with no recognisable content: never success


# message id -> status. Provenance: LIVE, verified against real MQ 9.4.0.17 captures
# (m0_capture.txt, 2026-12-29): AMQ8147E, AMQ8420I, AMQ8405I+AMQ8426I, AMQ8146E.
MESSAGE_CLASSES = {
    "AMQ8147E": CommandStatus.NOT_FOUND,
    "AMQ8420I": CommandStatus.NO_MATCH,
    "AMQ8405I": CommandStatus.SYNTAX_ERROR,
    "AMQ8426I": CommandStatus.SYNTAX_ERROR,
    "AMQ8146E": CommandStatus.QMGR_NOT_AVAILABLE,
}

_HEADER_RE = re.compile(r"^Starting MQSC for queue manager (\S+?)\.?$")
_ECHO_RE = re.compile(r"^\s*(\d+)\s*:\s+(\S.*?)\s*$")
_MSG_RE = re.compile(r"^(AMQ\d{4,5}([A-Z])):\s*(.*)$")
_READ_RE = re.compile(r"^(One|No|\d+) MQSC commands? read\.$")
_SYNTAX_RE = re.compile(r"syntax error\.$")
_PROCESSED_RE = re.compile(r"processed\.$")
_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


class MqscMessage(object):
    def __init__(self, msg_id, severity, text):
        self.id = msg_id
        self.severity = severity
        self.text = text
        self.attributes = {}
        self.duplicate_keys = []
        self.unparsed_fragments = []


class MqscCommandResult(object):
    def __init__(self, index, command_text):
        self.index = index
        self.command_text = command_text
        self.messages = []
        self.status = CommandStatus.UNPARSED

    @property
    def objects(self):
        return [m.attributes for m in self.messages if m.attributes]

    @property
    def message_ids(self):
        return [m.id for m in self.messages]


class MqscResponse(object):
    def __init__(self):
        self.queue_manager = None
        self.commands = []
        self.commands_read = None
        self.trailer = {"read": None, "syntax": None, "processed": None}
        self.complete = False
        self.problems = []


def tokenize_attributes(line):
    """Parse ``KEY(value)`` tokens; handles empty values, quotes and nested parentheses.

    Returns (list of (KEY, value), leftover_fragments).
    """
    pairs, leftovers = [], []
    i, n = 0, len(line)
    while i < n:
        if line[i].isspace():
            i += 1
            continue
        m = _KEY_RE.match(line, i)
        if not m or m.end() >= n or line[m.end()] != "(":
            j = i
            while j < n and not line[j].isspace():
                j += 1
            leftovers.append(line[i:j])
            i = j
            continue
        key, j, depth, in_quote = m.group(0).upper(), m.end() + 1, 1, False
        start = j
        while j < n and depth:
            c = line[j]
            if in_quote:
                if c == "'":
                    if j + 1 < n and line[j + 1] == "'":
                        j += 1          # doubled quote inside a string
                    else:
                        in_quote = False
            elif c == "'":
                in_quote = True
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            j += 1
        if depth:                        # unbalanced: keep the rest as a fragment, never guess
            leftovers.append(line[m.start():])
            break
        pairs.append((key, line[start:j - 1]))
        i = j
    return pairs, leftovers


def _count(word):
    return 1 if word == "One" else (0 if word == "No" else int(word))


def _classify(cmd):
    statuses = [MESSAGE_CLASSES[i] for i in cmd.message_ids if i in MESSAGE_CLASSES]
    for pref in (CommandStatus.QMGR_NOT_AVAILABLE, CommandStatus.SYNTAX_ERROR, CommandStatus.NOT_FOUND):
        if pref in statuses:
            return pref
    if any(m.severity in ("E", "S") for m in cmd.messages):
        return CommandStatus.ERROR
    if CommandStatus.NO_MATCH in statuses:
        return CommandStatus.NO_MATCH
    if any(m.attributes for m in cmd.messages):
        return CommandStatus.OBJECTS
    return CommandStatus.UNPARSED


def parse_runmqsc_output(text, commands_sent):
    resp = MqscResponse()
    sent = [c.strip().rstrip(";").strip() for c in commands_sent if c and c.strip()]
    lines = [ln.rstrip() for ln in (text or "").splitlines()]

    # trailer: scan upward from the end for the three summary lines
    body_end = len(lines)
    for idx in range(len(lines) - 1, -1, -1):
        ln = lines[idx].strip()
        if not ln:
            continue
        if _READ_RE.match(ln):
            resp.trailer["read"] = ln
            resp.commands_read = _count(_READ_RE.match(ln).group(1))
            body_end = idx
            break
    if resp.trailer["read"] is not None:
        for ln in lines[body_end + 1:]:
            ln = ln.strip()
            if _SYNTAX_RE.search(ln):
                resp.trailer["syntax"] = ln
            elif _PROCESSED_RE.search(ln):
                resp.trailer["processed"] = ln
    else:
        resp.problems.append("no 'MQSC command(s) read' line found")

    body = lines[:body_end]
    start = 0
    for idx, ln in enumerate(body):
        m = _HEADER_RE.match(ln.strip())
        if m:
            resp.queue_manager = m.group(1)
            start = idx + 1
            break
    body = body[start:]

    # split into per-command blocks (each command parsed on its own)
    blocks, current = [], None
    sent_lower = [c.lower() for c in sent]
    for ln in body:
        m = _ECHO_RE.match(ln)
        if m and not _MSG_RE.match(ln.strip()):
            current = MqscCommandResult(int(m.group(1)), m.group(2))
            blocks.append(current)
            continue
        if not ln.strip():
            continue
        if current is None and ln.strip().lower() in sent_lower:
            # echo line without an index (seen once, in the inline listener paste)
            current = MqscCommandResult(None, ln.strip())
            blocks.append(current)
            continue
        if current is None:
            if len(sent) == 1:
                current = MqscCommandResult(None, sent[0])
                blocks.append(current)
            else:
                resp.problems.append("output before the first command echo: %r" % ln.strip()[:60])
                continue
        mm = _MSG_RE.match(ln.strip())
        if mm:
            current.messages.append(MqscMessage(mm.group(1), mm.group(2), mm.group(3)))
        elif current.messages:
            pairs, left = tokenize_attributes(ln)
            msg = current.messages[-1]
            for k, v in pairs:
                if k in msg.attributes:
                    msg.duplicate_keys.append(k)
                msg.attributes[k] = v
            msg.unparsed_fragments.extend(left)
        else:
            resp.problems.append("attribute text without a message id: %r" % ln.strip()[:60])
    for b in blocks:
        b.status = _classify(b)
    resp.commands = blocks

    resp.complete = bool(
        resp.trailer["read"] and resp.trailer["syntax"] and resp.trailer["processed"]
        and resp.commands_read == len(sent) == len(blocks)
        and all(b.messages for b in blocks))
    if not resp.complete and not resp.problems:
        resp.problems.append("response incomplete: trailer or command count does not match")
    return resp


class MqscExecution(object):
    """Outcome of execute_mqsc: either a complete response or a classified failure."""

    def __init__(self, result, response, failure):
        self.result = result
        self.response = response
        self.failure = failure   # None or (Reason, detail)


def execute_mqsc(runner, allowlist, qm, statements, purpose, timeout_s=None, max_output_bytes=None):
    """Run DISPLAY statements in one runmqsc session and parse each command separately.

    A statement that fails inside MQ (not found, syntax error) is reported per command and does not
    fail the session. A failed run, truncated output or an incomplete response is a failure.
    """
    res = runner.run(CommandRequest(
        "runmqsc", [qm.name], installation_path=qm.inst_path,
        stdin_text="\n".join(statements) + "\n", timeout_s=timeout_s, purpose=purpose,
        qmgr=qm.name, max_output_bytes=max_output_bytes))
    if not res.ok:
        return MqscExecution(res, None, classify_failure(res, allowlist))
    resp = parse_runmqsc_output(res.stdout, statements)
    if not resp.complete:
        return MqscExecution(res, resp, (Reason.INCOMPLETE_OUTPUT, "; ".join(resp.problems)))
    return MqscExecution(res, resp, None)
