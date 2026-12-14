# Feature matrix

**Last reviewed:** 2026-12-13

| Area | Current status | Evidence / gap |
|---|---|---|
| MCP stdio, local `oc`, tier kubeconfigs | IMPLEMENTED | Existing source and tests; live cluster not verified |
| Alerts and monitoring GETs | IMPLEMENTED | Existing rules/alerts/query code; warning now included by default |
| Pods, workloads, Routes, events, runbooks | PARTIAL | Basic tools exist; exact owner/container and failure coverage incomplete |
| Node diagnostics | PARTIAL | Conditions and `top` summary only; PSI/filesystem/runtime/network scope absent |
| Scheduling | PARTIAL | Pending event text; no eligibility matrix/simulation |
| Storage | PARTIAL | Basic PVC status and metric evidence; no PV/CSI attachment graph |
| Networking, DNS, TLS, service mesh | PARTIAL | Route chain plus static namespaced Istio summaries; no policy-flow, DNS/TLS probes, proxy-sync, or live-traffic validation |
| Security/config references | PARTIAL | ConfigMap key-name checks, Secret reference/event evidence, SCC assignment, and direct SA bindings; no Secret reads or complete effective-RBAC calculation |
| MongoDB/Oracle/Kafka/Schema Registry/Redis | NOT_IMPLEMENTED | No dedicated adapters |
| Dependency graph and incident correlation | PARTIAL | `diagnose_application` builds observed UID/selector edges; no cross-layer root-cause scoring |
| Policy catalogue and structured finding states | PARTIAL | Descriptive catalogue covers two existing analyzers; no general policy engine or typed finding model |
| Recovery validation | RUNBOOK_ONLY | Procedure exists; no MCP tool |
