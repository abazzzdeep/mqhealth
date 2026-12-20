# Changelog

## 0.1.0 - Phase 1 (frozen 2026-12-20)
- Foundation: JSON config loader, structured JSON logging, command audit trail.
- Single command runner with explicit read-only allowlist (`dspmq`, `dspmqver`, DISPLAY-only `runmqsc`), timeouts, process-group kill.
- Discovery of installations (`dspmqver -i`, `dspmqver`) and queue managers (`dspmq -o all`).
- Queue manager state collector + evaluator; JSON snapshot (schema_version 1); `preflight`, `discover`, `collect`, `validate-config`.
- Fixed after first live capture (MQ 9.4.0.17): `dspmqver` `Primary: N/A` is now reported as unknown, not "no".
- Tests added from real captured output (MQ 9.4.0.17 Developer/LTS container): running queue manager, `Ended immediately` queue manager, `runmqsc DISPLAY QMSTATUS` reply.
- No source changes after freeze; later changes require approval and a new version.
