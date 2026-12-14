# Dependency graph and incident correlation

**Last reviewed:** 2026-12-13

Build relationships from authoritative object references and labels, retaining object UIDs and
namespace identity. Name prefixes alone are not proof of ownership. Useful edges include Pod→owner,
ReplicaSet→Deployment, Pod→PVC, PVC→PV, PV→StorageClass, Pod labels→Service selector, and
Route→Service. External dependencies require an explicit approved inventory or observed telemetry.

For each incident, distinguish root-cause evidence from correlated symptoms. Rank hypotheses using
time overlap, affected-object identity, dependency direction, and independent supporting signals.
Report alternative hypotheses, confidence, blast radius, missing evidence, and why a proposed next
step follows from the evidence. Correlation is not causation.

**Current MCP coverage:** the alert resolver groups some alerts and links some node/workload symptoms.
It does not yet build a general UID-backed dependency graph or score cross-layer hypotheses.
