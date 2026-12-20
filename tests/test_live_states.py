"""More tests from output captured from real IBM MQ 9.4.0.17 (Developer, LTS container),
2026-12-19: a created-but-never-started queue manager, and a real runmqsc probe reply."""

import os
import unittest

from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.core.models import QueueManagerRef, Reason, Status
from mqhealth.evaluation.qmgr_state import evaluate_qmgr_state
from mqhealth.preflight.preflight import run_preflight

from tests.helpers import FakeMQTestCase, make_config, make_runner, standard_install

HERE = os.path.join(os.path.dirname(__file__), "fixtures")


def read(name):
    with open(os.path.join(HERE, name)) as fh:
        return fh.read()


class LiveStateTests(FakeMQTestCase):
    def test_real_ended_immediately_is_critical_by_default_and_ok_when_expected_stopped(self):
        line = read("live_mq_9.4.0.17_dspmq_QM2_ended_immediately.txt")
        path = self.fake.installation("I", {"dspmq -m QM2 -o all": {"stdout": line}})
        for extra, expected in [(None, Status.CRITICAL),
                                ({"queue_managers": {"overrides": {"QM2": {"expected_state": "stopped"}}}}, Status.OK)]:
            cfg = make_config(self.tmp, bootstrap=[path], extra=extra)
            runner, allow, _ = make_runner(cfg)
            fact = collect_qmgr_state(runner, QueueManagerRef("QM2", inst_path=path), allow)
            finding = evaluate_qmgr_state(fact, cfg)
            self.assertEqual(fact.state, "Ended immediately")
            self.assertEqual(fact.standby, "Not applicable")
            self.assertEqual(finding.status, expected)

    def test_real_runmqsc_reply_is_accepted_by_the_probe(self):
        reply = read("live_mq_9.4.0.17_runmqsc_display_qmstatus.txt")
        path, _ = standard_install(self.fake, {"QM1": "Running"},
                                   extra={"runmqsc *": {"stdout": reply, "read_stdin": True}})
        cfg = make_config(self.tmp, bootstrap=[path])
        runner, allow, _ = make_runner(cfg)
        rep = run_preflight(cfg, runner, allow, probe_mqsc=True)
        self.assertEqual(rep["queue_managers"][0]["mqsc_probe"]["status"], "ok")
        self.assertEqual(rep["result"], "ready")


if __name__ == "__main__":
    unittest.main()
