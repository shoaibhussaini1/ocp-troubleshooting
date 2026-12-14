# OOMKilled (exit code 137)

**Last reviewed:** 2026-12-13

An `OOMKilled` termination reason is evidence of a memory kill. Exit code 137 alone is not enough to
prove a container exceeded its memory limit. Separate a container cgroup limit kill from node memory
pressure or another SIGKILL before choosing a remedy.

## Evidence (tools: diagnose_pod, top_usage)
- Match `lastState.terminated` to the exact container name; inspect every regular and init container.
- Record `reason`, `exitCode`, `finishedAt`, restart count, and that container's own memory request and limit.
- Check node conditions and contemporaneous eviction events for node-level `MemoryPressure`.
- Query historical per-container working-set and limit metrics over the incident window when available.
- Compare deployment/release changes and runtime settings (for example JVM heap, direct memory, and
  native allocations) with the same container identity.
- Missing metrics or access errors mean the cause is not fully established; do not treat them as zero.

## Decide
1. **Container limit pressure**: require confirmed `OOMKilled` attribution, the affected container's
   configured limit, historical demand near that limit, and node/runtime context before calculating a
   new value. State the time window and assumptions.
2. **Possible leak**: sustained growth under stable traffic is a hypothesis, not proof. Check cache
   warm-up, batch load, demand, runtime collection, and deployment changes.
3. **Node pressure or eviction**: follow the node and eviction evidence; changing the container limit
   may increase contention.
4. **JVM or other managed runtime**: include heap, metaspace, threads, direct buffers, native memory,
   and runtime-specific settings in the budget. Do not assume a universal heap percentage.

## Changes
- No automatic change is performed by this MCP server.
- If the evidence does not establish a safe target, recommend investigation and capture the missing
  metrics rather than inventing a limit.
- Route changes through the authorized deployment/change process. Validate rollout health, restarts,
  memory trend, node pressure, and dependent service recovery; retain a rollback to the prior manifest.
