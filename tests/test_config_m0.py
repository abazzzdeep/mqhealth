"""New M0 configuration keys; every Phase 1 configuration must still load unchanged. UNIT."""
import json
import os
import tempfile
import unittest

from mqhealth.core.config import load_config
from mqhealth.core.errors import ConfigError

HERE = os.path.join(os.path.dirname(__file__), "fixtures")


class ConfigM0Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def cfg(self, obj):
        p = os.path.join(self.tmp, "c.json")
        with open(p, "w") as fh:
            json.dump(obj, fh)
        return load_config(p, {})

    def test_defaults_are_off(self):
        c = load_config(None, {})
        self.assertIsNone(c.state.dir)
        self.assertEqual((c.state.forbidden_roots, c.files.extra_roots), ([], []))
        self.assertEqual(c.max_output_bytes_by_tool, {})
        self.assertEqual((c.files.read_timeout_s, c.files.max_read_bytes), (10, 1048576))

    def test_valid_new_keys(self):
        c = self.cfg({"state": {"dir": "/var/tmp/mqh/state", "forbidden_roots": ["/x"]},
                      "files": {"extra_roots": ["/y"], "read_timeout_s": 3, "max_read_bytes": 2048},
                      "runner": {"max_output_bytes_by_tool": {"runmqsc": 5000000}}})
        self.assertEqual(c.state.dir, "/var/tmp/mqh/state")
        self.assertEqual(c.max_output_bytes_by_tool, {"runmqsc": 5000000})

    def test_invalid_new_keys_and_unknown_keys_still_rejected(self):
        for bad in ({"state": {"dir": "relative"}}, {"state": {"nope": 1}}, {"files": {"read_timeout_s": 0}},
                    {"runner": {"max_output_bytes_by_tool": {"x": -1}}},
                    {"runner": {"max_output_bytes_by_tool": {"x": "big"}}},
                    {"mq": {"mqsc_allowed_objects": ["CONN"]}},    # the whitelist can never come from config
                    {"modules": {}}):
            with self.assertRaises(ConfigError, msg=str(bad)):
                self.cfg(bad)

    def test_v0_1_0_example_config_loads_unchanged(self):
        c = load_config(os.path.join(HERE, "phase1_v0.1.0_example_config.json"), {})
        self.assertEqual(c.runner.default_timeout_s, 30)
        self.assertIsNone(c.state.dir)

    def test_current_example_config_loads(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        c = load_config(os.path.join(root, "config", "mqhealth.example.json"), {})
        self.assertIsNone(c.state.dir)


if __name__ == "__main__":
    unittest.main()
