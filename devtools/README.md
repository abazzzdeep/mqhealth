# devtools - TEST-ONLY helpers

Everything here is for capturing real IBM MQ output from a **disposable test container** and for building test
fixtures. These scripts are **never packaged** into `mqhealth.pyz`, **never executed or referenced** by the
monitoring application, and must never be run against production. (Enforced by `tests/test_packaging.py`.)

`capture_m0.sh` runs read-only `DISPLAY` statements through `docker exec ... runmqsc` and writes the raw output
and exit codes to a file you can attach for review.
