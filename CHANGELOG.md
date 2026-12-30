# Changelog

## 0.2.0.dev0 - M0 Phase 2 foundation (ready for acceptance; baseline v0.1.0 is immutable at tag phase1-v0.1.0)
Added
- MQSC `DISPLAY` object whitelist (QMGR, QMSTATUS, QLOCAL, QUEUE, QSTATUS, CHANNEL, CHSTATUS, LISTENER, LSSTATUS, CLUSQMGR; full keywords only; `QSTATUS TYPE(...)` rejected); fixed in code, not configurable.
- `df` allowlist policy (`-P -k|-i <strict absolute path>`). `runmqakm` remains rejected in every form (stash access not approved).
- Runner: bounded streaming output read, per-tool/per-request output caps (`runner.max_output_bytes_by_tool`), new outcome/reason `OUTPUT_TRUNCATED` (truncated output is never "ok").
- `runmqsc` exit code 10 (some MQSC command failed) is parsed per command instead of failing the session; `AMQ8146E` maps to `QMGR_NOT_AVAILABLE` (codes and message ids confirmed against real MQ 9.4.0.17 captures, now fixtures).
- `core/mqsc.py`: per-command `runmqsc` response parser with completeness check; `execute_mqsc()` helper.
- `core/state.py`: application-owned state directory (0700), exclusive lock (exit code 75 when held), atomic checksummed state files, corrupt-state quarantine, sensitive-key guard.
- `core/fileaccess.py`: read-only, root-restricted, audited file gateway.
- Snapshot (schema_version still 1): additive keys `host`, `modules`, `timings`, `file_access`, `state`.
- `preflight`: additive `state` block. Config: optional `state.*`, `files.*`, `runner.max_output_bytes_by_tool`.
- New failure reasons: OUTPUT_TRUNCATED, INCOMPLETE_OUTPUT, MQSC_ERROR, QMGR_NOT_AVAILABLE, STATE_UNAVAILABLE.
- Tests: 12 LIVE `runmqsc` fixtures from MQ 9.4.0.17 (multi-command, 50-queue listing, no channel status, not found, syntax error, listeners, channels, stopped queue manager rc=20) with parser, prefix-property and runner-replay tests. Suite is 176 tests, 1 skipped (empty wildcard `LSSTATUS(*)`, never captured).
- Tooling: `scripts/check_frozen_scope.py`, `docs/M0_APPROVED_CHANGES.txt`, `devtools/` (test-only, never packaged).
Changed
- Version 0.2.0.dev0. No Phase 1 test, fixture or discovery/collector/evaluator source was modified.

## 0.1.0 - Phase 1 (frozen 2026-12-20)
- Foundation: JSON config loader, structured JSON logging, command audit trail.
- Single command runner with explicit read-only allowlist (`dspmq`, `dspmqver`, DISPLAY-only `runmqsc`), timeouts, process-group kill.
- Discovery of installations (`dspmqver -i`, `dspmqver`) and queue managers (`dspmq -o all`).
- Queue manager state collector + evaluator; JSON snapshot (schema_version 1); `preflight`, `discover`, `collect`, `validate-config`.
- Fixed after first live capture (MQ 9.4.0.17): `dspmqver` `Primary: N/A` is now reported as unknown, not "no".
- Tests added from real captured output (MQ 9.4.0.17 Developer/LTS container): running queue manager, `Ended immediately` queue manager, `runmqsc DISPLAY QMSTATUS` reply.
- No source changes after freeze; later changes require approval and a new version.
