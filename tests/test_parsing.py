import unittest

from mqhealth.discovery.parsing import parse_dspmq_output, parse_dspmqver_output, parse_keyed_line

LINE = ("QMNAME(QM1)                         STATUS(Running as standby) DEFAULT(yes) "
        "STANDBY(Permitted) INSTNAME(Installation1) INSTPATH(/opt/mqm) INSTVER(9.4.0.0)")


class ParsingTests(unittest.TestCase):
    def test_keyed_line(self):
        d = parse_keyed_line(LINE)
        self.assertEqual(d["QMNAME"], "QM1")
        self.assertEqual(d["STATUS"], "Running as standby")
        self.assertEqual(d["INSTPATH"], "/opt/mqm")

    def test_dspmq_output_records_and_unparsed(self):
        recs, bad = parse_dspmq_output(LINE + "\n\nnot a record\nQMNAME(QM2 STATUS(Running\n")
        self.assertEqual([r["QMNAME"] for r in recs], ["QM1"])
        self.assertEqual(len(bad), 2)

    def test_dspmq_empty(self):
        self.assertEqual(parse_dspmq_output(""), ([], []))

    def test_dspmqver_single_and_multi_block(self):
        one = "Name:        IBM MQ\nVersion:     9.4.0.0\nO/S:         Linux 5.14: x\nInstPath:    /opt/mqm\n"
        recs = parse_dspmqver_output(one)
        self.assertEqual(recs[0]["O/S"], "Linux 5.14: x")
        multi = one + "\nName:        IBM MQ\nInstPath:    /opt/mqm2\n"
        self.assertEqual([r["InstPath"] for r in parse_dspmqver_output(multi)], ["/opt/mqm", "/opt/mqm2"])
        # repeated Name without blank line still splits
        glued = "Name: IBM MQ\nInstPath: /a\nName: IBM MQ\nInstPath: /b\n"
        self.assertEqual(len(parse_dspmqver_output(glued)), 2)

    def test_dspmqver_garbage(self):
        self.assertEqual(parse_dspmqver_output("!!!\n???\n"), [])


if __name__ == "__main__":
    unittest.main()
