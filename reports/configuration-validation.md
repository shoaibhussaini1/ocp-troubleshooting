# configuration validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

`diagnose_configuration` checks Deployment, StatefulSet, DaemonSet, DeploymentConfig, Job, and CronJob pod templates for ConfigMap references and key names, including optional key/object references; it also reports Secret reference metadata plus pod events, SCC assignment, direct service-account Role/ClusterRole bindings, and static namespaced Istio configuration. Secret/token reads remain blocked. Complete effective-RBAC calculation, external-secret controller validation, and typed permission states remain partial or unimplemented.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 fixture suite.
- Focused command: `.venv/bin/python -m pytest -q tests/test_configuration.py tests/test_safety.py`; 68 passed, including reference extraction, optional references, all seven Istio resource summaries, key-name-only ConfigMap output, Secret read blocking, SCC/RBAC, unsupported APIs, denied reads, invalid inputs, generic resource descriptions, and page truncation.
- Full command: `.venv/bin/python -m pytest -q`; 127 passed in 25.77 seconds.
- Syntax compilation and `git -c core.whitespace=cr-at-eol diff --check` passed.
- Config validation: `PYTHONPATH=src .venv/bin/python .tmp_validate.py` passed JSON/TOML/YAML parsing and canonical imports; temporary script removed after validation.
- No live cluster RBAC/SCC/Secret-reference/Istio/external-secret-controller validation ran.

## Next evidence required

Keep Secret values out of all tool output; permission denial must remain explicit. Add live validation only against an authorized test cluster with read-only credentials.
