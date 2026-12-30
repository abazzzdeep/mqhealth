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
LIVE (MQ 9.4.0.17 Developer LTS container, reviewed 2026-12-29, fixtures `tests/fixtures/live_mq_9.4.0.17_runmqsc_*`): `DISPLAY QMSTATUS`; `DISPLAY QMGR QMNAME DEFCLXQ` (DEFCLXQ(SCTQ)); a 50-queue `DISPLAY QLOCAL(*) CURDEPTH MAXDEPTH USAGE` listing, including attributes MQ wrapped onto following lines; `DISPLAY QLOCAL(<missing>)` -> AMQ8147E, rc=10; `DISPLAY CHSTATUS(*)` with no channel running -> AMQ8420I, rc=10; `DISPLAY CHANNEL(*) CHLTYPE`; `DISPLAY LSSTATUS(*)`, `LSSTATUS(<missing>)` (with echo prefix and header) and `DISPLAY LISTENER(*)`; a syntax error -> AMQ8405I + AMQ8426I, rc=10, trailer "One command has a syntax error."; a three-command session with one missing queue -> rc=10 with the other results intact; a stopped queue manager -> AMQ8146E, "No MQSC commands read.", rc=20, and no "syntax error"/"processed" trailer lines.
Limit of that evidence: the capture used `2>&1`, so which stream (stdout or stderr) carries each message is NOT established.
UNVERIFIED: wording of other trailer variants (the single-command "One command has a syntax error." and "One valid MQSC command could not be processed." forms are LIVE; plural forms are not); whether the "N :" echo prefix is always present (the first inline paste lacked it, the full capture has it); output of an empty wildcard `DISPLAY LSSTATUS(*)`; `flock` behaviour on network filesystems; Python 3.6 runtime.

## Smoke-test finding S1 (2026-12-29, LIVE, cause identified for this container)
Symptom: in the MQ container, `dspmqver`/`dspmq` run from `/opt/mqm` as the `docker exec` user (uid 1001, gid 0, `HOME=/`) with the default environment pass-through failed with `AMQ6300E: Directory '/IBM' could not be created: 'EACCES (13)'` (exit 40 and 71). mqhealth reported UNKNOWN, exit 3, and still wrote a snapshot, as designed.
Differential test (LIVE, `dspmqver -i`, same account):
- empty environment, or only `MQ_INSTALLATION_PATH`: fails with `AMQ6235E: Directory '$HOME' missing`.
- `MQ_INSTALLATION_PATH` plus `HOME=/tmp` (a writable directory): works.
- `MQ_INSTALLATION_PATH` plus all `MQ_*` variables of the container (including `MQ_OVERRIDE_DATA_PATH=/mnt/mqm/data`), no HOME: works.
Conclusion (supported by those runs; the exact failing combination, `HOME=/` with no `MQ_OVERRIDE_DATA_PATH`, was not re-run in isolation): MQ needs either a usable, writable `HOME` or `MQ_OVERRIDE_DATA_PATH`. The container's `HOME=/` is not writable for this user, and the default pass-through list does not include `MQ_OVERRIDE_DATA_PATH`. The old wrapper scripts only set `MQ_INSTALLATION_PATH`, `LC_ALL` and `LANG`; they were not the difference.
Consequence: this tests the Phase 1 assumption above (absolute path plus `MQ_INSTALLATION_PATH` is sufficient). It holds only if the run-as account has a writable HOME or the site's data-path variable is passed through. On a standard host install (default `/var/mqm` data path, a normal home directory) this is UNVERIFIED either way; preflight/collect will show the MQ error text and UNKNOWN if it fails.
Deployment guidance (no code change): for containerised MQ, add `MQ_OVERRIDE_DATA_PATH` (and `MQ_OVERRIDE_INSTALLATION_NAME` if used) to `mq.env_passthrough`, or set `mq.extra_env` `HOME` to a writable directory. The default pass-through list is deliberately unchanged; revisit only with evidence from a real non-container host.
