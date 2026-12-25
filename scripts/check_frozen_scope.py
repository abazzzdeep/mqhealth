#!/usr/bin/env python3
"""Fail if any Phase 1 (v0.1.0) file changed outside the approved-change list.

Usage (from the project root):  python3 scripts/check_frozen_scope.py
Compares current SHA-256 hashes with docs/PHASE1_MANIFEST.sha256 (the immutable v0.1.0 baseline)
and checks every changed or deleted file against docs/M0_APPROVED_CHANGES.txt.
Exit code 0 = within scope, 1 = violation.
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_lines(path):
    with open(path) as fh:
        return [ln.rstrip("\n") for ln in fh if ln.strip() and not ln.startswith("#")]


def main():
    baseline = {}
    for line in read_lines(os.path.join(ROOT, "docs", "PHASE1_MANIFEST.sha256")):
        digest, name = line.split(None, 1)
        baseline[name.strip().lstrip("*")] = digest
    approved = set(read_lines(os.path.join(ROOT, "docs", "M0_APPROVED_CHANGES.txt")))
    changed, deleted, violations = [], [], []
    for name, digest in sorted(baseline.items()):
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            deleted.append(name)
        elif sha256(path) != digest:
            changed.append(name)
    for name in changed + deleted:
        if name not in approved:
            violations.append(name)
    print("baseline files: %d | changed: %d | deleted: %d" % (len(baseline), len(changed), len(deleted)))
    for n in changed:
        print("  changed (%s): %s" % ("approved" if n in approved else "NOT APPROVED", n))
    for n in deleted:
        print("  deleted (%s): %s" % ("approved" if n in approved else "NOT APPROVED", n))
    unchanged_approved = sorted(approved - set(changed) - set(deleted))
    if unchanged_approved:
        print("approved but not (yet) changed: %d" % len(unchanged_approved))
    if violations:
        print("SCOPE VIOLATION: %d file(s) outside the approved list" % len(violations))
        return 1
    print("scope OK: only approved files differ from the v0.1.0 baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
