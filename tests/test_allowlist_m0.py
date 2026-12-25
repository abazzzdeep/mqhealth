"""M0 allowlist tests: DISPLAY object whitelist, df policy, runmqakm rejected. UNIT."""
import unittest

from mqhealth.core.allowlist import ALLOWED_MQSC_OBJECTS, Allowlist, validate_mqsc
from mqhealth.core.errors import CommandNotAllowed
from mqhealth.core.runner import CommandRequest

from tests.helpers import FakeMQTestCase, make_config, make_runner


class MqscWhitelistTests(unittest.TestCase):
    def test_every_approved_object_is_accepted(self):
        for obj in sorted(ALLOWED_MQSC_OBJECTS):
            validate_mqsc("DISPLAY %s(*)\n" % obj)
            validate_mqsc("display %s\n" % obj.lower())
        validate_mqsc("DISPLAY QSTATUS(Q1) CURDEPTH IPPROCS OPPROCS UNCOM MSGAGE\n")
        validate_mqsc("DISPLAY CHSTATUS(*) SAVED\n")

    def test_whitelist_is_a_fixed_code_constant(self):
        self.assertIsInstance(ALLOWED_MQSC_OBJECTS, frozenset)
        self.assertEqual(ALLOWED_MQSC_OBJECTS, frozenset([
            "QMGR", "QMSTATUS", "QLOCAL", "QUEUE", "QSTATUS", "CHANNEL", "CHSTATUS",
            "LISTENER", "LSSTATUS", "CLUSQMGR"]))

    def test_unapproved_objects_and_abbreviations_are_rejected(self):
        for stmt in ["DISPLAY CONN(*)", "DISPLAY CHLAUTH(*)", "DISPLAY AUTHREC", "DISPLAY SUB(*)",
                     "DISPLAY TOPIC(*)", "DISPLAY NAMELIST(*)", "DISPLAY PROCESS(*)", "DISPLAY QALIAS(*)",
                     "DISPLAY QREMOTE(*)", "DISPLAY SVSTATUS(*)", "DISPLAY NOSUCHOBJECT",
                     "DIS Q(*)", "DISPLAY QL(*)", "DIS CHS(*)", "DISPLAY CHL(*)", "DISPLAY QS(*)",
                     "DISPLAY LS(*)", "DISPLAY QMSTATU", "DISPLAY QLOCALS(*)"]:
            with self.assertRaises(CommandNotAllowed, msg=stmt):
                validate_mqsc(stmt + "\n")

    def test_qstatus_type_parameter_rejected(self):
        for stmt in ["DISPLAY QSTATUS(*) TYPE(HANDLE)", "display qstatus(q) type ( queue )"]:
            with self.assertRaises(CommandNotAllowed, msg=stmt):
                validate_mqsc(stmt)

    def test_chaining_and_non_display_still_rejected_with_good_keywords(self):
        for stmt in ["DISPLAY QMGR; DELETE QLOCAL(X)", "DISPLAY QLOCAL(X)\nCLEAR QLOCAL(X)",
                     "DISPLAY QLOCAL(X) +\nDEFINE QLOCAL(Y)", "ALTER QMGR DESCR('x')"]:
            with self.assertRaises(CommandNotAllowed, msg=stmt):
                validate_mqsc(stmt + "\n")


class DfAndAkmTests(unittest.TestCase):
    def setUp(self):
        self.a = Allowlist()

    def ok(self, args):
        self.a.check("df", args, None)

    def bad(self, args, stdin=None):
        with self.assertRaises(CommandNotAllowed, msg=repr(args)):
            self.a.check("df", args, stdin)

    def test_df_accepts_only_fixed_flags_and_absolute_paths(self):
        self.ok(["-P", "-k", "/"])
        self.ok(["-P", "-i", "/var/mqm/qmgrs/QM1"])
        self.ok(["-P", "-k", "/mnt/mqm/data_1.x@a+b=c:d,e-f"])

    def test_df_rejections(self):
        for args in [["-k", "/"], ["-P", "/"], ["-P", "-h", "/"], ["-P", "-a", "/"], ["-P", "-k"],
                     ["-P", "-k", "relative/path"], ["-P", "-k", "/a/../b"], ["-P", "-k", "/.."],
                     ["-P", "-k", "-/x"], ["-P", "-k", "--version"], ["-P", "-k", "/a b"],
                     ["-P", "-k", "/a\nb"], ["-P", "-k", "/a\x00b"], ["-P", "-k", "/a;rm"],
                     ["-P", "-k", "/a$(id)"], ["-P", "-k", "/a`id`"], ["-P", "-k", "/" + "a" * 5000],
                     ["-P", "-k", "/a", "/b"], ["-P", "-k", ""], ["-P", "-k", "~/x"], []]:
            self.bad(args)
        self.bad(["-P", "-k", "/"], stdin="data")

    def test_runmqakm_is_rejected_in_every_form(self):
        for args in [["-cert", "-list", "-db", "/k.kdb", "-stashed"],
                     ["-cert", "-details", "-label", "x", "-db", "/k.kdb", "-stashed", "-rfc3339"],
                     ["-cert", "-list"], ["-keydb", "-create"], ["-cert", "-add"], ["-pw", "x"], []]:
            for stdin in (None, "pw\n"):
                with self.assertRaises(CommandNotAllowed):
                    self.a.check("runmqakm", args, stdin)


class RejectedBeforeProcessTests(FakeMQTestCase):
    def test_nothing_executes_for_rejected_requests(self):
        path = self.fake.installation("I", {"runmqsc *": {"read_stdin": True}, "df *": {}}, ("runmqsc", "df", "runmqakm"))
        runner, _a, au = make_runner(make_config(self.tmp, bootstrap=[path]))
        bad = [CommandRequest("runmqsc", ["QM1"], installation_path=path, stdin_text="DISPLAY CONN(*)\n"),
               CommandRequest("runmqsc", ["QM1"], installation_path=path, stdin_text="DIS Q(*)\n"),
               CommandRequest("df", ["-P", "-k", "../x"], installation_path=path),
               CommandRequest("runmqakm", ["-cert", "-list"], installation_path=path)]
        for req in bad:
            with self.assertRaises(CommandNotAllowed):
                runner.run(req)
        self.assertEqual(self.fake.calls(path), [])
        self.assertEqual([r["outcome"] for r in au.records], ["REJECTED"] * 4)


if __name__ == "__main__":
    unittest.main()
