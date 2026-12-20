"""Tests built from output CAPTURED from a real IBM MQ 9.4.0.17 (Developer, LTS)
container on 2026-12-19 - the first fixtures in this project that are not synthetic."""

import os
import unittest

from mqhealth.discovery.environment import discover_environment
from mqhealth.discovery.parsing import parse_dspmq_output, parse_dspmqver_output
from mqhealth.core.models import QueueManagerRef, Status
from mqhealth.collectors.qmgr_state import collect_qmgr_state
from mqhealth.evaluation.qmgr_state import evaluate_qmgr_state

from tests.helpers import FakeMQTestCase, make_config, make_runner

HERE = os.path.join(os.path.dirname(__file__), "fixtures")


def read(name):
    with open(os.path.join(HERE, name)) as fh:
        return fh.read()


class LiveFixtureTests(FakeMQTestCase):
    def test_parse_real_dspmq_line_including_empty_ha_fields(self):
        recs, bad = parse_dspmq_output(read("live_mq_9.4.0.17_dspmq_all.txt"))
        self.assertEqual(bad, [])
        r = recs[0]
        self.assertEqual((r["QMNAME"], r["STATUS"], r["INSTPATH"], r["INSTVER"]),
                         ("QM1", "Running", "/opt/mqm", "9.4.0.17"))
        self.assertEqual((r["ROLE"], r["INSTANCE"], r["INSYNC"], r["QUORUM"]), ("Not configured", "", "", ""))

    def test_parse_real_dspmqver(self):
        rec = parse_dspmqver_output(read("live_mq_9.4.0.17_dspmqver.txt"))[0]
        self.assertEqual(rec["InstPath"], "/opt/mqm")
        self.assertEqual(rec["DataPath"], "/mnt/mqm/data")   # not /var/mqm: never hardcode it
        self.assertEqual(rec["O/S Details"], "Red Hat Enterprise Linux 9.7 (Plow)")
        self.assertEqual(rec["Primary"], "N/A")

    def test_end_to_end_with_real_output(self):
        ver, lst = read("live_mq_9.4.0.17_dspmqver.txt"), read("live_mq_9.4.0.17_dspmq_all.txt")
        path = self.fake.installation("opt_mqm", {
            "dspmqver -i": {"stdout": ver}, "dspmqver": {"stdout": ver},
            "dspmq -o all": {"stdout": lst}, "dspmq -m QM1 -o all": {"stdout": lst}})
        # the fixture says INSTPATH(/opt/mqm); point it at the fake tree for this test
        fixed = lst.replace("/opt/mqm", path)
        self.fake.installation("opt_mqm", {
            "dspmqver -i": {"stdout": ver.replace("/opt/mqm", path)},
            "dspmqver": {"stdout": ver.replace("/opt/mqm", path)},
            "dspmq -o all": {"stdout": fixed}, "dspmq -m QM1 -o all": {"stdout": fixed}})
        cfg = make_config(self.tmp, bootstrap=[path])
        runner, allow, _ = make_runner(cfg)
        env = discover_environment(runner, cfg, allow)
        self.assertEqual(env.findings, [])
        inst = env.installations[0]
        self.assertEqual((inst.version, inst.primary, inst.data_path), ("9.4.0.17", None, "/mnt/mqm/data"))
        self.assertTrue(inst.verified)
        fact = collect_qmgr_state(runner, env.queue_managers[0], allow)
        self.assertEqual(evaluate_qmgr_state(fact, cfg).status, Status.OK)


if __name__ == "__main__":
    unittest.main()
