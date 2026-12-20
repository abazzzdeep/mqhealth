"""Queue manager state: collector + evaluator scenarios required for Phase 1."""

import os
import unittest

from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.core.models import QueueManagerRef, Reason, Status
from mqhealth.evaluation.qmgr_state import evaluate_qmgr_state

from tests.helpers import FakeMQTestCase, dspmq_line, make_config, make_runner


class QmgrStateTests(FakeMQTestCase):
    def check(self, behaviour, state_cfg=None, qm="QM1", inst_path_exists=True, tools=("dspmq",)):
        path = self.fake.installation("Inst1", behaviour, tools)
        cfg = make_config(self.tmp, bootstrap=[path], extra=state_cfg)
        runner, allow, _ = make_runner(cfg)
        ref = QueueManagerRef(qm, inst_name="Inst1", inst_path=path if inst_path_exists else "/missing/inst")
        fact = collect_qmgr_state(runner, ref, allow)
        return fact, evaluate_qmgr_state(fact, cfg), path

    def line(self, status, qm="QM1"):
        return {"dspmq -m %s -o all" % qm: {"stdout": dspmq_line(qm, status, "Inst1", "/p")}}

    # ---- the required scenarios --------------------------------------------
    def test_running(self):
        fact, f, path = self.check(self.line("Running"))
        self.assertTrue(fact.collected)
        self.assertEqual((f.status, f.reason), (Status.OK, None))
        self.assertEqual(f.evidence, [fact.command_id])
        # authoritative state is read through the queue manager's own installation
        self.assertEqual(self.fake.calls(path), [["dspmq", "-m", "QM1", "-o", "all"]])

    def test_stopped_is_critical_by_default(self):
        for st in ["Ended normally", "Ended immediately", "Ended pre-emptively"]:
            _, f, _ = self.check(self.line(st))
            self.assertEqual(f.status, Status.CRITICAL, st)

    def test_ended_unexpectedly_is_always_critical(self):
        for exp in ["running", "stopped", "any"]:
            _, f, _ = self.check(self.line("Ended unexpectedly"),
                                 {"queue_managers": {"overrides": {"QM1": {"expected_state": exp}}}})
            self.assertEqual(f.status, Status.CRITICAL, exp)
            self.assertIn("unexpectedly", f.message)

    def test_expected_stopped_planned_maintenance(self):
        cfg = {"queue_managers": {"overrides": {"QM1": {"expected_state": "stopped"}}}}
        self.assertEqual(self.check(self.line("Ended normally"), cfg)[1].status, Status.OK)
        self.assertEqual(self.check(self.line("Running"), cfg)[1].status, Status.WARNING)

    def test_unexpected_status_value_is_unknown_not_ok(self):
        fact, f, _ = self.check(self.line("Frobnicating"))
        self.assertTrue(fact.collected)
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.UNEXPECTED_VALUE))
        self.assertEqual(f.observed["state"], "Frobnicating")

    def test_status_not_available_is_unknown(self):
        _, f, _ = self.check(self.line("Status not available"))
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.STATUS_NOT_AVAILABLE))

    def test_ha_standby_states_are_not_failures(self):
        for st in ["Running as standby", "Running elsewhere"]:
            _, f, _ = self.check(self.line(st))
            self.assertEqual((f.status, f.reason), (Status.INFO, Reason.NOT_ACTIVE_HERE), st)

    def test_transitional_states_warn(self):
        for st in ["Starting", "Quiescing", "Ending immediately", "Ending pre-emptively"]:
            self.assertEqual(self.check(self.line(st))[1].status, Status.WARNING, st)

    def test_state_matching_ignores_case_and_spacing(self):
        self.assertEqual(self.check(self.line("running"))[1].status, Status.OK)
        self.assertEqual(self.check(self.line("Ended  Unexpectedly"))[1].status, Status.CRITICAL)

    def test_severity_override_from_config(self):
        cfg = {"checks": {"qmgr_state": {"severity": {"Ended normally": "WARNING"}}}}
        self.assertEqual(self.check(self.line("Ended normally"), cfg)[1].status, Status.WARNING)

    # ---- failures are UNKNOWN with a reason, never success ------------------
    def test_command_failure(self):
        fact, f, _ = self.check({"dspmq -m QM1 -o all": {"exit": 71, "stderr": "AMQ6125E: internal error\n"}})
        self.assertFalse(fact.collected)
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.COMMAND_FAILED))
        self.assertIn("AMQ6125E", f.message)

    def test_unknown_queue_manager_exit_72_is_failure(self):
        _, f, _ = self.check({"dspmq -m QM1 -o all": {"exit": 72, "stderr": "AMQ7048E name error\n"}})
        self.assertEqual(f.status, Status.UNKNOWN)

    def test_installation_mismatch_exit_58(self):
        _, f, _ = self.check({"dspmq -m QM1 -o all": {"exit": 58}})
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.INSTALLATION_MISMATCH))

    def test_permission_denied_from_output(self):
        _, f, _ = self.check({"dspmq -m QM1 -o all": {"exit": 1, "stderr": "AMQ7077E: not authorized\n"}})
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.PERMISSION_DENIED))

    def test_permission_denied_when_binary_not_executable(self):
        path = self.fake.installation("Inst1", self.line("Running"), ("dspmq",))
        os.chmod(os.path.join(path, "bin", "dspmq"), 0o600)
        cfg = make_config(self.tmp, bootstrap=[path])
        runner, allow, _ = make_runner(cfg)
        fact = collect_qmgr_state(runner, QueueManagerRef("QM1", inst_path=path), allow)
        f = evaluate_qmgr_state(fact, cfg)
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.PERMISSION_DENIED))

    def test_timeout(self):
        path = self.fake.installation("Inst1", {"dspmq -m QM1 -o all": {"sleep": 30}}, ("dspmq",))
        cfg = make_config(self.tmp, bootstrap=[path], extra={"runner": {"default_timeout_s": 0.5}})
        runner, allow, _ = make_runner(cfg)
        fact = collect_qmgr_state(runner, QueueManagerRef("QM1", inst_path=path), allow)
        f = evaluate_qmgr_state(fact, cfg)
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.TIMEOUT))

    def test_missing_installation(self):
        fact, f, _ = self.check(self.line("Running"), inst_path_exists=False)
        self.assertFalse(fact.collected)
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.MQ_NOT_FOUND))

    def test_malformed_output(self):
        for out in ["garbage without structure\n", "QMNAME(QM1 STATUS(Running\n", "STATUS(Running)\n",
                    "QMNAME(OTHER) STATUS(Running)\n"]:
            fact, f, _ = self.check({"dspmq -m QM1 -o all": {"stdout": out}})
            self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.PARSE_ERROR), out)

    def test_record_without_status_is_parse_error(self):
        _, f, _ = self.check({"dspmq -m QM1 -o all": {"stdout": "QMNAME(QM1) DEFAULT(no)\n"}})
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.PARSE_ERROR))

    def test_empty_output_is_not_success(self):
        for out in ["", "\n\n   \n"]:
            _, f, _ = self.check({"dspmq -m QM1 -o all": {"stdout": out}})
            self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.EMPTY_OUTPUT))


if __name__ == "__main__":
    unittest.main()
