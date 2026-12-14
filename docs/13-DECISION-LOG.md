# Decision log

**Last reviewed:** 2026-12-13

| Decision | Rationale |
|---|---|
| Keep execution local over MCP stdio | Preserves user identity and avoids a new in-cluster service |
| Keep diagnostic server read-only | Production changes belong to authorized operators and change control |
| Include warning alerts by default | OpenShift built-ins commonly use warning; absence of critical alerts is not health proof |
| Avoid fixed OOM multiplier advice | Safe sizing needs exact container, historical demand, node pressure, and runtime context |
| Keep unavailable evidence distinct | Permission or telemetry gaps must not appear healthy or nonexistent |
