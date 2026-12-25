# mqhealth - read-only IBM MQ health monitoring (0.2.0.dev0 = Phase 1 baseline v0.1.0 + M0 foundation)

Status: **0.2.0.dev0 (M0, in review)** on top of the frozen **Phase 1 v0.1.0** baseline (git tag `phase1-v0.1.0`). See `CHANGELOG.md`,
`docs/PHASE1_HANDOVER.md` and `docs/M0_HANDOVER.md`. M0 adds no new checks: it is the foundation for M1 and later.
Phase 1 behaviour was validated live; M0 additions are unit-tested only until the live smoke test in `docs/M0_HANDOVER.md` is done.
**Not yet run against a live IBM MQ queue manager.** See `docs/ASSUMPTIONS.md`.

What it does today
- Discovers MQ installations (`dspmqver -i`, `dspmqver`) and queue managers (`dspmq -o all`)
  using supported MQ utilities only (never reads `mqinst.ini`, never needs root).
- `preflight`: reports which checks can run on this host and what limits them.
- `collect`: checks each queue manager's state from its own installation and writes a JSON snapshot.
- Every command goes through one runner: explicit read-only allowlist, timeout, audit record.

What it will never do: start/stop/alter/delete anything, read message payloads, run as root by requirement.

## Requirements
- Linux/Unix, an IBM MQ 9.4 server installation, Python 3.6+ (standard library only, no pip packages).
  The code avoids syntax newer than 3.6 (checked with `ast` feature_version); it has only been *run*
  on Python 3.12 so far. Confirm on your oldest host with `python3 -m unittest` (below).

## Install (choose one)

### A. Single file (recommended)
On any machine with Python 3 (a laptop is fine):

    python3 scripts/build_zipapp.py           # creates dist/mqhealth.pyz
    scp dist/mqhealth.pyz <mq-host>:/opt/mqhealth/mqhealth.pyz     # use your approved transfer method
    python3 /opt/mqhealth/mqhealth.pyz --version

### B. From source
    export PYTHONPATH=/opt/mqhealth/src
    python3 -m mqhealth --version

(`pip install .` is also configured in `pyproject.toml` but has not been tested; A is simpler on locked-down hosts.)

## Run as an unprivileged account
Use a dedicated, non-root account. The exact MQ authorities it needs are a pending item
(`docs/ASSUMPTIONS.md`); `preflight` shows what the account can and cannot do. Do not use `root`.

## Configure
    mkdir -p /etc/mqhealth
    cp config/mqhealth.example.json /etc/mqhealth/mqhealth.json
    $EDITOR /etc/mqhealth/mqhealth.json
    python3 mqhealth.pyz --config /etc/mqhealth/mqhealth.json validate-config --show

Selection of the config file: `--config FILE`, else the `MQHEALTH_CONFIG` environment variable, else built-in defaults.
All paths must be absolute. Unknown keys are errors. Key settings:

| Key | Meaning |
|---|---|
| `mq.bootstrap_paths` | Optional hints (installation path or bin dir) for locating the first MQ utility. Otherwise `MQ_INSTALLATION_PATH`, then `$PATH`. |
| `discovery.queue_managers.include/exclude` | Wildcard patterns for which queue managers to check. |
| `queue_managers.overrides` | Per queue manager (or pattern): `expected_state` = `running` (default), `stopped`, `any`. |
| `checks.qmgr_state.severity` | Optional per-state override, e.g. `{"Ended normally": "WARNING"}`. |
| `runner.default_timeout_s`, `runner.timeouts_s` | Command timeouts (built-in safety default 30 s). |
| `output.snapshot_dir`, `output.file_mode` | Where snapshots go; default file mode `0600`. |
| `logging.*`, `audit.*` | Structured JSON logs; one audit record per command (output not stored unless `store_output`). |

## Use
    mqhealth preflight                  # what can run here, and what is limited?
    mqhealth preflight --probe-mqsc     # also send 'DISPLAY QMSTATUS' to each running queue manager
    mqhealth discover                   # installations + queue managers as JSON
    mqhealth collect                    # write a snapshot to output.snapshot_dir
    mqhealth collect --stdout           # print the snapshot instead of writing it

(`mqhealth` = `python3 mqhealth.pyz` or `python3 -m mqhealth`; add `--config FILE` as needed.)

Exit codes - collect: 0 all OK/INFO, 1 WARNING, 2 CRITICAL, 3 UNKNOWN (no CRITICAL);
preflight: 0 ready, 1 limited, 3 nothing usable; 64 config/usage error; 70 internal error.

### Scheduling (example, not yet validated on a live host)
    */5 * * * * flock -n /var/tmp/mqhealth/run.lock python3 /opt/mqhealth/mqhealth.pyz --config /etc/mqhealth/mqhealth.json collect >/dev/null

## Snapshot (schema_version 1)
Top-level keys: `run`, `collector`, `summary`, `installations`, `queue_managers[]` (each with `facts` and `findings`),
`findings` (run-level, e.g. discovery problems), `commands` (audit records; ids referenced by each finding's `evidence`).
A failed or incomplete check is always `UNKNOWN` with a `reason`; it is never reported as OK.

## Tests
    PYTHONPATH=src python3 -m unittest discover -s tests -t . -v

Tests use real subprocesses against fake `dspmq`/`dspmqver`/`runmqsc` scripts in a temp directory.
The fixtures follow IBM's documented output formats; they were not captured from a live queue manager.

## Layout
    src/mqhealth/core        config, runner, allowlist, audit, logging, models
    src/mqhealth/discovery   installation + queue manager discovery, parsers
    src/mqhealth/collectors  facts only        src/mqhealth/evaluation  facts -> findings
    src/mqhealth/preflight   availability      src/mqhealth/snapshot    JSON build + atomic write
    src/mqhealth/report      terminal text     src/mqhealth/app.py, cli.py


## M0 additions (0.2.0.dev0)
- Optional state directory: set `state.dir` to an **absolute, local, application-owned** path (never under an MQ data path). It enables a run lock:
  a second concurrent run exits with code **75** and collects nothing. The directory must be mode 0700 and owned by the run-as user.
- New optional config: `state.dir`, `state.forbidden_roots`, `files.extra_roots`, `files.read_timeout_s`, `files.max_read_bytes`, `runner.max_output_bytes_by_tool`.
- Command output that exceeds the cap is a failure (`OUTPUT_TRUNCATED`, check UNKNOWN), never treated as complete.
- Verify the frozen baseline: `python3 scripts/check_frozen_scope.py` (changed Phase 1 files must all be listed in `docs/M0_APPROVED_CHANGES.txt`).
- Full test run: `PYTHONPATH=src python3 -m unittest discover -s tests -t . -v`
