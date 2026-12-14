# Project identity

**Last reviewed:** 2026-12-13

`ocp-troubleshooting` is a local Python MCP server for read-only, evidence-based OpenShift troubleshooting. It is intended for platform and application engineers using their own OpenShift identity and approved RBAC. This checkout is an existing alert/workload troubleshooting server, not yet the full enterprise diagnostic intelligence system described in the supplied specification.

The server is not an agent installed in a cluster and must not mutate production resources. See [current state](03-CURRENT-STATE.md) and [security](09-SECURITY.md).
