# Architecture

**Last reviewed:** 2026-12-13

```text
Copilot / Devin / MCP client
          │ stdio
          ▼
Python MCP server ── deterministic analyzers ── runbooks/playbooks
      │                           │
      ├── read-only oc CLI        └── compact findings
      └── GET-only monitoring APIs (Thanos / Alertmanager)
                    │
                    ▼
            authorized OpenShift APIs
```

The worktree now has a bounded dependency graph builder that uses owner UIDs, observed Service
selectors and Route/PVC/PV/node references. It is exposed as `diagnose_application`; the graph does
not establish external dependency health or causation. `diagnose_configuration` performs scoped
read-only configuration checks for workload references, ConfigMap key names, pod events, SCC
assignment, direct service-account role bindings, and static namespaced Istio resources. Secret data
is never read. Target evolution adds a general policy engine, typed findings, and cross-layer
root-cause analysis.
Credentials stay in local user contexts; Secrets are denied. See `src/server.py`, `src/oc.py`,
`src/monitoring.py`, `src/analyzers.py`, and `src/alerts.py`.
