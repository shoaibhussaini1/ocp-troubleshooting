# OOMKilled (exit code 137)

The container used more memory than its `resources.limits.memory`, and the kernel killed it.

## Evidence (tools: diagnose_pod, top_usage)
- `lastState.terminated.reason=OOMKilled`, `exitCode=137`
- Current usage vs limit: `top_usage target=pods namespace=<ns> sort_by=memory`
- Node-level: if the node shows `MemoryPressure` in `cluster_health`, pods may be **evicted** instead (different problem)

## Decide
1. **Limit too low for normal load**: usage climbs to the limit under normal traffic, and the app is fine otherwise.
   Raise the limit (and the request to match, so the scheduler reserves it).
2. **Leak**: usage grows steadily over hours and restarts reset it. Raising the limit only delays it. Raise a bug with heap dump / profiling.
3. **JVM apps**: heap + metaspace + threads + direct buffers must fit in the limit.
   Prefer `-XX:MaxRAMPercentage=75` over a fixed `-Xmx` that ignores the container limit.

## Changes
- dev-qa: adjust limits in Git (Argo CD) or directly to test.
- prod tiers: read-only. Propose the new limit with the usage numbers as evidence.