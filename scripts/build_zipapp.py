#!/usr/bin/env python3
"""Build dist/mqhealth.pyz - a single-file, dependency-free executable archive.

Usage:  python3 scripts/build_zipapp.py [output_path]
Run it on the target with:  python3 mqhealth.pyz <command>
"""
import os
import shutil
import sys
import tempfile
import zipapp

MAIN = "import sys\nfrom mqhealth.cli import main\nsys.exit(main())\n"


def build(output):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = os.path.join(root, "src", "mqhealth")
    stage = tempfile.mkdtemp(prefix="mqhealth_pyz_")
    try:
        shutil.copytree(src, os.path.join(stage, "mqhealth"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        with open(os.path.join(stage, "__main__.py"), "w") as fh:
            fh.write(MAIN)
        os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
        zipapp.create_archive(stage, output, interpreter="/usr/bin/env python3")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return output


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist", "mqhealth.pyz")
    print(build(out))
