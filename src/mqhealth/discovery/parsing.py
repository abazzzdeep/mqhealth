"""Parsers for MQ utility output. Pure functions, no I/O.

dspmq prints KEY(VALUE) pairs, e.g.
    QMNAME(QM1)  STATUS(Running) DEFAULT(yes) INSTNAME(Installation1) ...
dspmqver prints "Key:   value" lines.

Parsers are tolerant of extra keys and spacing, and strict about what the
caller depends on: a line without a recognisable record is reported as
unparsed instead of being guessed at.
"""

import re

_KV_RE = re.compile(r"([A-Za-z][A-Za-z0-9_]*)\(([^)]*)\)")
_COLON_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 /]*?)\s*:\s*(.*?)\s*$")


def parse_keyed_line(line):
    """Return {KEY: value} for every KEY(value) pair on the line (keys upper-cased)."""
    return {m.group(1).upper(): m.group(2).strip() for m in _KV_RE.finditer(line)}


def parse_dspmq_output(text):
    """Return (records, unparsed_lines). A record is a dict containing QMNAME."""
    records, unparsed = [], []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        pairs = parse_keyed_line(line)
        if "QMNAME" in pairs and pairs["QMNAME"]:
            records.append(pairs)
        else:
            unparsed.append(line.strip())
    return records, unparsed


def parse_dspmqver_output(text):
    """Return a list of {Key: value} records.

    A new record starts at a repeated "Name" key or after a blank line that
    follows content, so both single-installation output and the multi-block
    output of ``dspmqver -i`` are handled.
    """
    records, current = [], {}
    for line in (text or "").splitlines():
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        m = _COLON_RE.match(line)
        if not m:
            continue
        key, value = m.group(1), m.group(2)
        if key == "Name" and "Name" in current:
            records.append(current)
            current = {}
        current[key] = value
    if current:
        records.append(current)
    return records
