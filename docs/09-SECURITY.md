# Security

**Last reviewed:** 2026-12-13

The intended safety boundary is local user authentication, tier-specific kubeconfigs, explicit cluster selection, read-only `oc` verbs, denied Secret reads, GET-only monitoring APIs, TLS verification, output redaction, bounded calls/logs, and audit records. Humans make changes through approved processes.

Fixture tests passed for blocked write verbs, denied Secret/token resources, and redaction cases. The broader security review remains incomplete: typed permission/auth/network errors, allow-list bypasses, SSRF and path/input validation, audit content, TLS policy, log/prompt injection, and redaction across exceptions/reports still need dedicated review and scanning. Secret values must never be collected.
