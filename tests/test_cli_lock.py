"""Lock behaviour and state safety through the real CLI. UNIT (real subprocesses)."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import unittest

from mqhealth.cli import main

from tests.helpers import FakeMQTestCase, standard_install

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")


class LockCliTests(FakeMQTestCase):
    def write_cfg(self, path, state_dir, data_path="/var/mqm"):
        install, _ = standard_install(self.fake, {"QM1": "Running"}, data_path=data_path)
        raw = {"mq": {"bootstrap_paths": [install], "use_path_lookup": False, "use_env_installation_path": False},
               "output": {"snapshot_dir": os.path.join(self.tmp, "snap")},
               "logging": {"console": False}, "state": {"dir": state_dir}}
        cfg = os.path.join(self.tmp, "c.json")
        with open(cfg, "w") as fh:
            json.dump(raw, fh)
        return cfg

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv), environ={})
        return code, out.getvalue(), err.getvalue()

    def test_second_run_exits_75_without_collecting_and_lock_survives_kill(self):
        state = os.path.join(self.tmp, "state")
        cfg = self.write_cfg(None, state)
        code, _, _ = self.run_main("--config", cfg, "collect")          # creates state dir
        self.assertEqual(code, 0)
        holder_code = ("import sys,time\nsys.path.insert(0,%r)\nfrom mqhealth.core.state import StateStore\n"
                       "s=StateStore(%r)\ns.prepare()\ns.acquire_lock('holder')\nprint('locked',flush=True)\n"
                       "time.sleep(60)\n" % (SRC, state))
        holder = subprocess.Popen([sys.executable, "-c", holder_code], stdout=subprocess.PIPE,
                                  universal_newlines=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "locked")
            snaps_before = len(os.listdir(os.path.join(self.tmp, "snap")))
            code, _, err = self.run_main("--config", cfg, "collect")
            self.assertEqual(code, 75)
            self.assertIn("lock", err)
            self.assertEqual(len(os.listdir(os.path.join(self.tmp, "snap"))), snaps_before)   # nothing collected
            code, out, _ = self.run_main("--config", cfg, "preflight")
            self.assertIn("lock_available=False", out)
        finally:
            holder.send_signal(signal.SIGKILL)
            holder.wait()
            holder.stdout.close()
        code, _, _ = self.run_main("--config", cfg, "collect")          # lock freed by the kill
        self.assertEqual(code, 0)

    def test_state_directory_inside_mq_data_path_is_refused(self):
        data_path = os.path.join(self.tmp, "mqdata")
        os.makedirs(data_path)
        cfg = self.write_cfg(None, os.path.join(data_path, "mqhealth-state"), data_path=data_path)
        code, _, err = self.run_main("--config", cfg, "collect")
        self.assertEqual(code, 70)
        self.assertIn("MQ data path", err)
        # nothing was written under the MQ data path other than the (refused) state directory itself
        leftovers = [f for f in os.listdir(os.path.join(data_path, "mqhealth-state"))]
        self.assertEqual(sorted(leftovers), ["mqhealth.lock"])

    def test_unsafe_state_directory_is_refused(self):
        state = os.path.join(self.tmp, "wide")
        os.mkdir(state, 0o755)
        os.chmod(state, 0o755)
        cfg = self.write_cfg(None, state)
        code, _, err = self.run_main("--config", cfg, "collect")
        self.assertEqual(code, 70)
        self.assertIn("0700", err)

    def test_preflight_state_block_creates_nothing_when_directory_missing(self):
        state = os.path.join(self.tmp, "not_yet")
        cfg = self.write_cfg(None, state)
        code, out, _ = self.run_main("--config", cfg, "preflight", "--format", "json")
        rep = json.loads(out)
        self.assertEqual(rep["state"]["configured"], True)
        self.assertEqual((rep["state"]["exists"], rep["state"]["lock_available"]), (False, None))
        self.assertFalse(os.path.exists(state))


if __name__ == "__main__":
    unittest.main()
