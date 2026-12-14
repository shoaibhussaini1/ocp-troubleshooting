# Implementation roadmap

**Last reviewed:** 2026-12-13

1. Fix correctness and security regressions: package/script paths, typed errors, correlation identities, bounded collections, warning coverage, evidence-safe OOM handling.
2. Establish structured finding and policy contracts with fixture-driven tests.
3. Implement cluster/node/pod/workload/scheduling/storage/network/config evidence collectors.
4. Extend the bounded UID-backed graph with more resource relationships and deterministic cross-layer incident correlation.
5. Add optional, read-only middleware adapters only after inspecting their actual API contracts.
6. Extract handbook issue IDs and build a truthful 180-entry coverage matrix.
7. Run scenario, MCP, security, performance, token and live integration validation; update reports from actual results.

Each phase remains incomplete until code and tests support its status. Real OpenShift and middleware tests require an authorized environment.
