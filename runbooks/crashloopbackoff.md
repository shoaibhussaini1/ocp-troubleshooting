# CrashLoopBackOff / CreateContainerConfigError

The container starts, exits, and kubelet keeps restarting it with growing back-off (up to 5 min).

## Evidence to collect (tool: diagnose_pod)
- Exit code of the **last** termination:
  - `1` / other non-zero: application error, read the previous logs
  - `137`: SIGKILL. Confirm `reason=OOMKilled` and node/event evidence; exit 137 alone is not proof of OOM.
  - `143`: SIGTERM, often a liveness probe killing a slow-starting app
  - `127` / `126`: command not found / not executable (bad image entrypoint or args)
- Previous container logs (`get_pod_logs previous=true`): the stack trace is almost always in the last 20 lines.
- Events: `Liveness probe failed`, `Back-off restarting failed container`.

## Usual causes
| Signal | Cause | Fix |
|---|---|---|
| Stack trace about config / env var | Missing or wrong ConfigMap/Secret value | Compare with a working env; fix the ConfigMap / external secret |
| `CreateContainerConfigError` | Referenced ConfigMap/Secret or key doesn't exist | Create it or fix the name in the Deployment |
| `Connection refused` to DB/Kafka/etc. | Dependency down or NetworkPolicy blocks it | Check the dependency and NetworkPolicies in both namespaces |
| Exit 143 + `Liveness probe failed` | Probe too aggressive for startup time | Add a `startupProbe` or raise `initialDelaySeconds` / `failureThreshold` |
| `permission denied` writing a path | Image expects root; OpenShift runs a random UID | Make the path group-writable (GID 0) in the image or mount an emptyDir |

## Changes
- **dev-qa**: you may roll out the fix yourself (or via Argo CD).
- **uat-preprod / prod / dr**: read-only for us. Write the evidence + fix into the ticket and hand to the owning team / change process.
