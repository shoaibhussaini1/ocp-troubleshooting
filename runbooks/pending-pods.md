# Pending pods / FailedScheduling / FailedMount / Evicted

## Evidence (tools: diagnose_pod, get_events, namespace_health)
The `FailedScheduling` event message explains why the scheduler refused, for example
`0/6 nodes are available: 3 Insufficient memory, 3 node(s) had untolerated taint ...`.

| Message | Cause | Fix |
|---|---|---|
| `Insufficient cpu/memory` | No candidate node currently fits the pod's requests and other constraints | Compare historical workload demand and allocatable capacity; owners may right-size requests or plan capacity through review |
| `untolerated taint` | Pod has no toleration for infra/master/dedicated nodes | Add the toleration or fix the nodeSelector |
| `didn't match Pod's node affinity/selector` | nodeSelector label not on any node | Fix the selector or label the nodes |
| `volume node affinity conflict` | PVC bound to a zone with no free node | Check PV zone vs node zones |
| `exceeded quota` (on the ReplicaSet, not the pod) | ResourceQuota full | `namespace_health` shows quota usage; free it or raise the quota |
| `FailedMount` / `FailedAttachVolume` | PVC Pending, or a ConfigMap/Secret volume missing | Check PVC status and storage class |

**Evicted** pods (phase Failed, reason Evicted) mean the node ran out of memory or disk.
Look at the node in `cluster_health` (MemoryPressure / DiskPressure).
