"""MQSC response parser tests.

LIVE   = fixtures from real IBM MQ 9.4.0.17 (QMSTATUS full output; LSSTATUS not-found as pasted).
SYNTH  = hand-made strings that test the tokenizer/structure only; they are NOT claims about MQ output.
PENDING = cases that need the m0_capture.txt file (not received); skipped, never invented.
"""
import os
import unittest

from mqhealth.core.mqsc import (MESSAGE_CLASSES, CommandStatus, execute_mqsc, parse_runmqsc_output,
                                tokenize_attributes)
from mqhealth.core.models import QueueManagerRef, Reason

from tests.helpers import FakeMQTestCase, make_config, make_runner

HERE = os.path.join(os.path.dirname(__file__), "fixtures")


def read(name):
    with open(os.path.join(HERE, name)) as fh:
        return fh.read()


QMSTATUS = read("live_mq_9.4.0.17_runmqsc_display_qmstatus.txt")
LS_NOT_FOUND = read("live_mq_9.4.0.17_runmqsc_lsstatus_not_found.txt")
SENT_QMSTATUS = ["DISPLAY QMSTATUS"]
SENT_LS = ["DISPLAY LSSTATUS(NO.SUCH.LISTENER)"]


class LiveParsingTests(unittest.TestCase):
    def test_live_qmstatus_success(self):
        r = parse_runmqsc_output(QMSTATUS, SENT_QMSTATUS)
        self.assertTrue(r.complete, r.problems)
        self.assertEqual((r.queue_manager, r.commands_read), ("QM1", 1))
        c = r.commands[0]
        self.assertEqual((c.index, c.command_text, c.status), (1, "DISPLAY QMSTATUS", CommandStatus.OBJECTS))
        self.assertEqual(c.message_ids, ["AMQ8705I"])
        self.assertEqual(c.objects, [{"QMNAME": "QM1", "TYPE": "QMGR", "STATUS": "RUNNING"}])

    def test_live_named_listener_not_found_is_a_per_command_result_not_a_session_failure(self):
        r = parse_runmqsc_output(LS_NOT_FOUND, SENT_LS)
        self.assertTrue(r.complete, r.problems)
        c = r.commands[0]
        self.assertEqual(c.status, CommandStatus.NOT_FOUND)
        self.assertEqual(c.message_ids, ["AMQ8147E"])
        self.assertIsNone(c.index)                        # the pasted capture has no "1 :" echo prefix

    def test_completeness_property_every_strict_prefix_is_incomplete(self):
        for text, sent in ((QMSTATUS, SENT_QMSTATUS), (LS_NOT_FOUND, SENT_LS)):
            body = text.rstrip()
            for cut in range(0, len(body)):
                r = parse_runmqsc_output(body[:cut], sent)
                self.assertFalse(r.complete, "prefix of length %d wrongly complete: %r" % (cut, body[:cut][-40:]))
            self.assertTrue(parse_runmqsc_output(body, sent).complete)

    def test_wrong_number_of_commands_sent_is_incomplete(self):
        self.assertFalse(parse_runmqsc_output(QMSTATUS, SENT_QMSTATUS + ["DISPLAY QMGR QMNAME"]).complete)
        self.assertFalse(parse_runmqsc_output(QMSTATUS, []).complete)

    def test_empty_and_garbage_are_never_complete_and_never_success(self):
        for text in ("", "\n\n", "garbage", "AMQ8705I: no trailer\n   QMNAME(QM1)"):
            r = parse_runmqsc_output(text, SENT_QMSTATUS)
            self.assertFalse(r.complete)
            self.assertTrue(all(c.status != CommandStatus.OBJECTS or not r.complete for c in r.commands))


class MessageClassTableTests(unittest.TestCase):
    """The id table is USER-REPORTED from the capture; these tests pin the table, not MQ output."""

    def test_table_matches_the_reported_distinctions(self):
        self.assertEqual(MESSAGE_CLASSES["AMQ8147E"], CommandStatus.NOT_FOUND)
        self.assertEqual(MESSAGE_CLASSES["AMQ8420I"], CommandStatus.NO_MATCH)
        self.assertEqual(MESSAGE_CLASSES["AMQ8405I"], CommandStatus.SYNTAX_ERROR)
        self.assertEqual(MESSAGE_CLASSES["AMQ8426I"], CommandStatus.SYNTAX_ERROR)
        self.assertEqual(MESSAGE_CLASSES["AMQ8146E"], CommandStatus.QMGR_NOT_AVAILABLE)

    def test_unknown_error_ids_are_errors_not_success(self):
        # SYNTH: an unknown id with severity E, in the observed block layout
        text = "     1 : DISPLAY QMSTATUS\nAMQ9999E: made-up error.\nOne MQSC command read.\nNo commands have a syntax error.\nOne valid MQSC command could not be processed.\n"
        r = parse_runmqsc_output(text, SENT_QMSTATUS)
        self.assertEqual(r.commands[0].status, CommandStatus.ERROR)

    def test_block_with_no_message_is_unparsed_not_ok(self):
        text = "     1 : DISPLAY QMSTATUS\nOne MQSC command read.\nNo commands have a syntax error.\nAll valid MQSC commands were processed.\n"
        r = parse_runmqsc_output(text, SENT_QMSTATUS)
        self.assertEqual(r.commands[0].status, CommandStatus.UNPARSED)
        self.assertFalse(r.complete)


class TokenizerTests(unittest.TestCase):
    """SYNTH: tokenizer behaviour on made-up attribute strings."""

    def test_empty_quoted_nested_and_spaced_values(self):
        pairs, left = tokenize_attributes("QMNAME(QM1)   DESCR('a (b) ''c''')  X()  Y(a b)")
        self.assertEqual(pairs, [("QMNAME", "QM1"), ("DESCR", "'a (b) ''c'''"), ("X", ""), ("Y", "a b")])
        self.assertEqual(left, [])

    def test_unbalanced_value_is_kept_as_fragment_never_guessed(self):
        pairs, left = tokenize_attributes("A(1) B(2 C(3")
        self.assertEqual(pairs, [("A", "1")])
        self.assertTrue(left)

    def test_duplicate_keys_are_recorded(self):
        text = "     1 : DISPLAY QMSTATUS\nAMQ8705I: Display.\n   A(1) A(2)\nOne MQSC command read.\nNo commands have a syntax error.\nAll valid MQSC commands were processed.\n"
        m = parse_runmqsc_output(text, SENT_QMSTATUS).commands[0].messages[0]
        self.assertEqual((m.attributes["A"], m.duplicate_keys), ("2", ["A"]))


class ExecuteMqscTests(FakeMQTestCase):
    def go(self, behaviour, statements=("DISPLAY QMSTATUS",)):
        path = self.fake.installation("I", {"runmqsc *": dict(behaviour, read_stdin=True)})
        cfg = make_config(self.tmp, bootstrap=[path])
        runner, allow, _ = make_runner(cfg)
        return execute_mqsc(runner, allow, QueueManagerRef("QM1", inst_path=path), list(statements), "test")

    def test_complete_success(self):
        ex = self.go({"stdout": QMSTATUS, "exit": 0})
        self.assertIsNone(ex.failure)
        self.assertEqual(ex.response.commands[0].status, CommandStatus.OBJECTS)

    def test_rc10_with_not_found_is_not_a_failure(self):
        ex = self.go({"stdout": LS_NOT_FOUND, "exit": 10}, ["DISPLAY LSSTATUS(NO.SUCH.LISTENER)"])
        self.assertIsNone(ex.failure)
        self.assertEqual(ex.response.commands[0].status, CommandStatus.NOT_FOUND)

    def test_cut_off_output_is_incomplete_failure(self):
        ex = self.go({"stdout": QMSTATUS.rstrip()[:-30], "exit": 0})
        self.assertEqual(ex.failure[0], Reason.INCOMPLETE_OUTPUT)

    def test_runner_cap_surfaces_as_output_truncated(self):
        path = self.fake.installation("I", {"runmqsc *": {"stdout": QMSTATUS, "read_stdin": True}})
        cfg = make_config(self.tmp, bootstrap=[path], extra={"runner": {"max_output_bytes": 100}})
        runner, allow, _ = make_runner(cfg)
        ex = execute_mqsc(runner, allow, QueueManagerRef("QM1", inst_path=path), ["DISPLAY QMSTATUS"], "t")
        self.assertEqual(ex.failure[0], Reason.OUTPUT_TRUNCATED)

    def test_disallowed_statement_never_reaches_a_process(self):
        from mqhealth.core.errors import CommandNotAllowed
        with self.assertRaises(CommandNotAllowed):
            self.go({"stdout": QMSTATUS}, ["DISPLAY CONN(*)"])


@unittest.skip("PENDING: needs m0_capture.txt (not received) - multi-command session with one failing command")
class PendingMultiCommandTests(unittest.TestCase):
    def test_per_command_isolation_in_a_real_multi_command_session(self):
        pass


@unittest.skip("PENDING: needs m0_capture.txt - AMQ8420I no-status reply, AMQ8405I/AMQ8426I syntax errors, AMQ8146E rc=20, long QLOCAL listing")
class PendingLiveCaptureTests(unittest.TestCase):
    def test_remaining_live_fixtures(self):
        pass


@unittest.skip("UNVERIFIED: an empty wildcard DISPLAY LSSTATUS(*) reply has not been captured; its id/text must not be invented")
class UnverifiedEmptyWildcardLsstatus(unittest.TestCase):
    def test_empty_wildcard_lsstatus(self):
        pass


if __name__ == "__main__":
    unittest.main()
