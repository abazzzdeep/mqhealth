# Fixtures

- `live_mq_9.4.0.17_*` : captured from a real IBM MQ 9.4.0.17 (Developer, LTS) container. Do not edit.
  - `runmqsc_lsstatus_not_found.txt` was pasted inline by the project owner (header and command index
    are absent in the paste; reported exit code 10). The full capture files m0_capture.txt and
    m0_listener_nomatch.txt had NOT been received when this was written.
- `phase1_v0.1.0_example_config.json` : copy of the v0.1.0 example configuration (compatibility test).
- Anything not named `live_...` is synthetic and must be labelled so in the test that uses it.
