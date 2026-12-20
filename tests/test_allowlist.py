import unittest

from mqhealth.core.allowlist import Allowlist, validate_mqsc
from mqhealth.core.errors import CommandNotAllowed


class AllowlistTests(unittest.TestCase):
    def setUp(self):
        self.a = Allowlist()

    def ok(self, tool, args, stdin=None):
        self.a.check(tool, args, stdin)

    def bad(self, tool, args, stdin=None):
        with self.assertRaises(CommandNotAllowed):
            self.a.check(tool, args, stdin)

    def test_permitted_read_only_commands(self):
        self.ok("dspmq", ["-o", "all"])
        self.ok("dspmq", ["-m", "QM1.TEST", "-o", "all"])
        self.ok("dspmq", ["-x"])
        self.ok("dspmqver", ["-i"])
        self.ok("dspmqver", [])
        self.ok("runmqsc", ["QM1"], "DISPLAY QMSTATUS\n")
        self.ok("runmqsc", ["QM1"], "DIS QLOCAL(*) CURDEPTH MAXDEPTH\nDISPLAY CHSTATUS(*) ALL;\n")

    def test_operational_and_destructive_tools_are_rejected(self):
        for tool in ["strmqm", "endmqm", "crtmqm", "dltmqm", "setmqaut", "runmqakm", "rm", "sh", "bash",
                     "dmpmqcfg", "amqsput", "runmqchl", "rcrmqobj", "setmqinst"]:
            self.bad(tool, ["QM1"])

    def test_tool_must_be_a_bare_name(self):
        self.bad("/opt/mqm/bin/dspmq", ["-o", "all"])
        self.bad("../bin/dspmq", [])
        self.bad("", [])
        self.bad("..", [])

    def test_unlisted_arguments_are_rejected(self):
        self.bad("dspmq", ["-c"])                     # not needed, so not permitted
        self.bad("dspmq", ["-o", "bogus"])
        self.bad("dspmq", ["-m"])
        self.bad("dspmq", ["-m", "QM1;rm -rf /"])
        self.bad("dspmq", ["-m", "$(id)"])
        self.bad("dspmq", ["-m", "A" * 49])
        self.bad("dspmqver", ["-f", "abc"])
        self.bad("dspmqver", ["--bogus"])
        self.bad("dspmq", "-o all")                   # must be a list

    def test_stdin_only_allowed_for_runmqsc(self):
        self.bad("dspmq", ["-o", "all"], "anything")
        self.bad("dspmqver", [], "anything")
        self.bad("runmqsc", ["QM1"], None)

    def test_runmqsc_rejects_everything_but_display(self):
        for stmt in [
            "ALTER QMGR DESCR('x')", "DEFINE QLOCAL(X)", "DELETE QLOCAL(X)", "CLEAR QLOCAL(X)",
            "STOP CHANNEL(X)", "START CHANNEL(X)", "RESET CHANNEL(X)", "PURGE QLOCAL(X)",
            "REFRESH CLUSTER(*)", "RESOLVE CHANNEL(X)", "SET AUTHREC PROFILE(X)", "PING QMGR",
        ]:
            with self.assertRaises(CommandNotAllowed, msg=stmt):
                validate_mqsc(stmt + "\n")

    def test_runmqsc_rejects_statement_chaining_and_continuation(self):
        for text in [
            "DISPLAY QMGR; DELETE QLOCAL(X)",
            "DISPLAY QMGR;DELETE QLOCAL(X);",
            "DISPLAY QMGR\nCLEAR QLOCAL(X)",
            "DISPLAY QLOCAL(X) +\nDELETE QLOCAL(X)",
            "DISPLAY QLOCAL(X) -\nDELETE QLOCAL(X)",
            "DISPLAY QMGR\x00",
            "DISPLAYQMGR",
            "DISPLAY",
            "",
            "   \n  ",
            "* comment only",
        ]:
            with self.assertRaises(CommandNotAllowed, msg=repr(text)):
                validate_mqsc(text)

    def test_runmqsc_options_and_bad_names_rejected(self):
        self.bad("runmqsc", ["-f", "script.mqsc", "QM1"], "DISPLAY QMGR")
        self.bad("runmqsc", ["-m", "QM1", "QM2"], "DISPLAY QMGR")
        self.bad("runmqsc", ["QM1;id"], "DISPLAY QMGR")
        self.bad("runmqsc", [], "DISPLAY QMGR")


if __name__ == "__main__":
    unittest.main()
