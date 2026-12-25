"""Snapshot schema compatibility: Phase 1 keys unchanged, new keys additive. UNIT (replayed LIVE output)."""
import contextlib
import io
import json
import os
import unittest

from mqhealth.cli import main

from tests.helpers import FakeMQTestCase, standard_install

PHASE1_TOP = ["schema_version", "kind", "run", "collector", "summary", "installations",
              "queue_managers", "findings", "commands"]
PHASE1_RUN = ["id", "mode", "started", "finished", "duration_s", "exit_code"]
PHASE1_SUMMARY = ["counts", "worst_status", "queue_managers_checked", "queue_managers_excluded",
                  "audit_write_failures"]
PHASE1_QM = ["name", "installation", "facts", "findings"]
PHASE1_FINDING = ["check", "object", "status", "reason", "message", "observed", "expected", "evidence"]
NEW_TOP = ["host", "modules", "timings", "file_access", "state"]


class AdditiveSnapshotTests(FakeMQTestCase):
    def snapshot(self, state_dir=None):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Ended immediately"})
        raw = {"mq": {"bootstrap_paths": [path], "use_path_lookup": False, "use_env_installation_path": False},
               "logging": {"console": False}}
        if state_dir:
            raw["state"] = {"dir": state_dir}
        cfg = os.path.join(self.tmp, "c.json")
        with open(cfg, "w") as fh:
            json.dump(raw, fh)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--config", cfg, "collect", "--stdout"], environ={})
        return json.loads(out.getvalue()), code

    def test_phase1_keys_unchanged_and_new_keys_added(self):
        snap, code = self.snapshot()
        self.assertEqual(code, 2)
        self.assertEqual(snap["schema_version"], 1)
        for k in PHASE1_TOP + NEW_TOP:
            self.assertIn(k, snap)
        self.assertEqual(list(snap)[:len(PHASE1_TOP)], PHASE1_TOP)      # same keys, same order, new ones after
        for k in PHASE1_RUN:
            self.assertIn(k, snap["run"])
        for k in PHASE1_SUMMARY:
            self.assertIn(k, snap["summary"])
        q = snap["queue_managers"][0]
        for k in PHASE1_QM:
            self.assertIn(k, q)
        for k in PHASE1_FINDING:
            self.assertIn(k, q["findings"][0])
        self.assertEqual(snap["collector"]["version"], "0.2.0.dev0")

    def test_new_sections_content(self):
        snap, _ = self.snapshot()
        self.assertEqual(snap["modules"], {"qmgr_state": {"status": "ran"}})
        self.assertEqual(snap["host"], {})
        self.assertEqual(snap["state"], {"configured": False})
        self.assertEqual(snap["file_access"], [])
        for k in ("discovery_s", "qmgr_state_s", "total_s"):
            self.assertGreaterEqual(snap["timings"][k], 0)

    def test_state_section_when_configured(self):
        snap, code = self.snapshot(state_dir=os.path.join(self.tmp, "st"))
        self.assertEqual(snap["state"], {"configured": True, "lock_acquired": True})
        self.assertEqual(oct(os.stat(os.path.join(self.tmp, "st")).st_mode & 0o777), "0o700")


if __name__ == "__main__":
    unittest.main()
