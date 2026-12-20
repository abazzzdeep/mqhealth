import unittest

from mqhealth.core.models import Reason, Status
from mqhealth.discovery.environment import discover_environment

from tests.helpers import (FakeMQTestCase, dspmq_line, dspmqver_text, make_config, make_runner,
                           standard_install)


class DiscoveryTests(FakeMQTestCase):
    def discover(self, bootstrap, extra=None):
        cfg = make_config(self.tmp, bootstrap=bootstrap, extra=extra)
        runner, allow, audit = make_runner(cfg)
        return discover_environment(runner, cfg, allow), audit

    def test_single_installation(self):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Ended normally"})
        env, _ = self.discover([path])
        self.assertEqual([i.path for i in env.installations], [path])
        self.assertTrue(env.installations[0].verified)
        self.assertEqual(env.installations[0].data_path, "/var/mqm")
        self.assertEqual(sorted(q.name for q in env.queue_managers), ["QM1", "QM2"])
        self.assertEqual(env.findings, [])
        self.assertEqual(env.queue_managers[0].inst_path, path)

    def test_multiple_installations_found_through_listing(self):
        import os
        path1 = os.path.join(self.fake.root, "Installation1")
        path2 = os.path.join(self.fake.root, "Installation2")
        self.fake.installation("Installation2", {
            "dspmqver": {"stdout": dspmqver_text("Installation2", path2, version="9.3.0.0")}})
        both = dspmqver_text("Installation1", path1) + "\n" + \
            dspmqver_text("Installation2", path2, version="9.3.0.0")
        listing = dspmq_line("QM1", "Running", "Installation1", path1) + \
            dspmq_line("QM9", "Running", "Installation2", path2, version="9.3.0.0")
        standard_install(self.fake, {"QM1": "Running"}, name="Installation1",
                         extra={"dspmqver -i": {"stdout": both}, "dspmq -o all": {"stdout": listing}})
        env, audit = self.discover([path1])
        self.assertEqual(sorted(i.path for i in env.installations), sorted([path1, path2]))
        by = {q.name: q for q in env.queue_managers}
        self.assertEqual(by["QM9"].inst_path, path2)
        self.assertEqual(by["QM1"].inst_path, path1)
        # installation 2's detail was read through its OWN bin directory
        self.assertTrue(any(r["installation_path"] == path2 and r["tool"] == "dspmqver" for r in audit.records))
        self.assertEqual({i.version for i in env.installations}, {"9.4.0.0", "9.3.0.0"})

    def test_missing_installation(self):
        env, audit = self.discover([])
        self.assertEqual(env.installations, [])
        self.assertEqual(env.queue_managers, [])
        f = env.findings[0]
        self.assertEqual((f.status, f.reason), (Status.UNKNOWN, Reason.MQ_NOT_FOUND))
        self.assertTrue(all(r["outcome"] != "OK" for r in audit.records))

    def test_dspmqver_i_failure_falls_back_to_queue_manager_listing(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"},
                                   extra={"dspmqver -i": {"exit": 1, "stderr": "AMQ8999: not supported\n"}})
        env, _ = self.discover([path])
        self.assertEqual([i.path for i in env.installations], [path])   # recovered from dspmq -o all
        self.assertEqual(env.installations[0].sources, ["dspmq -o all"])
        self.assertFalse(env.installations[0].verified)
        self.assertTrue(any(f.status == Status.UNKNOWN for f in env.findings))

    def test_queue_manager_listing_failure_is_reported(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"},
                                   extra={"dspmq -o all": {"exit": 71, "stderr": "boom\n"}})
        env, _ = self.discover([path])
        self.assertEqual(env.queue_managers, [])
        self.assertTrue(any(f.check == "discovery.queue_managers" and f.status == Status.UNKNOWN
                            for f in env.findings))

    def test_zero_queue_managers_is_a_warning_not_a_success(self):
        path, _ = standard_install(self.fake, {})
        env, _ = self.discover([path])
        f = [x for x in env.findings if x.check == "discovery.queue_managers"][0]
        self.assertEqual(f.status, Status.WARNING)

    def test_include_exclude_filters(self):
        path, _ = standard_install(self.fake, {"PROD1": "Running", "PROD2": "Running", "TEST1": "Running"})
        env, _ = self.discover([path], {"discovery": {"queue_managers": {"include": ["PROD*"], "exclude": ["PROD2"]}}})
        self.assertEqual([q.name for q in env.queue_managers], ["PROD1"])
        self.assertEqual(sorted(env.excluded), ["PROD2", "TEST1"])

    def test_all_excluded_is_surfaced(self):
        path, _ = standard_install(self.fake, {"A": "Running"})
        env, _ = self.discover([path], {"discovery": {"queue_managers": {"include": ["Z*"], "exclude": []}}})
        self.assertTrue(any(f.status == Status.WARNING and "excluded" in f.message for f in env.findings))

    def test_malformed_listing_lines_are_reported(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"},
                                   extra={"dspmq -o all": {"stdout": "junk\n" + dspmq_line("QM1", "Running", "I", "/x")}})
        env, _ = self.discover([path])
        self.assertEqual([q.name for q in env.queue_managers], ["QM1"])
        self.assertTrue(any(f.reason == Reason.PARSE_ERROR for f in env.findings))

    def test_only_allowlisted_read_only_tools_were_executed(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        self.discover([path])
        for call in self.fake.calls(path):
            self.assertIn(call[0], ("dspmq", "dspmqver"))


if __name__ == "__main__":
    unittest.main()
