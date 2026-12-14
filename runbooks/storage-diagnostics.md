# OpenShift storage diagnostics

**Last reviewed:** 2026-12-13

Trace the read-only relationship chain: workload/pod → PVC → PV → StorageClass → CSI driver and
controller/node pods → VolumeAttachment → hosting node. Preserve namespace, object names and UIDs.

## Evidence checklist

- PVC phase, requested/actual capacity, access modes, volume mode, selected node, events, and
  StorageClass provisioner/allowVolumeExpansion/topology.
- PV phase, claim reference, capacity, reclaim policy, CSI driver, and node/zone affinity.
- Pod `FailedMount`/`FailedAttachVolume` events and the exact volume reference.
- CSI controller and node plugin readiness, relevant operator conditions, VolumeAttachment state,
  and backend health metrics where authorized.
- Capacity and inode metrics over the incident window. Missing telemetry is UNKNOWN, not zero.

## Common interpretations

`Pending` can reflect provisioning, quota, topology, unsupported access mode, or a missing class.
`Multi-Attach` requires checking which node owns the attachment and whether the storage mode supports
the requested sharing. A stuck `FilesystemResizePending` needs CSI and filesystem evidence.
Do not delete PVC/PV objects or suggest expanding a claim without confirming backend capacity,
StorageClass policy, workload impact, and snapshot/backup posture.

**Current MCP coverage:** namespace health reports basic PVC phase and alert handling can query
volume metrics. PV/CSI/VolumeAttachment chain tracing and storage backend diagnosis are not implemented.
