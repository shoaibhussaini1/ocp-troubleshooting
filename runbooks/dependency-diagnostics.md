# Application dependency diagnostics

**Last reviewed:** 2026-12-13

Treat downstream checks as read-only observations and label each boundary separately: DNS, network
reachability, TLS, application authentication, authorization, service health, and workload impact.
A timeout does not prove a database is down; an application authorization error does not prove a
network failure.

## Dependency evidence

- Start from pod owner references, environment/volume reference metadata (without Secret values),
  service endpoints, routes, events and bounded application error logs.
- Identify dependency endpoints from approved non-sensitive configuration or an operator inventory.
- Query existing Prometheus/Thanos indicators for Kafka availability/ISR/consumer lag, MongoDB
  replica state/connections, Oracle listener/session/tablespace indicators, Redis health, or external
  API probes only when the metrics are present and permissions allow.
- State time window, evidence source, observation boundary, missing telemetry, confidence and the
  responsible team. Never attempt writes, offset resets, connector changes, DDL, or session kills.

No database credentials should be requested. Permission errors are reported as PERMISSION_DENIED;
they are not converted into dependency-not-found or healthy states.

**Current MCP coverage:** workload logs and generic Prometheus queries exist. Dedicated MongoDB,
Oracle, Kafka, Schema Registry, Redis, and external API adapters are not implemented.
