import json
import os
import tempfile
import unittest

from mqhealth.core.config import load_config
from mqhealth.core.errors import ConfigError


def write(tmp, obj):
    p = os.path.join(tmp, "c.json")
    with open(p, "w") as fh:
        if isinstance(obj, str):
            fh.write(obj)
        else:
            json.dump(obj, fh)
    return p


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def problems(self, obj):
        with self.assertRaises(ConfigError) as cm:
            load_config(write(self.tmp, obj), {})
        return cm.exception.problems

    def test_defaults_contain_no_infrastructure_details(self):
        c = load_config(None, {})
        self.assertEqual(c.mq.bootstrap_paths, [])
        self.assertIsNone(c.output.snapshot_dir)
        self.assertIsNone(c.logging.file)
        self.assertEqual(c.qm_overrides, {})
        self.assertEqual(c.discovery.queue_managers.include, ["*"])

    def test_valid_file_and_comment_keys(self):
        p = write(self.tmp, {"_comment": "hi", "runner": {"default_timeout_s": 5, "timeouts_s": {"dspmq": 9}},
                             "queue_managers": {"overrides": {"QM1": {"expected_state": "stopped"}}},
                             "checks": {"qmgr_state": {"severity": {"Ended  Normally": "warning"}}}})
        c = load_config(p, {})
        self.assertEqual(c.runner.default_timeout_s, 5)
        self.assertEqual(c.expected_state_for("QM1"), "stopped")
        self.assertEqual(c.expected_state_for("QM2"), "running")
        self.assertEqual(c.qmgr_state_severity, {"ended normally": "WARNING"})

    def test_wildcard_override(self):
        c = load_config(write(self.tmp, {"queue_managers": {"overrides": {"DR*": {"expected_state": "any"}}}}), {})
        self.assertEqual(c.expected_state_for("DR01"), "any")

    def test_unknown_keys_rejected_at_every_level(self):
        self.assertTrue(any("unknown key" in p for p in self.problems({"bogus": 1})))
        self.assertTrue(any("runner.bogus" in p for p in self.problems({"runner": {"bogus": 1}})))

    def test_type_and_range_errors(self):
        p = self.problems({"runner": {"default_timeout_s": -1}, "logging": {"level": "LOUD"},
                           "output": {"file_mode": "rw"}, "audit": {"store_output": "yes"}})
        self.assertEqual(len(p), 4)

    def test_paths_must_be_absolute(self):
        p = self.problems({"output": {"snapshot_dir": "relative/dir"}, "mq": {"bootstrap_paths": ["rel"]}})
        self.assertEqual(len(p), 2)

    def test_bad_overrides(self):
        self.assertTrue(self.problems({"queue_managers": {"overrides": {"QM1": {"expected_state": "up"}}}}))
        self.assertTrue(self.problems({"queue_managers": {"overrides": {"QM1": {"threshold": 1}}}}))

    def test_invalid_json_and_missing_file(self):
        with self.assertRaises(ConfigError):
            load_config(write(self.tmp, "{not json"), {})
        with self.assertRaises(ConfigError):
            load_config(os.path.join(self.tmp, "nope.json"), {})

    def test_env_var_selects_config(self):
        p = write(self.tmp, {"runner": {"default_timeout_s": 7}})
        self.assertEqual(load_config(None, {"MQHEALTH_CONFIG": p}).runner.default_timeout_s, 7)


if __name__ == "__main__":
    unittest.main()
