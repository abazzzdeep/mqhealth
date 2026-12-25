# Assumptions and pending discovery items (Phase 1)

## Confirmed against real IBM MQ (9.4.0.17 Developer/LTS container, captured 2026-12-19)
- `dspmq -o all` format matches the parser, including extra keys ROLE/INSTANCE/INSYNC/QUORUM with empty values; exit code 0 for a running queue manager.
- `dspmqver` format matches; `dspmqver -i` on a single-installation system printed one block identical to `dspmqver`.
- `Primary` can be `N/A` (parsed as unknown, not "no" - fixed after this capture).
- DataPath was `/mnt/mqm/data`, not `/var/mqm`: paths must always be discovered, never defaulted.
- The MQ container image has no python3 (so the collector cannot run inside it).
- Still unverified live: dspmq output for other states, multi-installation, `dspmqver -i` with several installations, `runmqsc` probe, non-`mqm` account permissions, production Linux hosts.

Everything below this line has NOT been verified on a live system unless listed above.

## Pending discovery (design default in brackets)
1. Oldest Python on MQ hosts [code avoids syntax newer than 3.6; stdlib only]
2. Collector may run on every MQ host [local-first; nothing needs a central server]
3. SSH / shared storage for snapshots [none assumed; snapshots are local files]
4. MQ installations per host [auto-discovered, never hardcoded]
5. Approved run-as account and its MQ authorities [non-root; `preflight` shows limits]
6. HA type in use (multi-instance / Native HA / RDQM) [standby states are INFO, not failures; "active somewhere" needs aggregation, a later phase]
7. Cluster usage / per-channel cluster XMITQs [not used in Phase 1]
8. MONQ settings [not used in Phase 1]
9. Error log text vs JSON [not used in Phase 1]
10. CMS vs PKCS12 key repositories [not used in Phase 1]
11. Existing monitoring/alerting [no alerting built]

## Assumptions made in code (each needs a check on a live host)
- `dspmq -o all` prints KEY(VALUE) pairs including QMNAME, STATUS, INSTNAME, INSTPATH, INSTVER (documented for Linux; exact spacing not captured live).
- `dspmqver -i` prints "Key: value" blocks including InstName/InstPath; if it fails or is not permitted, discovery falls back to the installations seen in `dspmq -o all`.
- `dspmq` exit codes 0 and 5 are success; 58 means installation mismatch (documented return codes).
- Running a utility by absolute path with `MQ_INSTALLATION_PATH` set (and `LC_ALL=C`) is sufficient for control commands of non-primary installations. If not, preflight will show COMMAND_FAILED with the library error; a `setmqenv`-style wrapper would then be needed.
- Permission failures are recognised from OS errors and these message markers: "permission denied", "not authorized", AMQ7077, AMQ8135, AMQ7017 (heuristic).
- `runmqsc <QM>` with `DISPLAY QMSTATUS` on stdin works in local bindings mode for an authorised account (opt-in probe only).
- The `<DataPath>/errors` directory name for the system error directory (reported by preflight only).

## Known limitations
- Command output is read fully into memory and truncated afterwards (capped at `runner.max_output_bytes`); fine for Phase 1 commands, to be revisited for large DISPLAY output.
- Queue managers are checked sequentially (no parallelism yet).
- No snapshot retention/cleanup yet.
- `pip install .` packaging is untested; use the `.pyz` or `PYTHONPATH`.


## M0 additions - evidence status (0.2.0.dev0)
LIVE (seen by the developer): `runmqsc` single-command `DISPLAY QMSTATUS` output with trailer; `DISPLAY LSSTATUS(<missing>)` -> AMQ8147E + trailer (pasted inline, no "1 :" echo prefix, reported rc=10).
USER-REPORTED, fixtures NOT yet reviewed (m0_capture.txt / m0_listener_nomatch.txt were not received): AMQ8420I (no channel status, rc=10), AMQ8405I/AMQ8426I (syntax errors), AMQ8146E with rc=20 (queue manager unavailable), per-command isolation in multi-command sessions.
UNVERIFIED: wording of other trailer variants; whether the "N :" echo prefix is always present; output of an empty wildcard `DISPLAY LSSTATUS(*)`; `flock` behaviour on network filesystems; Python 3.6 runtime.
