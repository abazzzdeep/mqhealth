# mqhealth - Phase 1 handover (v0.1.0, FROZEN)

Phase 1 (Foundation and Preflight) is closed **within its validated scope**: the happy path and the
queue-manager-down scenarios. Approved by the project owner on 2026-12-20. Phase 2 has not started.

Honesty note: "validated" below means one of two things, always stated:
- **LIVE** - run against a real IBM MQ 9.4.0.17 Developer (LTS) queue manager in a local container.
- **UNIT** - tested only with mocked/fake MQ commands (real subprocesses against fake `dspmq`/`dspmqver`/`runmqsc` scripts).
Nothing has been run on a production-style Linux host or by a restricted (non-`mqm`) account.

---

## 1. Final implementation summary

Read-only, local-first collector. Python 3.6-compatible syntax, standard library only.

| # | Phase 1 requirement | Implemented in |
|---|---|---|
| 1 | Project structure | `src/mqhealth/{core,discovery,collectors,evaluation,preflight,snapshot,report}`, `tests/`, `docs/`, `scripts/`, `config/` |
| 2 | Entry point | `mqhealth.cli:main` (`python3 -m mqhealth` or single-file `mqhealth.pyz`) |
| 3 | JSON config loader | `core/config.py` (strict: unknown keys rejected, absolute paths required) |
| 4 | Centralised command runner | `core/runner.py` (the only code that executes commands) |
| 5 | Read-only allowlist | `core/allowlist.py` (tool + argument + MQSC statement validation) |
| 6 | Timeouts and error handling | runner (process-group kill), `core/failures.py` (failure -> reason) |
| 7 | Installation discovery | `discovery/installations.py` (`dspmqver -i`, `dspmqver`) |
| 8 | Queue manager discovery | `discovery/queue_managers.py` (`dspmq -o all`), mapped to installations by INSTPATH |
| 9 | Preflight | `preflight/preflight.py` (`preflight`, optional `--probe-mqsc`) |
| 10 | Queue manager health collector | `collectors/qmgr_state.py` + `evaluation/qmgr_state.py` |
| 11 | JSON snapshot | `snapshot/builder.py`, `snapshot/writer.py` (atomic write, mode 0600) |
| 12 | Structured logging | `core/logging_setup.py` (JSON lines) + `core/audit.py` (one record per command) |

Key behaviours
- Discovery and collection never read `mqinst.ini` and never use `dspmqinst` (IBM documents it as root-only); no root is required.
- Each queue manager's state is read with `dspmq` **from that queue manager's own installation**.
- Result states: OK, WARNING, CRITICAL, **UNKNOWN** (check failed/incomplete - never reported as healthy), INFO.
- HA standby states (`Running as standby`, `Running elsewhere`) are INFO, not failures.
- Zero discovered queue managers is a WARNING, not a success.
- A crash in one queue manager's check becomes an UNKNOWN finding; the run continues.
- Exit codes - collect: 0 OK/INFO, 1 WARNING, 2 CRITICAL, 3 UNKNOWN; preflight: 0 ready, 1 limited, 3 nothing usable; 64 config error; 70 internal error.
- Allowed commands only: `dspmq` (-m, -o <view>, -s, -x, -n), `dspmqver` (-i, -a, -f N, -p N), `runmqsc <QM>` with single-line DISPLAY statements on stdin. Anything else raises before a process starts and is audited as REJECTED.

## 2. Validated functionality

| Functionality | Validation |
|---|---|
| Config loading, strict validation, `validate-config` | UNIT; `validate-config` also run on your test config (LIVE environment) |
| Allowlist, incl. MQSC chaining/continuation/non-DISPLAY rejection | UNIT |
| Runner: timeout kill, not-found, permission, output cap, audit | UNIT (real subprocesses, fake tools) |
| Installation discovery - single installation (Installation1, 9.4.0.17) | **LIVE** |
| Installation discovery - several installations | UNIT only |
| Queue manager discovery (`dspmq -o all`: QM1, QM2) | **LIVE** |
| State `Running` -> OK | **LIVE** |
| State `Ended immediately` (QM2, created, never started) -> CRITICAL, exit 2 | **LIVE** |
| `expected_state: stopped` override | UNIT (replaying the real QM2 line); not run live |
| `Ended unexpectedly`, standby/elsewhere, transitional, `Status not available`, unrecognised state | UNIT only |
| Failure handling: command failure, permission denied, timeout, missing installation, malformed output, empty output (all -> UNKNOWN + reason) | UNIT only |
| `preflight` (static) | **LIVE** |
| `preflight --probe-mqsc` (QM1 ok, QM2 skipped) | **LIVE** |
| JSON snapshot written, structured log, audit trail | UNIT + LIVE (files produced) |
| Python versions run | 3.12 (sandbox and your WSL), 3.9.25 (inside your test container). 3.6: syntax check only |

## 3. Test results - running and stopped queue managers

Unit tests: **87 tests, all passing** in the build environment (Python 3.12). You confirmed 82 passing on WSL Ubuntu
before the final fixtures were added; re-run to confirm the current 87:

    PYTHONPATH=src python3 -m unittest discover -s tests -t . -v

Unit scenarios (running, stopped x3 states, unexpectedly ended, expected-stopped, unexpected state value, status not
available, HA standby x2, transitional x4, severity override, command failure, exit 72, exit 58, permission denied x2,
timeout, missing installation, malformed x4, empty output x2) are in `tests/test_qmgr_state.py`.

Live results (IBM MQ 9.4.0.17 Developer, LTS; container `mqtest`; reported by you, 2026-12-19/20):

    QMNAME(QM1) STATUS(Running) ...                 -> OK
    QMNAME(QM2) STATUS(Ended immediately) ...       -> CRITICAL   (QM2 created with crtmqm, left unstarted)
    collect: Queue managers checked: 2, Findings: OK=1 CRITICAL=1, exit code 2
    preflight --probe-mqsc: QM1 mqsc=ok (STATUS(RUNNING), exit 0); QM2 skipped (not running); Result: ready, exit 0

Observation: a never-started queue manager reports `Ended immediately`, so that state does not by itself prove a
deliberate or abnormal stop. Default policy treats it as CRITICAL; use `expected_state: stopped` for queue managers
that are meant to be down.

## 4. Known limitations

1. No checks beyond queue manager state (queues, channels, XMITQs, listeners, filesystem, error logs, certificates are later phases).
2. Never run on a production-style host or by a non-`mqm` account; MQ authority requirements for the service account are unknown.
3. Python 3.6 compatibility is syntax-checked only; no run on a real 3.6 interpreter.
4. The `MQ_INSTALLATION_PATH` + absolute-path approach for control commands is confirmed only for a single installation; non-primary installations are untested.
5. `dspmq` exit code 5 and real timeouts on real MQ have not been observed live.
6. Permission failures are recognised from OS errors and message markers (permission denied, not authorized, AMQ7077, AMQ8135, AMQ7017) - heuristic.
7. Command output is held in memory then capped (`runner.max_output_bytes`, default 1 MiB).
8. Queue managers are checked sequentially; no snapshot retention/cleanup.
9. `preflight` reports whether checks *can* run (`Result: ready`), not whether queue managers are healthy; it exits 0 even if a queue manager is stopped.
10. `preflight` checks readability of `<DataPath>/errors` only; queue-manager-specific error log access is not tested in Phase 1.
11. Console logging defaults to ON (JSON lines on stderr); use `logging.console: false` or `--log-level WARNING` for quiet interactive runs.
12. `pip install .` is configured but untested; use the `.pyz` or `PYTHONPATH`.
13. Built-in safety defaults exist for command timeout (30 s) and output cap (1 MiB); no thresholds or infrastructure values are hardcoded.

## 5. Outstanding discovery items (carried into Phase 2; not part of Phase 1)

Maintained as pending, none introduced into Phase 1:

| Item | Phase 1 behaviour / default | Resolution |
|---|---|---|
| Python version compatibility on target hosts | stdlib only, 3.6-compatible syntax | `python3 --version` on oldest host; run the test suite there |
| Multiple MQ installations | supported by design, unit-tested only | test on a host with 2+ installations |
| Restricted service-account permissions | failures -> UNKNOWN + reason | procedure in section 6 |
| HA and RDQM detection | standby states INFO; no placement detection | `dspmq -x`, `-o ha/nativeha` output on real HA hosts |
| Cluster-specific transmission queues | not used | `DISPLAY QMGR DEFCLXQ`, `DISPLAY CLUSQMGR(*)` |
| MONQ configuration | not used | `DISPLAY QMGR MONQ` |
| Text vs JSON error logs | not used | inspect `errors` directories |
| CMS vs PKCS12 certificate repositories | not used | `SSLKEYR`, repository file types |
| Existing enterprise monitoring integrations | none; no alerting built | confirm platform and what it already covers |

Also open: whether the collector may be installed on every production host; SSH/shared storage for future central aggregation.

## 6. Restricted-account validation plan (to run before production rollout)

Goal: establish, for a real Linux account that is **not** in the `mqm` group, on a **non-production** host:
1. which MQ commands it can execute;
2. whether it can discover queue managers;
3. whether it can run read-only MQSC;
4. whether it can access queue-manager-specific error logs;
5. that every permission failure is reported as UNKNOWN, never as healthy.

Rules: do **not** change production permissions, add the account to `mqm`, or grant authorities to make anything pass.
Record what happens as-is. Use a non-production host. Run as the restricted account:

    id
    CFG=/etc/mqhealth/mqhealth.json ; PYZ=/opt/mqhealth/mqhealth.pyz
    dspmqver -i  ; echo "rc=$?"
    dspmq -o all ; echo "rc=$?"
    python3 $PYZ --config $CFG preflight --probe-mqsc --format json > preflight_restricted.json ; echo "preflight rc=$?"
    python3 $PYZ --config $CFG collect ; echo "collect rc=$?"
    # error log access (read-only test; substitute DataPath from preflight and the queue manager directory name):
    ls -ld <DataPath>/errors <DataPath>/qmgrs/<QM_DIR>/errors 2>&1
    for f in <DataPath>/errors/AMQERR01.LOG <DataPath>/qmgrs/<QM_DIR>/errors/AMQERR01.LOG; do
      test -r "$f" && echo "readable: $f" || echo "NOT readable: $f"; done

Expected / pass criteria
- Any command the account cannot run or that is refused appears as UNKNOWN with a reason (`PERMISSION_DENIED`, `COMMAND_FAILED`, or `MQ_NOT_FOUND`), exit code 3 - never OK.
- If queue managers are visible but state or MQSC is refused, the affected check is UNKNOWN and `preflight` shows `limited` or `nothing_usable`.
- Queue-manager error log readability is *recorded* for Phase 2 design (Phase 1 does not read those logs).
- Any case where a permission problem yields OK is a defect and must be reported.
Please send the outputs (names sanitised); I will map each to a reason code and flag any misclassified message.

## 7. Deployment and execution (Linux MQ server)

Verify the frozen package (from the project root), then build and deploy the single file:

    sha256sum -c docs/PHASE1_MANIFEST.sha256
    PYTHONPATH=src python3 -m unittest discover -s tests -t .
    python3 scripts/build_zipapp.py                       # -> dist/mqhealth.pyz
    # copy dist/mqhealth.pyz to the host by your approved method, e.g. /opt/mqhealth/
    sudo mkdir -p /opt/mqhealth /etc/mqhealth /var/tmp/mqhealth/{snapshots,log}
    sudo cp config/mqhealth.example.json /etc/mqhealth/mqhealth.json   # then edit (absolute paths only)
    sudo chown -R <monitoring-user> /var/tmp/mqhealth ; sudo chmod 640 /etc/mqhealth/mqhealth.json

Run as a dedicated non-root account (never root):

    CFG=/etc/mqhealth/mqhealth.json ; PYZ=/opt/mqhealth/mqhealth.pyz
    python3 $PYZ --version
    python3 $PYZ --config $CFG validate-config --show
    python3 $PYZ --config $CFG discover
    python3 $PYZ --config $CFG preflight
    python3 $PYZ --config $CFG preflight --probe-mqsc     # one 'DISPLAY QMSTATUS' per running queue manager
    python3 $PYZ --config $CFG collect ; echo "exit=$?"
    python3 $PYZ --config $CFG collect --stdout           # JSON to stdout instead of a file

Locating MQ: set `mq.bootstrap_paths` in the config, or `export MQ_INSTALLATION_PATH=<install path>`, or rely on `$PATH`.
Per-queue-manager expectations, e.g. a queue manager that should be stopped:

    "queue_managers": {"overrides": {"QM2": {"expected_state": "stopped"}}}

Scheduling example (not yet validated on a live host; start only after preflight and collect look right):

    */5 * * * * flock -n /var/tmp/mqhealth/run.lock python3 /opt/mqhealth/mqhealth.pyz --config /etc/mqhealth/mqhealth.json collect >/dev/null

Local test harness used in Phase 1: IBM MQ Developer container `icr.io/ibm-messaging/mq:9.4.0.17-r2`, accepted licence,
`docker run --env LICENSE=accept --env MQ_QMGR_NAME=QM1 --volume mqtestdata:/mnt/mqm --detach --name mqtest ...`.
The image has no Python; Python 3.9.25 was installed in the test container for the live run.

## 8. Sample snapshot and expected output

Generated by running the real CLI against a fake installation that replays **output captured from real MQ 9.4.0.17**
(host and user names sanitised). Files: `docs/samples/sample_snapshot.json`, `sample_preflight_output.txt`, `sample_collect_output.txt`.
In the sample preflight, the `System error directories ... readable=False` line is an artefact of the replay environment
(the data directory does not exist there); on a real host it reflects that account's access.

`collect` console output (exit code 2):

    mqhealth collect  run=<id>  host=example-host
    Queue managers checked: 2   excluded: 0
    Findings: OK=1  CRITICAL=1
      [OK      ] QM1: queue manager is running
      [CRITICAL] QM2: queue manager is not running ('Ended immediately')
    Snapshot: /var/tmp/mqhealth/snapshots/snapshot_example-host_<UTC-time>_<run>.json

`preflight --probe-mqsc` console output (exit code 0):

    Installations: 1
      - Installation1  /opt/mqm  version 9.4.0.17  [dspmq=ok, dspmqver=ok, runmqsc=ok]
    Queue managers: 2 (excluded by config: 0)
      - QM1  state=Running  [OK]  mqsc=ok
      - QM2  state=Ended immediately  [CRITICAL]  mqsc=skipped
    Checks:
      qmgr.state           available
      queue.depth          not_implemented  (MQSC access: ok)   ... (channel/xmitq/listener same; filesystem, errorlog, certificate: not_implemented)
    Result: ready

Snapshot (abridged, schema_version 1):

    {
      "schema_version": 1, "kind": "mqhealth.snapshot",
      "run": {"id": "...", "mode": "collect", "duration_s": 0.092, "exit_code": 2, ...},
      "collector": {"name": "mqhealth", "version": "0.1.0", "host": "example-host", "user": "example-user", "python": "3.12.3"},
      "summary": {"counts": {"OK": 1, "WARNING": 0, "CRITICAL": 1, "UNKNOWN": 0, "INFO": 0},
                  "worst_status": "CRITICAL", "queue_managers_checked": 2, "queue_managers_excluded": 0, "audit_write_failures": 0},
      "installations": [{"name": "Installation1", "path": "/opt/mqm", "version": "9.4.0.17", "primary": null,
                         "data_path": "/mnt/mqm/data", "sources": ["dspmqver -i", "dspmqver", "dspmq -o all"], "verified": true}],
      "queue_managers": [
        {"name": "QM2", "facts": {"qmgr_state": {"collected": true, "state": "Ended immediately", ...}},
         "findings": [{"check": "qmgr.state", "object": "QM2", "status": "CRITICAL", "reason": null,
                       "message": "queue manager is not running ('Ended immediately')", "evidence": ["c0005"]}]}, ...],
      "findings": [],
      "commands": [{"id": "c0001", "tool": "dspmqver", "argv": ["/opt/mqm/bin/dspmqver", "-i"], "outcome": "OK", "exit_code": 0, ...}]
    }

A failed check looks like this instead (never OK): `"status": "UNKNOWN", "reason": "TIMEOUT"` (or `PERMISSION_DENIED`, `COMMAND_FAILED`, `PARSE_ERROR`, `EMPTY_OUTPUT`, `MQ_NOT_FOUND`, `INSTALLATION_MISMATCH`, `STATUS_NOT_AVAILABLE`, `UNEXPECTED_VALUE`, `INTERNAL_ERROR`).

## 9. Change control

- Phase 1 scope is frozen at v0.1.0; `docs/PHASE1_MANIFEST.sha256` records SHA-256 hashes of the frozen source, tests, scripts and config.
- Further changes need your approval: bug fixes against this scope only, recorded in `CHANGELOG.md`. Phase 2 features are not included.
- Candidate Phase 2 changes awaiting your approval (not applied): quieter console-logging default; queue/channel/XMITQ/listener checks per your roadmap.
