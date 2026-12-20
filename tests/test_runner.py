import os
import time
import unittest

from mqhealth.core.audit import AuditLog
from mqhealth.core.errors import CommandNotAllowed
from mqhealth.core.runner import CommandRequest, Outcome

from tests.helpers import FakeMQTestCase, make_config, make_runner


class RunnerTests(FakeMQTestCase):
    def runner_for(self, behaviours, tools=("dspmq", "dspmqver", "runmqsc"), extra_cfg=None):
        path = self.fake.installation("Inst1", behaviours, tools)
        cfg = make_config(self.tmp, bootstrap=[path], extra=extra_cfg)
        r, a, au = make_runner(cfg)
        return path, r, a, au

    def test_success_and_audit_record(self):
        path, r, _a, au = self.runner_for({"dspmq -o all": {"stdout": "hello\n"}})
        res = r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=path, purpose="t"))
        self.assertTrue(res.ok)
        self.assertEqual(res.stdout, "hello\n")
        rec = au.records[0]
        self.assertEqual(rec["outcome"], "OK")
        self.assertEqual(rec["argv"][1:], ["-o", "all"])
        self.assertEqual(rec["purpose"], "t")
        self.assertEqual(len(rec["stdout_sha256"]), 64)
        self.assertNotIn("stdout", rec)  # output is not stored in the record

    def test_exit_code_5_is_ok_for_dspmq_but_others_are_failures(self):
        path, r, _a, _au = self.runner_for({"dspmq -o all": {"exit": 5}, "dspmq -s": {"exit": 71}})
        self.assertTrue(r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=path)).ok)
        res = r.run(CommandRequest("dspmq", ["-s"], installation_path=path))
        self.assertEqual(res.outcome, Outcome.NONZERO_EXIT)
        self.assertEqual(res.exit_code, 71)

    def test_timeout_kills_process_and_is_reported(self):
        path, r, _a, au = self.runner_for({"dspmq -o all": {"sleep": 30}})
        t0 = time.time()
        res = r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=path, timeout_s=0.5))
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(res.outcome, Outcome.TIMEOUT)
        self.assertEqual(au.records[0]["outcome"], "TIMEOUT")

    def test_permission_denied_when_not_executable(self):
        path, r, _a, _au = self.runner_for({})
        os.chmod(os.path.join(path, "bin", "dspmq"), 0o644)
        res = r.run(CommandRequest("dspmq", [], installation_path=path))
        self.assertEqual(res.outcome, Outcome.PERMISSION_DENIED)

    def test_missing_tool_and_missing_installation(self):
        path, r, _a, _au = self.runner_for({}, tools=("dspmqver",))
        self.assertEqual(r.run(CommandRequest("dspmq", [], installation_path=path)).outcome, Outcome.NOT_FOUND)
        self.assertEqual(r.run(CommandRequest("dspmq", [], installation_path="/does/not/exist")).outcome,
                         Outcome.NOT_FOUND)

    def test_bootstrap_search_uses_configured_hints_only(self):
        path, r, _a, _au = self.runner_for({"dspmqver": {"stdout": "x"}})
        self.assertTrue(r.run(CommandRequest("dspmqver", [])).ok)
        cfg = make_config(self.tmp, bootstrap=[])
        r2, _, _ = make_runner(cfg)
        self.assertEqual(r2.run(CommandRequest("dspmqver", [])).outcome, Outcome.NOT_FOUND)

    def test_rejected_command_never_executes_and_is_audited(self):
        path, r, _a, au = self.runner_for({})
        with self.assertRaises(CommandNotAllowed):
            r.run(CommandRequest("strmqm", ["QM1"], installation_path=path))
        with self.assertRaises(CommandNotAllowed):
            r.run(CommandRequest("runmqsc", ["QM1"], installation_path=path, stdin_text="DELETE QLOCAL(X)\n"))
        self.assertEqual([x["outcome"] for x in au.records], ["REJECTED", "REJECTED"])
        self.assertEqual(self.fake.calls(path), [])

    def test_stdin_is_delivered_to_runmqsc(self):
        path, r, _a, _au = self.runner_for({"runmqsc *": {"read_stdin": True, "stdout": "ok"}})
        r.run(CommandRequest("runmqsc", ["QM1"], installation_path=path, stdin_text="DISPLAY QMSTATUS\n"))
        with open(os.path.join(path, "bin", "stdin.log")) as fh:
            self.assertEqual(fh.read(), "DISPLAY QMSTATUS\n")

    def test_output_is_capped_and_flagged(self):
        path, r, _a, _au = self.runner_for({"dspmq -o all": {"stdout": "x" * 5000}},
                                           extra_cfg={"runner": {"max_output_bytes": 1000}})
        res = r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=path))
        self.assertTrue(res.truncated)
        self.assertEqual(len(res.stdout), 1000)

    def test_audit_file_written_and_output_optional(self):
        logdir = os.path.join(self.tmp, "log")
        path = self.fake.installation("I", {"dspmq -o all": {"stdout": "secret-ish\n"}})
        cfg = make_config(self.tmp, bootstrap=[path],
                          extra={"audit": {"file": os.path.join(logdir, "a.jsonl"), "store_output": False}})
        r, _a, au = make_runner(cfg)
        r.run(CommandRequest("dspmq", ["-o", "all"], installation_path=path))
        with open(os.path.join(logdir, "a.jsonl")) as fh:
            line = fh.read()
        self.assertIn('"outcome": "OK"', line)
        self.assertNotIn("secret-ish", line)

    def test_environment_is_explicit(self):
        path = self.fake.installation("I", {"dspmq *": {"stdout": ""}})
        cfg = make_config(self.tmp, bootstrap=[path], extra={"mq": {
            "bootstrap_paths": [path], "use_path_lookup": False, "use_env_installation_path": False,
            "env_passthrough": ["KEEP_ME"], "extra_env": {"ADDED": "1"}}})
        r, _, _ = make_runner(cfg, environ={"KEEP_ME": "a", "DROP_ME": "b"})
        env = r._build_env(CommandRequest("dspmq", [], installation_path=path))
        self.assertEqual(env["KEEP_ME"], "a")
        self.assertEqual(env["ADDED"], "1")
        self.assertNotIn("DROP_ME", env)
        self.assertEqual(env["MQ_INSTALLATION_PATH"], path)
        self.assertEqual(env["LC_ALL"], "C")

    def test_unwritable_audit_file_fails_at_startup(self):
        from mqhealth.core.errors import MqHealthError
        with self.assertRaises(MqHealthError):
            AuditLog("r", "/proc/definitely/not/writable.jsonl")


if __name__ == "__main__":
    unittest.main()
