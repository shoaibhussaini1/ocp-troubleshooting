# OpenShift node diagnostics

**Last reviewed:** 2026-12-13

Use this procedure for NodeNotReady, pressure conditions, widespread pod failures on one host,
CRI-O/kubelet alerts, or a suspected machine configuration problem. This server does not SSH to nodes,
read host files, or create privileged debug pods.

## Establish the affected node and time window

Start with `cluster_health`, `list_alerts`, and `diagnose_alert`. Inspect the Node object and recent
events using read-only `oc get`/`oc describe` access. Record the node name, UID, role labels,
`Ready`/pressure conditions, transition times, taints, unschedulable state, and the affected pod UIDs.
An inaccessible Node object is UNKNOWN/PERMISSION_DENIED, not healthy.

## Check host and workload evidence

- `Ready=False` or `Unknown`: capture condition reason/message, last heartbeat, kubelet and CRI-O
  alerts, Machine/MachineSet ownership, and events.
- `MemoryPressure`, `DiskPressure`, or `PIDPressure`: correlate condition timestamps with pod
  eviction/restart events, allocatable capacity, requests/limits, and telemetry.
- CPU saturation/throttling: compare node and per-container usage, requests, limits, throttling,
  and time-aligned application latency. A high load average alone does not prove CPU starvation.
- Filesystem/inodes: use available node-exporter/kubelet metrics and events. Metrics missing or
  stale must be reported as missing evidence, never as zero usage.
- Network: correlate interface, CNI/OVN, packet-drop and DNS telemetry with affected pods. Do not
  infer a host routing failure from one application timeout.

## Escalation and recovery

If host-level inspection is required, ask the authorized platform operator to use the approved
OpenShift node-debug procedure under change control. The operator should return sanitized,
time-bounded output. Do not request credentials or run `oc debug`, `exec`, `ssh`, drain, or reboot.

After operator remediation, use `verify_recovery` only if available; otherwise repeat the same
read-only checks and compare node conditions, operator health, pod placement, and service probes.
Rollback belongs to the operator's change procedure. A node Ready condition alone does not prove
workload recovery.

**Current MCP coverage:** cluster/node condition summaries and alert evidence exist. Full CPU,
memory PSI, disk/inode, CRI-O, kernel, and node dependency analysis is not implemented yet.
