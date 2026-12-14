# dependency graph validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

`diagnose_application` builds a bounded graph for observed workload owner UIDs, service selectors, Route targets, PVC/PV references, and pod node placement. DeploymentConfig→ReplicationController ownership is also supported in the graph builder.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); WSL2 Python 3.14, fake `oc` fixtures.
- Commands: `.venv/bin/python -m pytest tests/test_dependencies.py tests/test_tools.py::test_diagnose_application_builds_uid_backed_dependency_chain -q` (7 passed in the recorded focused run); full suite (127 passed).
- Graph test verifies matching owner UIDs, Service selectors, Route target, PVC/PV, and cluster-scoped PV display; unrelated owner UID is not connected.
- Not covered: real API pagination, cross-namespace relationships, endpoint/network flows, external dependencies, live OpenShift.

## Next evidence required

Do not interpret a configured edge as proof of dependency availability or causation.
