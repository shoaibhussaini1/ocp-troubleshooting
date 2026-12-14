# diagnostic coverage

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

Implemented and fixture-tested: alert listing/resolution, basic pod/workload/Route summaries, read-only safety, and bounded owner-UID dependency graph. Partial policy entries are listed in `../policies/catalogue.yaml`; that file explicitly records that a general policy engine is NOT_IMPLEMENTED.

## Evidence record

- Tested revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`).
- Environment: WSL2, local Python 3.14 virtual environment, fake `oc`, fake monitoring HTTP server.
- Command: `.venv/bin/python -m pytest -q` from repository root; 127 passed.
- Remaining coverage gaps: typed states, broad node/scheduling/storage/network/config policies, database/middleware adapters, full incident correlation, real cluster validation.
- Fixture tests are not live OpenShift or middleware evidence.

## Next evidence required

Do not treat this partial catalogue as comprehensive coverage. Extend code and scenario tests before changing any area to IMPLEMENTED.
