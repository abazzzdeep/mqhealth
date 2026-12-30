# mqhealth M0 (Phase 2 foundation) - handover for review

Version `0.2.0.dev0`. Baseline `v0.1.0` (tag `phase1-v0.1.0`) is untouched and immutable.
**M0 is ready for your acceptance.** A6 and A18 are both closed with live evidence (2026-12-29). Tag `v0.2.0-dev0` only when you accept; nothing has been tagged. Nothing from M1 onward was started.
Nothing from M1 onward was started.

Evidence labels: **LIVE** = real IBM MQ 9.4.0.17 output; **UNIT** = tested with fakes/real files/real subprocesses;
**SYNTH** = hand-made strings, not claims about MQ output; **USER-REPORTED** = from your messages, fixture file not seen by me;
**UNVERIFIED** = not proven.

## 1. Live evidence received and reviewed (2026-12-29)
`m0_capture.txt` and `m0_listener_nomatch.txt` were read and added as 12 `live_mq_9.4.0.17_runmqsc_*` fixtures (plus a meta file with the commands and exit code of each).
- **Confirmed LIVE, parser needed no change:** AMQ8147E not found (rc=10); AMQ8420I no channel status (rc=10); AMQ8405I + AMQ8426I syntax error (rc=10, trailer "One command has a syntax error."); AMQ8146E on a stopped queue manager (rc=20, output ends "No MQSC commands read." with no syntax/processed lines, so it is never "complete"); a three-command session with one failing command (rc=10, other results intact); a 50-queue listing including queues whose attributes MQ wrapped onto following lines; `DEFCLXQ(SCTQ)`; channel, listener and listener-status listings.
- Only comments, tests and fixtures changed in response; the `MESSAGE_CLASSES` table is unchanged.
- **Limits of that evidence:** the capture merged stderr into stdout (`2>&1`), so which stream carries AMQ8146E is not established (the code searches both). The command that produced the syntax-error capture (`DISPLAY NOSUCHOBJECT`) is rejected by the object whitelist, so mqhealth itself can never trigger that reply.
- **Still UNVERIFIED, skipped on purpose:** the reply to an empty wildcard `DISPLAY LSSTATUS(*)` (never captured; no id or text assumed).

## 2. What changed (all inside the approved list)
| Area | Change |
|---|---|
| Allowlist | MQSC DISPLAY object whitelist (code constant, full keywords only, `QSTATUS TYPE(..)` rejected); `df -P -k|-i <strict abs path>`; `runmqakm` still rejected in every form |
| Runner | bounded streaming read, per-tool/request output caps, `OUTPUT_TRUNCATED` outcome (never ok); runmqsc rc 0 and 10 accepted, rc 20 + `AMQ8146E` -> `QMGR_NOT_AVAILABLE` |
| MQSC parser | `core/mqsc.py`: per-command results, nested-parenthesis tokenizer, completeness check, `execute_mqsc()` |
| State | `core/state.py`: 0700 dir, ownership/permission/symlink/forbidden-root checks, flock lock (exit 75), atomic checksummed writes, corrupt-state quarantine, sensitive-key guard |
| File gateway | `core/fileaccess.py`: read-only API, root-restricted, FIFO-safe, timeout, audited |
| Config | `state.*`, `files.*`, `runner.max_output_bytes_by_tool` (all off by default); Phase 1 configs load unchanged |
| Snapshot | additive `host`, `modules`, `timings`, `file_access`, `state`; `schema_version` 1 |
| Preflight | additive `state` block (creates nothing; takes and releases the lock only if the directory already exists) |
| Tooling | `scripts/check_frozen_scope.py`, `docs/M0_APPROVED_CHANGES.txt`, `devtools/` (test-only, never packaged) |

Decisions D1-D6 implemented as approved: version `0.2.0.dev0`; `runmqakm` not added; lock-held exit 75; corrupt state quarantined by renaming; preflight state block; empty module registry.
Note: the exit code 75 comes from the new `LockHeld` exception, so `cli.py` changed only in its documentation string.

## 3. Test results
- Original Phase 1 suite: **87 tests, all passing, test files byte-identical to the baseline** (UNIT; Phase 1 results LIVE/UNIT as in `PHASE1_HANDOVER.md`).
- Full suite: **176 tests: 175 pass, 1 skipped (UNVERIFIED empty wildcard `LSSTATUS(*)`)**. 89 tests are new in Phase 2 (176 minus the 87 originals). Run: `PYTHONPATH=src python3 -m unittest discover -s tests -t .`
- `scripts/check_frozen_scope.py`: scope OK, only approved files differ from the v0.1.0 baseline.
- Python 3.6 syntax check of source, scripts and tests: 0 problems (syntax only; no run on 3.6). Run on Python 3.12 only (sandbox).

## 4. Acceptance criteria status
| # | Criterion | Status | Evidence |
|---|---|---|---|
| A1 | Phase 1 baseline intact, 87 original tests unmodified and passing | PASS | UNIT |
| A2 | Frozen-scope guard | PASS | script output |
| A3 | Allowlist positives/negatives incl. nothing executes when rejected | PASS | UNIT |
| A4 | Output limits, runaway producer killed, caps, truncation never ok | PASS | UNIT (real subprocesses) |
| A5 | New failure reasons mapped, old mappings unchanged | PASS | UNIT, plus LIVE replay of the real rc=20 capture through the runner |
| A6 | Parser built from live captures (single, multi, no-match, not-found, syntax, stopped QM, long listing) | **PASS** | LIVE fixtures (12) + UNIT; empty wildcard LSSTATUS stays UNVERIFIED |
| A7 | Completeness property: every strict prefix of a live fixture is incomplete | PASS (every cut point of 4 live fixtures; for the 50-queue listing every 13th cut point plus the last 200) | UNIT on LIVE text |
| A8 | Tokenizer edge cases | PASS | SYNTH |
| A9 | State directory safety, atomic write crash test, checksum, size cap, sensitive keys | PASS | UNIT |
| A10 | Lock: second process exits 75; freed after normal exit and SIGKILL | PASS | UNIT (subprocesses) |
| A11 | Corrupt/unreadable/missing state outcomes | PASS for the store (statuses, quarantine). "Dependent checks UNKNOWN" is applied by the first state-using module (M6); `Reason.STATE_UNAVAILABLE` exists for it | UNIT |
| A12 | File gateway constraints | PASS | UNIT |
| A13 | Snapshot additive, Phase 1 keys/order unchanged | PASS | UNIT (replayed LIVE output) |
| A14 | Config new keys, unknown keys still rejected, v0.1.0 config loads | PASS | UNIT |
| A15 | CLI/e2e unchanged for Phase 1 scenarios, exit 75, preflight state block | PASS | UNIT |
| A16 | Packaging excludes devtools/tests; app never references devtools | PASS | UNIT |
| A17 | Python 3.6 syntax check | PASS (syntax only) | ast |
| A18 | LIVE smoke in your container | **PASS** | LIVE: state configured, QM1 OK / QM2 CRITICAL exit 2 (before and after a killed lock holder), contended run exit 75 with snapshot count unchanged, 0700 dir / 0600 lock, new snapshot keys, nothing written under the MQ data path |
| A19 | Changelog, version, new manifest | PASS | `docs/manifests/MANIFEST_0.2.0.dev0.sha256` |
| A20 | This handover | PASS | - |

## 5. Known limitations and unverified behaviour
1. Trailer wording for plural/other cases (more than one failed or erroneous command), the `1 :` echo prefix being always present, and the empty wildcard `LSSTATUS(*)` reply are UNVERIFIED. The parser fails safe: unknown shapes make a response incomplete (UNKNOWN), never success.
2. `runmqsc` exit codes 0, 10 and 20 and the message-id meanings are now LIVE (MQ 9.4.0.17 only). Treating rc 10 as "parse per command" slightly changes Phase 1 preflight in one edge case: a probe returning rc 10 now reports "unknown" (no queue manager status in output) instead of "failed".
3. `flock` is unreliable on network filesystems; keep the state directory on local disk.
4. A file read blocked on a hung network mount cannot be killed; the gateway abandons it and reports TIMEOUT.
5. The bounded reader uses POSIX `selectors`; it was tested on Linux (Python 3.12 only).
6. No module uses state or the file gateway yet; they are exercised by unit tests only.
7. Restricted-account behaviour, Python 3.6 runtime, multiple installations and the other discovery items remain open, unchanged.

## 6. Live smoke test (A18) - PASS (MQ 9.4.0.17 container, Python 3.9.25, 2026-12-29)
- Preflight before any run: `exists=False`, nothing created.
- First `collect` with state configured: QM1 OK, QM2 CRITICAL ('Ended immediately'), **exit 2**.
- State directory `drwx------`, lock file `-rw-------`.
- Lock held by another process: preflight `lock_available=False`; `collect` prints `error: another mqhealth run holds the lock`, **exit 75**, snapshot count unchanged (1 before, 1 after).
- After `kill -9` of the holder: normal run, exit 2 (no stale lock).
- Snapshot keys include `host`, `modules`, `timings`, `file_access`, `state`; `state` = `{'configured': True, 'lock_acquired': True}`.
- `find /mnt/mqm/data \( -name 'mqhealth*' -o -name 'snapshot_*' \)` printed nothing. (An earlier draft suggested `find -newer`; that was wrong because MQ's own files change constantly.)

**Finding S1 (explained, no code change):** an earlier run with a new config failed with `AMQ6300E ... '/IBM' ... EACCES` and mqhealth correctly reported UNKNOWN (exit 3). The differential test showed MQ needs either a writable `HOME` or `MQ_OVERRIDE_DATA_PATH` in this container; the default pass-through list has neither usable. Full evidence and deployment guidance: `docs/ASSUMPTIONS.md`, section S1. For containerised MQ add `MQ_OVERRIDE_DATA_PATH` to `mq.env_passthrough`. Untested: a standard (non-container) host install.

## 7. Release handling
- Verify: `sha256sum -c docs/manifests/MANIFEST_0.2.0.dev0.sha256` and `python3 scripts/check_frozen_scope.py`.
- Suggested git: commit on branch `phase2`, tag `v0.2.0-dev0` only after A6 and A18 are closed and you accept M0.
- `docs/PHASE1_MANIFEST.sha256` still describes v0.1.0 and is intentionally not updated.
