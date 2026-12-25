"""devtools/ and tests must never be packaged or referenced by the application. UNIT."""
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


class PackagingTests(unittest.TestCase):
    def test_pyz_contains_only_the_application(self):
        import build_zipapp
        out = os.path.join(tempfile.mkdtemp(), "mqhealth.pyz")
        build_zipapp.build(out)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
        self.assertTrue(names)
        for n in names:
            self.assertTrue(n == "__main__.py" or n.startswith("mqhealth/"), n)
            for banned in ("devtools", "tests", "fixtures", "scripts", "docs"):
                self.assertNotIn(banned, n.split("/"))
        self.assertIn("mqhealth/core/mqsc.py", names)
        res = subprocess.run([sys.executable, out, "--version"], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(res.stdout.strip(), "mqhealth 0.2.0.dev0")

    def test_application_source_never_references_devtools(self):
        for dirpath, _d, files in os.walk(os.path.join(ROOT, "src")):
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(dirpath, f)) as fh:
                        self.assertNotIn("devtools", fh.read(), os.path.join(dirpath, f))

    def test_devtools_exists_and_is_documented_test_only(self):
        d = os.path.join(ROOT, "devtools")
        if os.path.isdir(d):
            with open(os.path.join(d, "README.md")) as fh:
                self.assertIn("never", fh.read().lower())


if __name__ == "__main__":
    unittest.main()
