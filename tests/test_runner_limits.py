"""M0 runner tests: bounded output, caps, failure mapping, rc handling. UNIT (real subprocesses)."""
import os
import sys
import tempfile
import time
import unittest

from mqhealth.core.failures import classify_failure
from mqhealth.core.models import Reason
from mqhealth.core.runner import CommandRequest, Outcome

from tests.helpers import FakeMQTestCase, make_config, make_runner


def write_tool(inst_dir, name, body):
    bindir = os.path.join(inst_dir, "bin")
    os.makedirs(bindir, exist_ok=True)
    p = os.path.join(bindir, name)
    with open(p, "w") as fh:
        fh.write("#!%s\n%s\n" % (sys.executable, body))
    os.chmod(p, 0o755)
    return p


class OutputLimitTests(FakeMQTestCase):
    def setUp(self):
        FakeMQTestCase.setUp(self)
        self.inst = os.path.join(self.fake.root, "I")

    def runner(self, extra=None):
        cfg = make_config(self.tmp, bootstrap=[self.inst], extra=extra)
        return make_runner(cfg)

    def test_runaway_producer_is_killed_at_the_cap_with_bounded_memory(self):
        write_tool(self.inst, "dspmq", "import sys\nwhile True:\n    sys.stdout.write('x' * 65536)\n    sys.stdout.flush()")
        r, a, au = self.runner({"runner": {"max_output_bytes": 4096, "default_timeout_s": 20}})
        t0 = time.time()
        res = r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=self.inst))
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(res.outcome, Outcome.OUTPUT_TRUNCATED)
        self.assertFalse(res.ok)
        self.assertTrue(res.truncated)
        self.assertEqual(len(res.stdout), 4096)
        reason, _ = classify_failure(res, a)
        self.assertEqual(reason, Reason.OUTPUT_TRUNCATED)
        self.assertEqual(au.records[0]["outcome"], "OUTPUT_TRUNCATED")
        self.assertTrue(au.records[0]["truncated"])

    def test_stderr_flood_is_also_capped(self):
        write_tool(self.inst, "dspmq", "import sys\nwhile True:\n    sys.stderr.write('e' * 65536)\n    sys.stderr.flush()")
        r, _a, _ = self.runner({"runner": {"max_output_bytes": 1000, "default_timeout_s": 20}})
        res = r.run(CommandRequest("dspmq", [], installation_path=self.inst))
        self.assertEqual(res.outcome, Outcome.OUTPUT_TRUNCATED)
        self.assertEqual(len(res.stderr), 1000)

    def test_output_exactly_at_the_cap_is_not_truncated(self):
        write_tool(self.inst, "dspmq", "import sys\nsys.stdout.write('y' * 1000)")
        r, _a, _ = self.runner({"runner": {"max_output_bytes": 1000}})
        res = r.run(CommandRequest("dspmq", [], installation_path=self.inst))
        self.assertTrue(res.ok)
        self.assertFalse(res.truncated)
        self.assertEqual(len(res.stdout), 1000)

    def test_cap_resolution_request_over_tool_over_default(self):
        write_tool(self.inst, "dspmq", "import sys\nsys.stdout.write('z' * 3000)")
        r, _a, _ = self.runner({"runner": {"max_output_bytes": 10000,
                                           "max_output_bytes_by_tool": {"dspmq": 2000}}})
        self.assertEqual(r.run(CommandRequest("dspmq", [], installation_path=self.inst)).outcome,
                         Outcome.OUTPUT_TRUNCATED)                      # per-tool cap 2000 < 3000
        ok = r.run(CommandRequest("dspmq", [], installation_path=self.inst, max_output_bytes=5000))
        self.assertTrue(ok.ok)                                          # request override wins
        r2, _a2, _ = self.runner({"runner": {"max_output_bytes": 10000}})
        self.assertTrue(r2.run(CommandRequest("dspmq", [], installation_path=self.inst)).ok)

    def test_large_stdin_is_delivered_while_output_is_read(self):
        write_tool(self.inst, "runmqsc", "import sys\nd = sys.stdin.read()\nsys.stdout.write(str(len(d)))")
        r, _a, _ = self.runner()
        stmts = "\n".join("DISPLAY QLOCAL(Q%03d) CURDEPTH" % i for i in range(90)) + "\n"
        res = r.run(CommandRequest("runmqsc", ["QM1"], installation_path=self.inst, stdin_text=stmts))
        self.assertTrue(res.ok)
        self.assertEqual(int(res.stdout), len(stmts))

    def test_timeout_still_kills_a_silent_process(self):
        write_tool(self.inst, "dspmq", "import time\ntime.sleep(60)")
        r, _a, _ = self.runner()
        t0 = time.time()
        res = r.run(CommandRequest("dspmq", [], installation_path=self.inst, timeout_s=0.5))
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(res.outcome, Outcome.TIMEOUT)

    def test_process_that_exits_after_closing_output_early_is_handled(self):
        write_tool(self.inst, "dspmq", "import os, sys, time\nsys.stdout.write('a')\nsys.stdout.flush()\nos.close(1)\nos.close(2)\ntime.sleep(60)")
        r, _a, _ = self.runner({"runner": {"default_timeout_s": 1}})
        res = r.run(CommandRequest("dspmq", [], installation_path=self.inst))
        self.assertEqual(res.outcome, Outcome.TIMEOUT)          # output closed but process never exits

    def test_real_df_runs_through_the_allowlist(self):
        cfg = make_config(self.tmp, extra={"mq": {"bootstrap_paths": ["/usr"], "use_path_lookup": False,
                                                    "use_env_installation_path": False}})
        r, _a, _ = make_runner(cfg)
        res = r.run(CommandRequest("df", ["-P", "-k", self.tmp]))
        self.assertTrue(res.ok, res.stderr)
        self.assertIn("Filesystem", res.stdout)


class RunmqscExitCodeTests(FakeMQTestCase):
    """rc 10 (some MQSC command failed) is parsed per command; other codes are failures."""

    def run_rc(self, rc, stdout="", stderr=""):
        path = self.fake.installation("I", {"runmqsc *": {"exit": rc, "stdout": stdout, "stderr": stderr,
                                                          "read_stdin": True}})
        r, a, _ = make_runner(make_config(self.tmp, bootstrap=[path]))
        return r.run(CommandRequest("runmqsc", ["QM1"], installation_path=path, stdin_text="DISPLAY QMSTATUS\n")), a

    def test_rc_10_is_not_a_runner_failure(self):
        res, _a = self.run_rc(10, "AMQ8147E: x\n")
        self.assertTrue(res.ok)

    def test_rc_20_with_amq8146e_maps_to_qmgr_not_available(self):
        # SYNTHETIC text: the message id and rc are user-reported; the sentence is invented for this test.
        res, a = self.run_rc(20, stderr="AMQ8146E: queue manager not available\n")
        self.assertEqual(res.outcome, Outcome.NONZERO_EXIT)
        self.assertEqual(classify_failure(res, a)[0], Reason.QMGR_NOT_AVAILABLE)

    def test_rc_20_without_that_id_is_a_generic_failure(self):
        res, a = self.run_rc(20, stderr="something else\n")
        self.assertEqual(classify_failure(res, a)[0], Reason.COMMAND_FAILED)


if __name__ == "__main__":
    unittest.main()
