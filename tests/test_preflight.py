import os
import unittest

from mqhealth.preflight.preflight import run_preflight
from mqhealth.report.console import format_preflight

from tests.helpers import FakeMQTestCase, make_config, make_runner, standard_install


class PreflightTests(FakeMQTestCase):
    def run_pf(self, bootstrap, probe=False):
        cfg = make_config(self.tmp, bootstrap=bootstrap)
        runner, allow, audit = make_runner(cfg)
        return run_preflight(cfg, runner, allow, probe_mqsc=probe), audit

    def test_ready_host_without_probe_makes_no_mqsc_calls(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        rep, audit = self.run_pf([path])
        self.assertEqual(rep["result"], "ready")
        self.assertEqual(rep["queue_managers"][0]["mqsc_probe"]["status"], "not_attempted")
        self.assertFalse(any(r["tool"] == "runmqsc" for r in audit.records))
        checks = {c["id"]: c for c in rep["checks"]}
        self.assertEqual(checks["qmgr.state"]["status"], "available")
        self.assertEqual(checks["queue.depth"]["status"], "not_implemented")
        self.assertEqual(checks["queue.depth"]["mqsc_access"], "not_attempted")
        self.assertTrue(rep["installations"][0]["tools"]["runmqsc"]["executable"])
        self.assertIn("Result: ready", format_preflight(rep))

    def test_mqsc_probe_sends_only_display_and_only_to_running_qms(self):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Ended normally"})
        rep, audit = self.run_pf([path], probe=True)
        probes = {q["name"]: q["mqsc_probe"]["status"] for q in rep["queue_managers"]}
        self.assertEqual(probes, {"QM1": "ok", "QM2": "skipped"})
        with open(os.path.join(path, "bin", "stdin.log")) as fh:
            self.assertEqual(fh.read(), "DISPLAY QMSTATUS\n")
        self.assertEqual(rep["result"], "ready")

    def test_mqsc_probe_permission_failure_is_reported(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"}, extra={
            "runmqsc *": {"exit": 1, "stderr": "AMQ8135E: Not authorized.\n", "read_stdin": True}})
        rep, _ = self.run_pf([path], probe=True)
        p = rep["queue_managers"][0]["mqsc_probe"]
        self.assertEqual((p["status"], p["reason"]), ("failed", "PERMISSION_DENIED"))
        self.assertEqual(rep["result"], "limited")
        checks = {c["id"]: c for c in rep["checks"]}
        self.assertEqual(checks["channel.status"]["mqsc_access"], "failed")

    def test_unexpected_probe_output_is_not_treated_as_ok(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"}, extra={
            "runmqsc *": {"stdout": "nothing useful\n", "read_stdin": True}})
        rep, _ = self.run_pf([path], probe=True)
        self.assertEqual(rep["queue_managers"][0]["mqsc_probe"]["status"], "unknown")

    def test_missing_installation_reports_nothing_usable(self):
        rep, _ = self.run_pf([])
        self.assertEqual(rep["result"], "nothing_usable")
        self.assertEqual({c["id"]: c for c in rep["checks"]}["qmgr.state"]["status"], "unavailable")
        self.assertTrue(rep["issues"])

    def test_state_unreadable_for_some_queue_managers_is_limited(self):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Running"},
                                   extra={"dspmq -m QM2 -o all": {"exit": 71}})
        rep, _ = self.run_pf([path])
        self.assertEqual({c["id"]: c for c in rep["checks"]}["qmgr.state"]["status"], "limited")
        self.assertEqual(rep["result"], "limited")

    def test_account_information_present(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        rep, _ = self.run_pf([path])
        self.assertEqual(rep["account"]["uid"], os.getuid())


if __name__ == "__main__":
    unittest.main()
