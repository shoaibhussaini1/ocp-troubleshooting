# token budget validation

**Status:** VERIFIED_LOCAL_ESTIMATE
**Last reviewed:** 2026-12-13

The project's token-budget utility measured fixed advertised-tool and instruction costs for current local profiles.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 Python 3.14 local virtual environment.
- Command: `.venv/bin/python scripts/token_budget.py`.
- Result: alerts profile: 3 tools, ~1,167 fixed tokens/request; full profile: 21 tools, ~4,257 fixed tokens/request. Full adds two upstream server definitions beyond this estimate.
- These are local estimates of tool schemas/instructions; actual model tokenization and runtime output vary.

## Next evidence required

Rerun after changing tool definitions or instructions; do not present estimates as measured provider billing.
