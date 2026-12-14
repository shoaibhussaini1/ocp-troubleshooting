# ocp-troubleshoot-mcp

Team-shared MCP setup so **GitHub Copilot (VS Code)** and **Devin Desktop** can troubleshoot our
OpenShift clusters safely. Clone it, run one setup script, log in, and ask the assistant
"resolve alerts on prod".

**Default = alerts mode**: one server, three tools, and one call (`resolve_alerts`) that returns
grouped issues with evidence and justified next steps, using as few tokens as possible
(see [Token budget](#token-budget)). `--profile full` adds the general troubleshooting tools and the two upstream servers below.

```
 VS Code + Copilot  ─┐                        ┌─> ocp-troubleshooter      (this repo, Python)   read-only, ALL clusters
 Devin Desktop      ─┼── MCP over stdio ──────┼─> openshift-nonprod       (Red Hat kubernetes-mcp-server)  dev, no deletes
 (on your laptop)   ─┘   (runs locally)       └─> openshift-prod-readonly (Red Hat kubernetes-mcp-server)  test / prod / dr, read-only
                                                     │
                                  your own `oc login` token, per tier kubeconfig, your own RBAC
```

Nothing is deployed to the clusters. Each engineer runs the servers locally with **their own**
OpenShift login, so the cluster's RBAC and audit logs see the real person.

## Why three servers

| Server | What it's for | Tools |
|---|---|---|
| `ocp-troubleshooter` | Opinionated, read-only diagnosis using bounded `oc` reads and deterministic analysis. | Workloads: `list_clusters`, `cluster_health`, `namespace_health`, `find_unhealthy_pods`, `diagnose_workload`, `diagnose_configuration`, `diagnose_application`, `diagnose_pod`, `check_route`, `get_events`, `get_pod_logs`, `describe_resource`, `top_usage`, `list_runbooks`, `get_runbook`. **Alerts:** `resolve_alerts`, `list_alerts`, `diagnose_alert`, `alert_noise_report`, `list_silences`, `query_metrics`. Prompts: `triage`, `handover_note`, `alert_triage` |
| `openshift-nonprod` | Generic get/list/logs plus **changes** on dev (scale, apply a fix) | upstream `core` + `config` toolsets, deletes disabled |
| `openshift-prod-readonly` | Generic browsing of any resource on test / prod / dr | upstream, `read_only = true` |

## Safety model (several independent locks)

| Layer | Prod tiers | dev |
|---|---|---|
| OpenShift RBAC (your user) | read-only | admin |
| Separate kubeconfig per tier (`~/.kube/ocp-mcp/{prod,nonprod}.kubeconfig`) | the writable server never has a prod token | |
| Upstream server mode | `read_only = true` + `--read-only` flag | `disable_destructive = true` (no deletes) |
| `ocp-troubleshooter` code | only `get/describe/logs/adm top/whoami` can execute, no shell, names validated | same |
| Secrets | `denied_resources` Secret + OAuth tokens in both TOMLs; troubleshooter blocks them in code | same |
| Redaction | passwords, bearer/JWT/`sha256~` tokens, keys, URL credentials scrubbed before the model sees output | same |
| Client approval | Devin: `.devin/config.json` auto-allows read-only servers, **asks** for nonprod, denies deletes. VS Code asks before non-read-only tools. | |
| Alerting APIs | GET-only client, fixed allow-list of `/api/...` paths, can't create/expire silences; uses your `oc whoami -t` token, which is never shown or logged | same |
| Audit | every `oc` command and monitoring API call (incl. PromQL text) the AI ran → `~/.ocp-mcp/audit.log` (JSON lines) | |
| Instructions | `AGENTS.md` / `.github/copilot-instructions.md`: humans apply prod changes | |

> **Data note:** logs and events the tools return are sent to the AI provider (GitHub Copilot / Devin).
> Redaction is best effort. Confirm with security that this is acceptable for prod logs before rolling out.

## Quick start (every teammate, ~5 minutes)

Prerequisites: Python 3.10+, `oc` CLI, Git. Only for `--profile full`: Node.js (`npx`) or the
`kubernetes-mcp-server` binary on PATH / in `./bin/`.

```bash
git clone https://gitlab.example.internal/platform/ocp-troubleshoot-mcp.git
cd ocp-troubleshoot-mcp

python scripts/setup.py                 # alerts mode (default). Everything: --profile full
python scripts/ocp_login.py all         # or one at a time: dev, test, prod, dr  (--web for SSO)
python scripts/doctor.py                # everything green?
```

Then open the folder:
- **VS Code**: Copilot Chat → **Agent** mode → tools icon → `ocp-troubleshooter` should be listed (start it if prompted).
- **Devin Desktop**: open the folder; the servers come from `.devin/mcp_config.local.json`.

Want the tools in every project, not just this folder? `python scripts/setup.py --scope user`.
Only one client? `--clients vscode` or `--clients devin`. Copilot CLI: add `copilot-cli`.

Tokens expire (typically daily). When a tool says *session expired*, rerun `python scripts/ocp_login.py <cluster>`.

## Example asks

Alerts mode:
- "resolve alerts on prod" / "resolve alerts on test in namespace payments"
- "more on issue #2" (the model then uses `diagnose_alert` for that one alert only)

Full profile:

- "Use ocp-troubleshooter. What's unhealthy on prod right now?"
- "Payments API on test, namespace `payments`, is returning 503. Find out why."
- "Why does pod `api-7d9f-abcde` in `shop` on dev keep restarting? Suggest the fix."
- "Write an on-call handover note for prod." (VS Code: `/mcp.ocp-troubleshooter.handover_note`)
- "What critical and high alerts are firing on prod and what's the root cause?" (VS Code: `/mcp.ocp-troubleshooter.alert_triage`)
- "Explain KubePersistentVolumeFillingUp in namespace `payments` on test and how much time we have."
- "Which alerts were the noisiest on prod this week? Propose threshold or `for:` changes."
- VS Code slash prompt for a structured investigation: `/mcp.ocp-troubleshooter.triage`

## Alert severity focus

The alert tools prioritize **critical** and **high** alerts and include actionable **warning** alerts by
default. Medium, low and info alerts are summarized. Change the team-wide list in `config/clusters.yaml`:

```yaml
settings:
  alert_severities: [critical, high, warning]
```

OpenShift's built-in alerts only use `critical`, `warning` and `info`; `high`, `medium` and `low` come from
app teams' own PrometheusRules. Built-in **warning** alerts such as `KubePodCrashLooping`,
`KubeDeploymentReplicasMismatch` and `ClusterOperatorDegraded` are included. For every severity, use
`list_alerts severity=all`. `diagnose_alert` still explains any named alert.

## Token budget

Tokens are spent in two places. Each tool definition, the server instructions and AGENTS.md are
**re-sent on every model request**. And **every tool call is another request** that also re-sends
the conversation so far. So the cheapest setup has few tools and needs few calls.

| | `--profile full` | alerts mode (default) |
|---|---|---|
| Tools advertised | 21 + two upstream servers | 3 (`resolve_alerts`, `diagnose_alert`, `get_pod_logs`) |
| Fixed cost per request (`python scripts/token_budget.py`) | ~4,257 + upstream servers | **~1,167** |
| Calls to get from "alerts firing" to fixes | 3-6 (list, then diagnose each, then logs) | **1** (`resolve_alerts`) |
| Tool output (test data, 2-4 issues) | ~500-1,500 tokens over 3-5 calls | ~150-350 tokens, 1 call |
| **Rough total for one "fix the alerts" chat** | 4-6 requests x ~4,257+ = **17-26k+** | 2 requests x ~1,167 + output = **~2.7k** |

What `resolve_alerts` does on your laptop, so the model doesn't have to spend tokens on it:
- prioritizes critical/high and includes warning alerts, drops silenced and inhibited alerts, and counts lower severities in one line;
- groups alerts by root object (node, operator, workload, PVC). Pod alerts and the deployment alert for the same app become one issue;
- links symptoms to causes ("likely a symptom of #1 (its node worker-3 is alerting)");
- reads only the evidence that matters: exit code, the last two warning events, and up to four distinct **error** lines from the crashed container's previous logs (repeats with different timestamps are collapsed);
- returns evidence-linked next steps and the responsible team. It does not invent a memory target or execute changes.

Habits that save more:
- Use the **`fix_alerts`** prompt (VS Code: `/mcp.ocp-troubleshooter.fix_alerts`). It tells the model to make one call and answer in at most four lines per issue.
- Name the cluster (and namespace) in your first message, so no round trip is spent asking.
- Start a **new chat** for each incident. Old tool output in a long chat is re-sent with every request.
- A small/cheap model is enough in alerts mode, because the server has already done the analysis. Switch to a stronger model only for a deep dive.
- `diagnose_alert` defaults to `detail=brief`; ask for `full` only when needed.

## Maintainer checklist (once)

1. **Edit `config/clusters.yaml`** with the real API URLs and commit. (No secrets in it.)
2. **Copilot Business/Enterprise:** an org owner must enable the **"MCP servers in Copilot"** policy, or the servers won't show up in VS Code.
3. **Pin the upstream server**: once tested, `python scripts/setup.py --k8s-mcp-version <x.y.z>` (or set `K8S_MCP_VERSION`) and put that in the team instructions. `latest` can change under you.
4. **No internet on laptops?** Download the `kubernetes-mcp-server` release binaries for Windows/macOS/Linux
   once, publish them to the GitLab **generic package registry**, and have people drop the binary into `./bin/`.
   Set `PIP_INDEX_URL` to your Nexus/Artifactory PyPI mirror for `pip install`.
5. Protect `main`, require MR approval + green pipeline. Changes to the TOMLs, `oc.py` or `monitoring.py` are security changes.
6. **Alert access**: give the team group the read-only roles `cluster-monitoring-view` (alerts, rules, metrics) and,
   on 4.16+, `monitoring-alertmanager-view` in `openshift-monitoring` (silences). Commands are in `runbooks/alert-triage.md`.
   The tools find the Thanos/Alertmanager routes from the `console:` URL; override with `thanos_url` / `alertmanager_url`
   in `clusters.yaml` if your routes differ. If the `*.apps` certificate is from an internal CA, set `monitoring_ca_file`.

## Repo layout

```
config/clusters.yaml           cluster inventory + output limits (shared, committed)
config/k8s-mcp-*.toml          upstream server policy per tier (read_only, denied Secrets, disabled tools)
src/ocp_troubleshooter/        canonical Python package for the custom MCP server
  oc.py                        the ONLY code that runs oc: verb allow-list, secret block, redaction, audit
  analyzers.py                 pure functions: JSON -> short findings (unit tested)
  monitoring.py                GET-only client for Thanos Querier + Alertmanager (bearer token stays internal)
  alerts.py                    pure functions: rules/alerts/silences JSON -> short findings
  dependencies.py              UID-backed observed workload dependency graph
  server.py                    MCP tools + prompts
src/*.py                       compatibility wrappers for legacy flat imports
runbooks/*.md                  team runbooks the assistant reads via get_runbook
runbooks/alert-playbooks.yaml  per-alert meaning / causes / checks / fix, shown by diagnose_alert (40+ OpenShift alerts)
policies/                      partial diagnostic registry and separate OpenShift/middleware issue index
docs/                          project continuity docs; reports/ records coverage and validation
scripts/setup.py               venv + client config generation (VS Code, Devin, Copilot CLI); --profile alerts|full
scripts/token_budget.py        fixed token cost per request for each profile
scripts/ocp_login.py           login into per-tier kubeconfig, renames contexts to dev/prod/...
scripts/doctor.py              health check of a teammate's setup
AGENTS.md                      rules the assistants follow
.devin/config.json             Devin tool permissions (allow / ask / deny)
tests/                         pytest with a fake `oc`: tools, safety rules, scripts, real stdio round-trip
.gitlab-ci.yml                 CI for GitLab merge requests
.github/workflows/test.yml     same checks for GitHub Actions
Jenkinsfile                    same checks for Jenkins (Docker agent)
```

## Contributing

- **New runbook**: add `runbooks/<kebab-name>.md` (first line = title). It's instantly available via `get_runbook`.
- **Dependency graph**: `diagnose_application` reports observed owner-UID, Service selector, Route target, PVC/PV, and pod-node edges. It does not probe external middleware or infer causation.
- **Configuration/security**: `diagnose_configuration` inspects ConfigMap key names and optional references, Secret reference names and pod events, SCC assignment, direct service-account role bindings, and static namespaced Istio configuration. It never reads Secret objects or values; effective RBAC and live mesh behavior are not fully established.
- **New alert playbook** (e.g. for our own app alerts): add an entry keyed by the exact alertname to
  `runbooks/alert-playbooks.yaml` (keys: `meaning`, `causes`, `check`, `fix`, `runbook`). CI validates the file.
  If a pod problem should point to it, add it to `HINTS` in `analyzers.py`.
- **New tool**: add a function with `@tool` in `server.py`. Call `oc().run/json` only with read verbs;
  validate every user-supplied name with `valid_name` / `valid_namespace` / `valid_kind`; add a fixture-based test.
- Run `pip install -r requirements-dev.txt && python -m pytest -q` before opening an MR/PR.
- **Windows**: the tests run `tests/bin/fake_oc.py` directly, which relies on its `#!` line, so on plain Windows many
  tests fail with `WinError 193`. Run the suite in WSL (with a Linux distribution installed) or rely on CI.

## CI

`.gitlab-ci.yml`, `.github/workflows/test.yml` and `Jenkinsfile` run the same steps on Python 3.12: install
`requirements-dev.txt`, validate `config/*.toml`, `.devin/config.json` and `config/clusters.yaml`, run
`python -m pytest -q`, then print the per-request token cost (`scripts/token_budget.py`). If runners can't reach
pypi.org, set `PIP_INDEX_URL` to your mirror. Keep the three files in step when you change a check.

## Troubleshooting the setup

| Symptom | Fix |
|---|---|
| Servers missing in VS Code | Org policy (maintainer step 2); open the **repo folder** (workspace scope) or use `--scope user`; Copilot Chat must be in Agent mode |
| `openshift-*` server fails to start | Not logged in yet (its kubeconfig doesn't exist) → `ocp_login.py`; or `npx` blocked → use the binary in `./bin/` |
| "session expired" | `python scripts/ocp_login.py <cluster>` |
| `x509: certificate signed by unknown authority` on login | set `ca_file:` for that cluster in `clusters.yaml` |
| Your `.vscode/mcp.json` had comments | setup won't overwrite it; it writes `mcp.ocp-mcp.json` next to it, copy the entries over |
| Alert tools say Forbidden | Missing `cluster-monitoring-view` (alerts) or `monitoring-alertmanager-view` (silences); see `runbooks/alert-triage.md` |
| Alert tools: TLS / cannot reach | Set `monitoring_ca_file`, add the `*.apps` domain to `NO_PROXY`, or set `thanos_url` explicitly |
| What did the AI actually run? | `~/.ocp-mcp/audit.log` |
