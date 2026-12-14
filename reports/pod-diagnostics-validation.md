# pod diagnostics validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

Pod-state summaries, previous logs, event evidence, redaction, and exact-container OOM reason attribution are fixture-tested. Broad init/sidecar/probe/config/storage/runtime diagnostics remain incomplete.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 fixture suite.
- Command: `.venv/bin/python -m pytest -q`; 127 passed.
- Result includes previous-log redaction and a multi-container fixture proving an unrelated exit 137 does not receive an OOM limit proposal.
- NOT_IMPLEMENTED: complete init/sidecar coverage, all probe types, runtime-specific memory analysis, historical leak estimation, live cluster validation.

## Next evidence required

Use the exact container identity and reason; do not treat exit code 137 alone as OOM evidence.
