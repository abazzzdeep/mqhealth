"""End-to-end: the real CLI against fake MQ installations."""

import contextlib
import io
import json
import os
import unittest

from mqhealth.cli import main

from tests.helpers import FakeMQTestCase, standard_install


class CliTests(FakeMQTestCase):
    def cfg(self, bootstrap, extra=None):
        raw = {"mq": {"bootstrap_paths": bootstrap, "use_path_lookup": False,
                      "use_env_installation_path": False},
               "output": {"snapshot_dir": os.path.join(self.tmp, "snap")},
               "logging": {"console": False, "file": os.path.join(self.tmp, "log", "app.log")},
               "audit": {"file": os.path.join(self.tmp, "log", "audit.jsonl")}}
        raw.update(extra or {})
        p = os.path.join(self.tmp, "cfg.json")
        with open(p, "w") as fh:
            json.dump(raw, fh)
        return p

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv), environ={})
        return code, out.getvalue(), err.getvalue()

    def snapshot(self):
        d = os.path.join(self.tmp, "snap")
        files = [f for f in os.listdir(d) if f.startswith("snapshot_")]
        self.assertEqual(len(files), 1)
        with open(os.path.join(d, files[0])) as fh:
            return json.load(fh), os.path.join(d, files[0])

    def test_collect_all_ok(self):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Running"})
        code, out, _ = self.run_cli("--config", self.cfg([path]), "collect")
        self.assertEqual(code, 0)
        snap, fpath = self.snapshot()
        self.assertEqual(snap["schema_version"], 1)
        self.assertEqual(snap["summary"]["counts"]["OK"], 2)
        self.assertEqual(snap["summary"]["worst_status"], "OK")
        self.assertEqual([q["name"] for q in snap["queue_managers"]], ["QM1", "QM2"])
        self.assertEqual(snap["queue_managers"][0]["findings"][0]["status"], "OK")
        self.assertTrue(snap["commands"])
        self.assertEqual(oct(os.stat(fpath).st_mode & 0o777), "0o600")
        self.assertIn("Snapshot:", out)
        # no leftover temp files
        self.assertFalse([f for f in os.listdir(os.path.dirname(fpath)) if f.startswith(".tmp")])

    def test_stopped_queue_manager_exit_2_and_summary(self):
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Ended unexpectedly"})
        code, _, _ = self.run_cli("--config", self.cfg([path]), "collect")
        self.assertEqual(code, 2)
        snap, _ = self.snapshot()
        self.assertEqual(snap["summary"]["worst_status"], "CRITICAL")
        self.assertEqual(snap["run"]["exit_code"], 2)

    def test_failed_check_exit_3_never_looks_healthy(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"}, extra={"dspmq -m QM1 -o all": {"sleep": 30}})
        code, _, _ = self.run_cli("--config", self.cfg([path], {"runner": {"default_timeout_s": 0.5}}), "collect")
        self.assertEqual(code, 3)
        snap, _ = self.snapshot()
        f = snap["queue_managers"][0]["findings"][0]
        self.assertEqual((f["status"], f["reason"]), ("UNKNOWN", "TIMEOUT"))
        self.assertEqual(snap["summary"]["counts"]["OK"], 0)

    def test_missing_installation_exit_3_with_snapshot(self):
        code, _, _ = self.run_cli("--config", self.cfg([]), "collect")
        self.assertEqual(code, 3)
        snap, _ = self.snapshot()
        self.assertEqual(snap["findings"][0]["reason"], "MQ_NOT_FOUND")
        self.assertEqual(snap["queue_managers"], [])

    def test_stdout_mode_writes_no_file(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        code, out, _ = self.run_cli("--config", self.cfg([path]), "collect", "--stdout")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["counts"]["OK"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "snap")))

    def test_collect_without_output_dir_is_usage_error(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        p = os.path.join(self.tmp, "c2.json")
        with open(p, "w") as fh:
            json.dump({"mq": {"bootstrap_paths": [path], "use_path_lookup": False},
                       "logging": {"console": False}}, fh)
        code, _, err = self.run_cli("--config", p, "collect")
        self.assertEqual(code, 64)
        self.assertIn("snapshot_dir", err)

    def test_invalid_config_exit_64(self):
        p = os.path.join(self.tmp, "bad.json")
        with open(p, "w") as fh:
            fh.write('{"runner": {"nope": 1}}')
        code, _, err = self.run_cli("--config", p, "validate-config")
        self.assertEqual(code, 64)
        self.assertIn("runner.nope", err)

    def test_preflight_and_discover_commands(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        code, out, _ = self.run_cli("--config", self.cfg([path]), "preflight", "--format", "json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["result"], "ready")
        code, out, _ = self.run_cli("--config", self.cfg([path]), "discover")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["queue_managers"][0]["name"], "QM1")

    def test_logs_and_audit_files_are_structured_json(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        self.run_cli("--config", self.cfg([path]), "collect")
        with open(os.path.join(self.tmp, "log", "app.log")) as fh:
            lines = [json.loads(x) for x in fh if x.strip()]
        events = {l["event"] for l in lines}
        self.assertTrue({"collect_started", "command_finished", "collect_finished"} <= events)
        self.assertTrue(all("ts" in l and "level" in l and l["run_id"] for l in lines))
        with open(os.path.join(self.tmp, "log", "audit.jsonl")) as fh:
            audit = [json.loads(x) for x in fh if x.strip()]
        self.assertEqual({a["tool"] for a in audit}, {"dspmq", "dspmqver"})
        self.assertTrue(all(a["argv"][0].startswith(path) for a in audit))

    def test_only_read_only_tools_ever_run(self):
        path, _ = standard_install(self.fake, {"QM1": "Running"})
        self.run_cli("--config", self.cfg([path]), "collect")
        self.run_cli("--config", self.cfg([path]), "preflight")
        self.assertTrue({c[0] for c in self.fake.calls(path)} <= {"dspmq", "dspmqver"})

    def test_one_crashing_queue_manager_does_not_stop_the_run(self):
        from unittest import mock
        import mqhealth.app as app
        path, _ = standard_install(self.fake, {"QM1": "Running", "QM2": "Running"})
        real = app.collect_qmgr_state

        def flaky(runner, qm, allowlist=None):
            if qm.name == "QM1":
                raise RuntimeError("simulated bug")
            return real(runner, qm, allowlist)

        with mock.patch.object(app, "collect_qmgr_state", flaky):
            code, _, _ = self.run_cli("--config", self.cfg([path]), "collect")
        self.assertEqual(code, 3)
        snap, _ = self.snapshot()
        by = {q["name"]: q["findings"][0] for q in snap["queue_managers"]}
        self.assertEqual(by["QM1"]["reason"], "INTERNAL_ERROR")
        self.assertEqual(by["QM2"]["status"], "OK")


if __name__ == "__main__":
    unittest.main()
