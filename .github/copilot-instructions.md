# Copilot instructions

Follow `AGENTS.md` and preserve the read-only safety boundary.
Call `resolve_alerts` once for broad alert triage; warning alerts are included by default.
Use `diagnose_application` to inspect observed dependency edges for a named workload.
Do not infer OOMKilled from exit code 137 alone or suggest a numeric memory increase without sufficient historical and runtime evidence.
State missing or denied evidence explicitly. Never read Secret values.
Production changes are performed by authorized operators through approved change control.
Answer concisely with issue, evidence, justified next steps, and responsible owner.
