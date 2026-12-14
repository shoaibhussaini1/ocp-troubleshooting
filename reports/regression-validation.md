# regression validation

**Status:** PASS_FIXTURE_SUITE
**Last reviewed:** 2026-12-13

The repository's automated unit, fake-adapter, safety, setup, and MCP stdio regression suite passed.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 Python 3.14 local virtual environment.
- Command: `.venv/bin/python -m pytest -q` from repository root.
- Result: 127 passed in 25.77 seconds, including workload configuration scenarios and safety checks.
- MCP stdio is tested with subprocess/fake `oc`; this does not establish live cluster connectivity.

## Next evidence required

Rerun the same suite after subsequent code changes and tie any future result to the tested commit.
