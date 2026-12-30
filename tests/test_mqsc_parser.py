"""MQSC response parser tests.

LIVE   = fixtures captured verbatim from a real IBM MQ 9.4.0.17 Developer LTS container (see
         tests/fixtures/live_mq_9.4.0.17_runmqsc_capture_meta.json for the command and exit code of each).
SYNTH  = hand-made strings that test the tokenizer/structure only; they are NOT claims about MQ output.
UNVERIFIED = cases for which nothing was captured; skipped, never invented.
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
    """The id table is now backed by LIVE captures (LiveCaptureTests); these tests pin the table itself."""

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


def live(name):
    return read("live_mq_9.4.0.17_runmqsc_%s.txt" % name)


def meta():
    import json
    with open(os.path.join(HERE, "live_mq_9.4.0.17_runmqsc_capture_meta.json")) as fh:
        return json.load(fh)


def _sent(commands):
    # the capture meta stores multi-command sessions joined with a space before each DISPLAY
    parts = commands.split(" DISPLAY ")
    return [parts[0]] + ["DISPLAY " + p for p in parts[1:]]


class LiveCaptureTests(unittest.TestCase):
    """LIVE: every real capture parses completely and classifies as observed."""

    def parse(self, name):
        m = meta()["live_mq_9.4.0.17_runmqsc_%s.txt" % name]
        return parse_runmqsc_output(live(name), _sent(m["commands"])), m

    def test_every_capture_with_a_full_trailer_is_complete(self):
        for fn, m in sorted(meta().items()):
            if "QM2_stopped" in fn:
                continue
            with open(os.path.join(HERE, fn)) as fh:
                r = parse_runmqsc_output(fh.read(), _sent(m["commands"]))
            self.assertTrue(r.complete, (fn, r.problems))

    def test_multi_command_session_with_defclxq(self):
        r, _ = self.parse("multi_qmstatus_defclxq")
        self.assertEqual(r.commands_read, 2)
        self.assertEqual([c.status for c in r.commands], [CommandStatus.OBJECTS] * 2)
        self.assertEqual(r.commands[1].message_ids, ["AMQ8408I"])
        self.assertEqual(r.commands[1].objects, [{"QMNAME": "QM1", "DEFCLXQ": "SCTQ"}])

    def test_multi_command_isolation_one_not_found_does_not_affect_the_others(self):
        r, m = self.parse("multi_with_not_found")
        self.assertEqual(m["rc"], 10)
        self.assertEqual([c.status for c in r.commands],
                         [CommandStatus.OBJECTS, CommandStatus.NOT_FOUND, CommandStatus.OBJECTS])
        self.assertEqual([c.index for c in r.commands], [1, 2, 3])
        self.assertEqual(r.commands[0].objects[0]["STATUS"], "RUNNING")
        self.assertEqual(r.commands[2].objects, [{"QMNAME": "QM1"}])

    def test_full_queue_listing_including_wrapped_lines(self):
        r, _ = self.parse("qlocal_all")
        objs = r.commands[0].objects
        self.assertEqual(len(objs), live("qlocal_all").count("AMQ8409I"))
        self.assertEqual(len(objs), 50)
        self.assertEqual({tuple(sorted(o)) for o in objs}, {("CURDEPTH", "MAXDEPTH", "QUEUE", "TYPE", "USAGE")})
        self.assertEqual(len({o["QUEUE"] for o in objs}), 50)
        by = {o["QUEUE"]: o for o in objs}
        # attributes that MQ wrapped onto following lines are still attached to the right queue
        self.assertEqual(by["SYSTEM.ADMIN.TRACE.ACTIVITY.QUEUE"]["MAXDEPTH"], "3000")
        self.assertEqual(by["SYSTEM.BROKER.INTER.BROKER.COMMUNICATIONS"]["CURDEPTH"], "0")
        self.assertEqual(by["SYSTEM.CLUSTER.REPOSITORY.QUEUE"]["CURDEPTH"], "2")
        self.assertEqual(by["SYSTEM.CLUSTER.TRANSMIT.QUEUE"]["USAGE"], "XMITQ")
        self.assertEqual(by["SYSTEM.AUTH.DATA.QUEUE"]["CURDEPTH"], "110")
        self.assertEqual(by["SYSTEM.AUTH.DATA.QUEUE"]["MAXDEPTH"], "999999999")
        self.assertFalse([m for m in r.commands[0].messages if m.duplicate_keys or m.unparsed_fragments])

    def test_named_queue_not_found(self):
        r, m = self.parse("qlocal_not_found")
        self.assertEqual((m["rc"], r.commands[0].status, r.commands[0].message_ids),
                         (10, CommandStatus.NOT_FOUND, ["AMQ8147E"]))

    def test_no_channel_status_is_no_match_not_not_found(self):
        r, m = self.parse("chstatus_none")
        self.assertEqual((m["rc"], r.commands[0].status, r.commands[0].message_ids),
                         (10, CommandStatus.NO_MATCH, ["AMQ8420I"]))
        self.assertEqual(r.commands[0].objects, [])

    def test_channel_definitions(self):
        r, _ = self.parse("channel_chltype")
        objs = r.commands[0].objects
        self.assertEqual(len(objs), 13)
        self.assertEqual({o["CHANNEL"]: o["CHLTYPE"] for o in objs}["DEV.APP.SVRCONN"], "SVRCONN")

    def test_listener_status_and_definitions(self):
        r, _ = self.parse("lsstatus_running")
        self.assertEqual(r.commands[0].objects,
                         [{"LISTENER": "SYSTEM.LISTENER.TCP.1", "STATUS": "RUNNING", "PID": "932"}])
        r, _ = self.parse("listener_all")
        self.assertEqual([o["LISTENER"] for o in r.commands[0].objects],
                         ["SYSTEM.DEFAULT.LISTENER.TCP", "SYSTEM.LISTENER.TCP.1"])

    def test_listener_not_found_full_capture_has_header_and_echo(self):
        r, m = self.parse("lsstatus_not_found_full")
        self.assertEqual((m["rc"], r.queue_manager, r.commands[0].index), (10, "QM1", 1))
        self.assertEqual(r.commands[0].status, CommandStatus.NOT_FOUND)

    def test_syntax_error_is_classified_and_never_success(self):
        r, m = self.parse("syntax_error")
        c = r.commands[0]
        self.assertEqual((m["rc"], c.status, c.message_ids), (10, CommandStatus.SYNTAX_ERROR, ["AMQ8405I", "AMQ8426I"]))
        self.assertEqual(c.objects, [])          # the list of valid commands is not mistaken for objects
        self.assertIn("syntax error", r.trailer["syntax"])

    def test_stopped_queue_manager_is_never_complete_and_never_ok(self):
        text = live("QM2_stopped_qmgr_not_available")
        r = parse_runmqsc_output(text, ["DISPLAY QMSTATUS"])
        self.assertFalse(r.complete)
        self.assertEqual((r.queue_manager, r.commands_read), ("QM2", 0))
        self.assertEqual([c.status for c in r.commands], [CommandStatus.QMGR_NOT_AVAILABLE])
        self.assertEqual(meta()["live_mq_9.4.0.17_runmqsc_QM2_stopped_qmgr_not_available.txt"]["rc"], 20)

    def test_prefix_property_on_real_captures(self):
        # no cut-off copy of a real capture may ever be reported complete
        for name in ("multi_with_not_found", "syntax_error", "chstatus_none", "lsstatus_running"):
            m = meta()["live_mq_9.4.0.17_runmqsc_%s.txt" % name]
            body, sent = live(name).rstrip(), _sent(m["commands"])
            for cut in range(len(body)):
                self.assertFalse(parse_runmqsc_output(body[:cut], sent).complete, (name, cut))
            self.assertTrue(parse_runmqsc_output(body, sent).complete)
        body, sent = live("qlocal_all").rstrip(), ["DISPLAY QLOCAL(*) CURDEPTH MAXDEPTH USAGE"]
        for cut in list(range(0, len(body), 13)) + list(range(len(body) - 200, len(body))):
            self.assertFalse(parse_runmqsc_output(body[:cut], sent).complete, cut)
        self.assertTrue(parse_runmqsc_output(body, sent).complete)


class LiveExecuteMqscTests(FakeMQTestCase):
    """LIVE text fed through the real runner (fake runmqsc script that replays the capture)."""

    def go(self, name, rc):
        m = meta()["live_mq_9.4.0.17_runmqsc_%s.txt" % name]
        path = self.fake.installation("I", {"runmqsc *": {"stdout": live(name), "exit": rc, "read_stdin": True}})
        cfg = make_config(self.tmp, bootstrap=[path])
        runner, allow, _ = make_runner(cfg)
        return execute_mqsc(runner, allow, QueueManagerRef("QM1", inst_path=path), _sent(m["commands"]), "t")

    def test_rc10_not_found_no_match_and_syntax_error_are_per_command_not_session_failures(self):
        for name, status in (("qlocal_not_found", CommandStatus.NOT_FOUND), ("chstatus_none", CommandStatus.NO_MATCH)):
            ex = self.go(name, 10)
            self.assertIsNone(ex.failure, name)
            self.assertEqual(ex.response.commands[0].status, status)

    def test_the_command_that_produced_the_syntax_error_capture_can_never_be_sent_by_mqhealth(self):
        # the capture used DISPLAY NOSUCHOBJECT; the object whitelist rejects it before any process starts,
        # so this reply cannot occur in production unless a future collector sends a malformed command
        from mqhealth.core.errors import CommandNotAllowed
        with self.assertRaises(CommandNotAllowed):
            self.go("syntax_error", 10)

    def test_rc10_multi_command_keeps_the_good_results(self):
        ex = self.go("multi_with_not_found", 10)
        self.assertIsNone(ex.failure)
        self.assertEqual([c.status for c in ex.response.commands],
                         [CommandStatus.OBJECTS, CommandStatus.NOT_FOUND, CommandStatus.OBJECTS])

    def test_rc20_stopped_queue_manager_is_a_failure_with_the_specific_reason(self):
        ex = self.go("QM2_stopped_qmgr_not_available", 20)
        self.assertIsNotNone(ex.failure)
        self.assertEqual(ex.failure[0], Reason.QMGR_NOT_AVAILABLE)
        self.assertIsNone(ex.response)

    def test_rc0_with_the_stopped_text_would_still_not_be_success(self):
        # SYNTH exit code (MQ really returned 20): proves the parser alone never reports it as OK
        ex = self.go("QM2_stopped_qmgr_not_available", 0)
        self.assertIsNotNone(ex.failure)
        self.assertEqual(ex.failure[0], Reason.INCOMPLETE_OUTPUT)


@unittest.skip("UNVERIFIED: an empty wildcard DISPLAY LSSTATUS(*) reply has not been captured; its id/text must not be invented")
class UnverifiedEmptyWildcardLsstatus(unittest.TestCase):
    def test_empty_wildcard_lsstatus(self):
        pass


if __name__ == "__main__":
    unittest.main()
