# mqhealth M0 (Phase 2 foundation) - handover for review

Version `0.2.0.dev0`. Baseline `v0.1.0` (tag `phase1-v0.1.0`) is untouched and immutable.
**M0 is implemented but NOT closed.** Two acceptance items are open: A6 (full live parser evidence) and A18 (your live smoke test).
Nothing from M1 onward was started.

Evidence labels: **LIVE** = real IBM MQ 9.4.0.17 output; **UNIT** = tested with fakes/real files/real subprocesses;
**SYNTH** = hand-made strings, not claims about MQ output; **USER-REPORTED** = from your messages, fixture file not seen by me;
**UNVERIFIED** = not proven.

## 1. Evidence gap you must resolve first
`m0_capture.txt` and `m0_listener_nomatch.txt` were not received (the uploads folder held only two earlier screenshots).
Only the inline `DISPLAY LSSTATUS(NO.SUCH.LISTENER)` text was visible. So:
- LIVE fixtures in the parser tests: full `DISPLAY QMSTATUS` output; the listener not-found text as pasted (it has no `1 :` echo prefix and no header; the parser accepts both forms).
- USER-REPORTED, built into the code as a table but not yet proven against fixtures: AMQ8420I (no channel status, rc=10), AMQ8405I / AMQ8426I (syntax errors), AMQ8146E with rc=20, per-command isolation in multi-command sessions.
- Three tests are **skipped on purpose** (never invented): the multi-command session, the remaining live captures, and the empty wildcard `DISPLAY LSSTATUS(*)` (UNVERIFIED: no id or text assumed).
Please re-attach (or paste) the two files. I will add them as `live_mq_9.4.0.17_*` fixtures, replace the skipped tests, and correct the id table if the real output differs.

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
- Full suite: **161 tests: 158 pass, 3 skipped (PENDING/UNVERIFIED, listed above)**. 71 new tests pass.
- `scripts/check_frozen_scope.py`: scope OK, only approved files differ from the v0.1.0 baseline.
- Python 3.6 syntax check of source, scripts and tests: 0 problems (syntax only; no run on 3.6). Run on Python 3.12 only (sandbox).

## 4. Acceptance criteria status
| # | Criterion | Status | Evidence |
|---|---|---|---|
| A1 | Phase 1 baseline intact, 87 original tests unmodified and passing | PASS | UNIT |
| A2 | Frozen-scope guard | PASS | script output |
| A3 | Allowlist positives/negatives incl. nothing executes when rejected | PASS | UNIT |
| A4 | Output limits, runaway producer killed, caps, truncation never ok | PASS | UNIT (real subprocesses) |
| A5 | New failure reasons mapped, old mappings unchanged | PASS | UNIT (the AMQ8146E case uses SYNTH message text; id and rc are USER-REPORTED) |
| A6 | Parser built from live captures (single, multi, no-match, not-found, syntax, stopped QM, long listing) | **OPEN / PARTIAL** | 2 LIVE fixtures done; rest USER-REPORTED, files not received |
| A7 | Completeness property: every strict prefix of a live fixture is incomplete | PASS for the 2 LIVE fixtures only | UNIT |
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
| A18 | LIVE smoke in your container | **OPEN** | needs you (section 6) |
| A19 | Changelog, version, new manifest | PASS | `docs/manifests/MANIFEST_0.2.0.dev0.sha256` |
| A20 | This handover | PASS | - |

## 5. Known limitations and unverified behaviour
1. Trailer wording for plural/other cases, the `1 :` echo prefix being always present, and the empty wildcard `LSSTATUS(*)` reply are UNVERIFIED. The parser fails safe: unknown shapes make a response incomplete (UNKNOWN), never success.
2. `runmqsc` exit codes 10 and 20 and the message-id meanings are USER-REPORTED until the capture files are reviewed. Treating rc 10 as "parse per command" slightly changes Phase 1 preflight in one edge case: a probe returning rc 10 now reports "unknown" (no queue manager status in output) instead of "failed".
3. `flock` is unreliable on network filesystems; keep the state directory on local disk.
4. A file read blocked on a hung network mount cannot be killed; the gateway abandons it and reports TIMEOUT.
5. The bounded reader uses POSIX `selectors`; it was tested on Linux (Python 3.12 only).
6. No module uses state or the file gateway yet; they are exercised by unit tests only.
7. Restricted-account behaviour, Python 3.6 runtime, multiple installations and the other discovery items remain open, unchanged.

## 6. Your live smoke test (A18) - run where you ran mqhealth before (inside the container or via your wrappers)
Update the package (`python3 scripts/build_zipapp.py` -> `dist/mqhealth.pyz`), then use a config like your earlier test config plus a state directory on **local disk and outside the MQ data path** (not under `/mnt/mqm/data`):

    "state": {"dir": "/tmp/mqhealth-state"}

    PYZ=dist/mqhealth.pyz ; CFG=<your config>
    python3 $PYZ --version                                   # expect: mqhealth 0.2.0.dev0
    python3 $PYZ --config $CFG preflight --probe-mqsc        # note the 'State directory' block
    python3 $PYZ --config $CFG collect ; echo "exit=$?"      # state dir + lock file get created
    ls -ld /tmp/mqhealth-state ; ls -l /tmp/mqhealth-state   # expect drwx------ and -rw-------
    # hold the lock from another process, then collect:
    python3 -c "import sys,time; sys.path.insert(0,'$PYZ'); from mqhealth.core.state import StateStore; s=StateStore('/tmp/mqhealth-state'); s.prepare(); s.acquire_lock('holder'); print('locked',flush=True); time.sleep(120)" &
    sleep 1 ; python3 $PYZ --config $CFG collect ; echo "exit=$?"   # expect exit=75 and no new snapshot
    kill -9 %1 ; sleep 1 ; python3 $PYZ --config $CFG collect ; echo "exit=$?"   # lock freed: normal exit code
    python3 $PYZ --config $CFG collect --stdout | python3 -c "import sys,json; d=json.load(sys.stdin); print(sorted(d)); print(d['modules'], d['timings'], d['state'])"

Also confirm nothing was written under the MQ data path by these runs (for example `find /mnt/mqm/data -newer /tmp/mqhealth-state -type f | head`).

## 7. Release handling
- Verify: `sha256sum -c docs/manifests/MANIFEST_0.2.0.dev0.sha256` and `python3 scripts/check_frozen_scope.py`.
- Suggested git: commit on branch `phase2`, tag `v0.2.0-dev0` only after A6 and A18 are closed and you accept M0.
- `docs/PHASE1_MANIFEST.sha256` still describes v0.1.0 and is intentionally not updated.
