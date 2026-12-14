# Current state

**Last reviewed:** 2026-12-13

The fork work began at `krishnamanaiducloud/ocp-troubleshooting` commit `daa47c8`. The upstream PR branch is based on the parent repository `shoaibhussaini1/ocp-troubleshooting` commit `5d227fe`, preserving its `dev/test/prod` inventory. The branch is `codex/upstream-enterprise-diagnostic-intelligence`.

Implemented in this worktree: warning alerts are in the default severity focus; OOM advice no longer chooses the first limited container or invents a fixed 1.5x memory target; runbooks now cover node, scheduling, storage, networking, config/secret references, dependencies, correlation limits, and recovery checks.

Implemented in this worktree: bounded `diagnose_application` dependency discovery with UID-backed owner edges and observed Service/Route/PVC/PV/node relationships, backed by fixture tests. A partial descriptive policy catalogue and a separate additional OpenShift/middleware issue index are also present.

Also implemented in this worktree: `diagnose_configuration` for workload ConfigMap references/key-name checks, Secret reference names with selected pod events, selected-pod SCC assignment, direct service-account Role/ClusterRole bindings, and static summaries of installed namespaced Istio resources. It does not read Secret objects or prove effective RBAC, proxy sync, or live traffic behavior.

Validation: the latest full WSL2 fixture suite passed 127 tests. The focused configuration/safety run passed 68 tests. Syntax compilation and diff-integrity checks passed. No live integration ran.

Not implemented: general policy engine, comprehensive evidence/result model, cross-layer root-cause scoring, full node/scheduling/storage/network/security collectors, database/middleware adapters, recovery tool, required performance/security acceptance, and real OpenShift validation. The handbook issue IDs are extracted and mapped in `reports/handbook-180-coverage.yaml`; most statuses remain partial, optional, runbook-only, or unverified. See [validation](08-TESTING-AND-VALIDATION.md).
