# incident correlation validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

The alert resolver groups limited issue types and links some node/workload symptoms. The new dependency graph supplies observed relationships for a named application. No cross-layer root-cause scoring or alternative-hypothesis confidence model exists.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 fixtures.
- Command: `.venv/bin/python -m pytest -q`; 127 passed, including alert grouping and node/workload symptom link fixtures.
- Cross-layer scenario and real incident evidence: NOT_RUN.
- Limitation: grouped correlation is deterministic but does not prove causality.

## Next evidence required

Do not claim a root cause without independent evidence and time alignment.
