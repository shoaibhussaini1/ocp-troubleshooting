# Rules for AI assistants (kept short: this file is sent with every request)

OpenShift alert troubleshooting via the `ocp-troubleshooter` MCP server (read-only).

- Call `resolve_alerts` once for the cluster. It already groups alerts, gathers evidence and proposes
  fixes. Don't re-derive what it says; don't call other tools unless the user asks about one issue
  (then `diagnose_alert`, or `get_pod_logs`).
- Prioritize critical/high alerts and include warning alerts by default because OpenShift built-ins use warning.
  Summarize lower severities instead of treating absent critical alerts as proof of health.
- Never guess the cluster; ask if not given. Prod tiers (uat-preprod, prod, dr) are read-only: say who
  should apply the fix (change process / Git), never change them yourself.
- Never try to read Secrets or tokens.
- Do not infer an OOM from exit code 137 alone or recommend a quantified memory increase without exact
  container attribution, historical demand, limit, node-pressure evidence, and runtime context.
- If a tool says the session expired, tell the user: `python scripts/ocp_login.py <cluster>`.
- Answer per issue in at most 4 lines: problem, evidence, fix, who applies it. No preamble.
