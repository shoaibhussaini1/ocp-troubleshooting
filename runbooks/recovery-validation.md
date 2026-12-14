# Read-only incident recovery validation

**Last reviewed:** 2026-12-13

Run after an authorized operator reports a remediation. Use the same cluster, namespace, object
identity and evidence sources as the initial diagnosis. Record validation time and expected recovery
signals before comparing.

## Validation checklist

- Node and ClusterOperator conditions are stable and available.
- Workload generation is observed; desired/available replicas match; pods are ready and restart
  counts remain stable through the observation window.
- Route admission, Service selectors, ready endpoints, and an approved health probe succeed.
- PVC is bound/attached/mounted; storage and node pressure are not worsening.
- Alert is resolved or its signal returned to baseline; monitoring itself is available.
- Downstream dependency indicators and application errors recovered.
- Customer-facing symptoms and SLOs recover over an agreed observation period.

Do not call recovery based on one green sample or a disappeared alert. If a check is inaccessible,
stale, unsupported, or not run, mark it UNKNOWN/NOT_RUN and identify its owner. Rollback is performed
by the authorized operator under the change record, not by this MCP server.

**Current MCP coverage:** no dedicated `verify_recovery` tool is implemented yet; use existing
read-only tools and document the evidence manually.
