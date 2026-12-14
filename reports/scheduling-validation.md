# scheduling validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

Pending/Unschedulable status and scheduler event text are covered by existing fixture tests. A per-node eligibility matrix and scheduling simulation are not implemented.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 fixture suite.
- Command: `.venv/bin/python -m pytest -q`; 127 passed, including Pending/Unschedulable fixtures.
- Result: fixture validates a Pending pod and `Unschedulable` state; event fixture contains insufficient memory.
- NOT_IMPLEMENTED: candidate-node matrix, affinity/taints/topology/quota/PVC constraint combination, scheduler simulation, live validation.

## Next evidence required

Do not recommend request reduction or constraint removal without demand and owner context.
