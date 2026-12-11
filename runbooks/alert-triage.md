# Alert triage on OpenShift

How to work through firing alerts quickly, and what access you need.

## Scope: critical and high only
We act on **critical** and **high** alerts. Medium, low, warning and info alerts are counted but not shown
(the `settings.alert_severities` list in `config/clusters.yaml`). Look at a lower alert only when it
explains a critical/high one, e.g. a warning `KubeQuotaFullyUsed` behind a critical app-down alert.

## Flow (tools in `ocp-troubleshooter`)
1. `list_alerts cluster=<c>`: critical/high alerts firing, grouped by name, most severe first. Silenced or inhibited alerts are hidden.
2. **Find the root alert before chasing symptoms.** One fault often fires many alerts:
   | If you see... | ...these are usually symptoms of it |
   |---|---|
   | `KubeNodeNotReady` / `KubeletDown` on node X | pod NotReady/CrashLooping, `KubeDeploymentReplicasMismatch`, `TargetDown` for pods that were on X |
   | `ClusterOperatorDegraded/Down` (ingress, dns, network) | app 503s, `TargetDown`, probe failures everywhere |
   | `KubeQuotaFullyUsed` in a namespace | `KubeDeploymentReplicasMismatch`, `KubeHpaReplicasMismatch` in that namespace |
   | `etcd*` / `KubeAPIErrorBudgetBurn` | almost anything; escalate first |
   | `NodeFilesystemAlmostOutOfSpace` | evictions, `KubePodNotReady` on that node |
3. `diagnose_alert cluster=<c> alertname=<A> [namespace=<ns>]` for the root candidates. You get the rule (PromQL,
   `for:`, Red Hat runbook link), what the expression returns now, 24h history, the affected pod/workload/node/PVC
   state, and our playbook.
4. Fix it. Humans make prod changes through the change process / GitOps.
5. Weekly: `alert_noise_report hours=168` lists the alerts that fire all the time or flap. Fix, tune or delete those rules.
   Silencing without an owner and an end date only hides the problem.

## Access needed (per user or, better, per team group)
| Need | Role |
|---|---|
| See alerts, rules, query metrics (Thanos Querier) | ClusterRole `cluster-monitoring-view` |
| See silences / silenced status (Alertmanager), OpenShift 4.16+ | Role `monitoring-alertmanager-view` in `openshift-monitoring` |
| Create silences (console) | `monitoring-alertmanager-edit`. Not used by these tools: they never silence anything |

```bash
# cluster admin, once per cluster (read-only roles):
oc adm policy add-cluster-role-to-group cluster-monitoring-view <team-group>
oc adm policy add-role-to-group monitoring-alertmanager-view <team-group> -n openshift-monitoring --role-namespace openshift-monitoring
```

## Writing good alerts for our apps (PrometheusRule)
- Every alert needs `severity`, a `summary`, a `description` with `{{ $labels.namespace }}/{{ $labels.pod }}`, and a `runbook_url`.
- Use `for:` (5-15m) so short blips don't page anyone.
- `critical` should mean someone has to act now, at night if needed. If nobody acts on it, lower it to warning or delete it.
- Add an entry for every app alert to `runbooks/alert-playbooks.yaml` so `diagnose_alert` can explain it.