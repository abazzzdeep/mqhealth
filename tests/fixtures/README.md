# Fixtures

- `live_mq_9.4.0.17_*` : captured verbatim from a real IBM MQ 9.4.0.17 (Developer, LTS) container. Do not edit.
  - `live_mq_9.4.0.17_runmqsc_*.txt` came from `devtools/capture_m0.sh` plus one separate listener capture
    (2026-12-29). `runmqsc` stdout was captured with stderr merged (`2>&1`) and the trailing `rc=` line was
    removed from each file; the command(s) and exit code of each are in
    `live_mq_9.4.0.17_runmqsc_capture_meta.json`.
  - `runmqsc_lsstatus_not_found.txt` is the earlier inline paste (no header, no `1 :` echo prefix);
    `runmqsc_lsstatus_not_found_full.txt` is the same event captured completely.
  - Never captured, so not present: an empty wildcard `DISPLAY LSSTATUS(*)` reply (UNVERIFIED).
- `phase1_v0.1.0_example_config.json` : copy of the v0.1.0 example configuration (compatibility test).
- Anything not named `live_...` is synthetic and must be labelled so in the test that uses it.
