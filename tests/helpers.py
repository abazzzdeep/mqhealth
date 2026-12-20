"""Test helpers: build fake IBM MQ installations out of small executable scripts.

Each fake tool reads ``behaviours.json`` next to it and replies with canned
stdout/stderr/exit code (optionally sleeping). Real subprocesses are used, so
the runner's timeout, process-group and permission handling are exercised
without any IBM MQ software. These fixtures follow IBM's documented output
formats; they were NOT captured from a live queue manager.
"""

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

from mqhealth.core.allowlist import Allowlist
from mqhealth.core.audit import AuditLog
from mqhealth.core.config import load_config
from mqhealth.core.runner import CommandRunner

TOOL_TEMPLATE = """#!%(python)s
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
tool = os.path.basename(sys.argv[0])
with open(os.path.join(here, "calls.log"), "a") as fh:
    fh.write(json.dumps([tool] + sys.argv[1:]) + "\\n")
with open(os.path.join(here, "behaviours.json")) as fh:
    table = json.load(fh)
key = " ".join([tool] + sys.argv[1:])
b = table.get(key) or table.get(tool + " *") or {}
if b.get("read_stdin"):
    with open(os.path.join(here, "stdin.log"), "a") as fh:
        fh.write(sys.stdin.read())
if b.get("sleep"):
    time.sleep(b["sleep"])
sys.stdout.write(b.get("stdout", ""))
sys.stderr.write(b.get("stderr", ""))
sys.exit(b.get("exit", 0))
"""


def dspmq_line(qm, status, inst_name, inst_path, version="9.4.0.0", default="no", standby="Not permitted"):
    return ("QMNAME(%s)    STATUS(%s) DEFAULT(%s) STANDBY(%s) INSTNAME(%s) INSTPATH(%s) INSTVER(%s)\n"
            % (qm, status, default, standby, inst_name, inst_path, version))


def dspmqver_text(inst_name, inst_path, version="9.4.0.0", primary="No", data_path="/var/mqm"):
    return ("Name:        IBM MQ\nVersion:     %s\nLevel:       p940-L000000\nBuildType:   IKAP - (Production)\n"
            "Platform:    IBM MQ for Linux (x86-64 platform)\nMode:        64-bit\nO/S:         Linux 5.14\n"
            "InstName:    %s\nInstDesc:\nPrimary:     %s\nInstPath:    %s\nDataPath:    %s\nMaxCmdLevel: 940\n"
            % (version, inst_name, primary, inst_path, data_path))


class FakeMQ(object):
    """A temp directory tree holding fake installations."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="fakemq_")

    def cleanup(self):
        # restore permissions so rmtree can remove everything
        for dirpath, _dirs, files in os.walk(self.root):
            for f in files:
                try:
                    os.chmod(os.path.join(dirpath, f), 0o700)
                except OSError:
                    pass
        shutil.rmtree(self.root, ignore_errors=True)

    def installation(self, name, behaviours, tools=("dspmq", "dspmqver", "runmqsc")):
        path = os.path.join(self.root, name)
        bindir = os.path.join(path, "bin")
        os.makedirs(bindir, exist_ok=True)
        with open(os.path.join(bindir, "behaviours.json"), "w") as fh:
            json.dump(behaviours, fh)
        for t in tools:
            p = os.path.join(bindir, t)
            with open(p, "w") as fh:
                fh.write(TOOL_TEMPLATE % {"python": sys.executable})
            os.chmod(p, 0o755)
        return path

    def calls(self, inst_path):
        p = os.path.join(inst_path, "bin", "calls.log")
        if not os.path.exists(p):
            return []
        with open(p) as fh:
            return [json.loads(line) for line in fh if line.strip()]


def standard_install(fake, qms, name="Installation1", version="9.4.0.0", extra=None, data_path="/var/mqm"):
    """One installation hosting the given {qm_name: status}. Returns (path, behaviours)."""
    path = os.path.join(fake.root, name)
    b = {}
    listing = "".join(dspmq_line(q, s, name, path, version) for q, s in qms.items())
    b["dspmq -o all"] = {"stdout": listing}
    for q, s in qms.items():
        b["dspmq -m %s -o all" % q] = {"stdout": dspmq_line(q, s, name, path, version)}
    ver = dspmqver_text(name, path, version, data_path=data_path)
    b["dspmqver -i"] = {"stdout": ver}
    b["dspmqver"] = {"stdout": ver}
    b["runmqsc *"] = {"stdout": "AMQ8408I: Display Queue Manager Status details.\n   QMNAME(X)   STATUS(RUNNING)\n",
                      "read_stdin": True}
    if extra:
        b.update(extra)
    fake.installation(name, b)
    return path, b


def make_config(tmp_dir=None, bootstrap=None, overrides=None, extra=None):
    """Build a Config from a dict, pointing bootstrap lookups only at the fake MQ."""
    raw = {"mq": {"bootstrap_paths": bootstrap or [], "use_path_lookup": False,
                  "use_env_installation_path": False}}
    if tmp_dir:
        raw["output"] = {"snapshot_dir": os.path.join(tmp_dir, "snap")}
        raw["logging"] = {"console": False}
    if overrides:
        for k, v in overrides.items():
            raw.setdefault(k, {})
            raw[k].update(v) if isinstance(v, dict) else raw.__setitem__(k, v)
    if extra:
        raw.update(extra)
    path = os.path.join(tmp_dir or tempfile.mkdtemp(), "cfg.json")
    with open(path, "w") as fh:
        json.dump(raw, fh)
    return load_config(path, {})


def make_runner(config, run_id="testrun", environ=None):
    allowlist = Allowlist()
    audit = AuditLog(run_id, config.audit.file, config.audit.store_output)
    return CommandRunner(config.runner, config.mq, allowlist, audit, environ or {}), allowlist, audit


class FakeMQTestCase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMQ()
        self.tmp = tempfile.mkdtemp(prefix="mqh_tmp_")
        self.addCleanup(self.fake.cleanup)
        self.addCleanup(shutil.rmtree, self.tmp, True)
