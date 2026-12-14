# Pending pod and scheduling diagnostics

**Last reviewed:** 2026-12-13

Use `diagnose_pod`, `get_events`, `namespace_health`, and (where available) a node inventory to
investigate a Pending or Unschedulable pod. Capture its UID, owner references, scheduler name,
scheduling gates, priority, requests, selectors, affinity, tolerations, topology constraints, and PVCs.

## Interpret scheduler evidence

Read the newest `FailedScheduling` event and preserve its complete reason. Inspect candidate node
readiness, cordon state, labels, taints, allocatable resources, existing requests, maximum pod count,
and topology. Check ResourceQuota/LimitRange and the PVC/PV zone or node affinity. A single scheduler
message may list multiple independent blockers.

Return a candidate-node matrix with each failed constraint and any remaining constraints. Resource
availability from point-in-time metrics is approximate and does not model scheduler reservations,
preemption, or concurrent placements perfectly. Do not advise removing affinity or tolerations or
lowering requests without workload and policy context.

## Safe next steps

The owning app/platform/storage team verifies why the scheduling constraint exists and proposes a
manifest or capacity change. This MCP server does not change requests, labels, taints, quota, or pod
placement. Validate by observing a new scheduling event and the resulting pod readiness; retain the
prior manifest for rollback.

**Current MCP coverage:** basic Pending status and events are present. Full candidate-node eligibility
analysis and topology/resource simulation are not implemented yet.
