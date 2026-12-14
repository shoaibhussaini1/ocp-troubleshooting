"""Alert troubleshooting, against a fake Thanos/Alertmanager HTTP server and the fake `oc`."""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import ts

TOKEN = "sha256~FAKEtokenFAKEtokenFAKEtoken1234"
RULE_FILE = ("/etc/prometheus/rules/prometheus-k8s-rulefiles-0/"
             "openshift-monitoring-kubernetes-monitoring-rules-1b2c3d4e-0000-1111-2222-333344445555.yaml")
CRASH_EXPR = 'max_over_time(kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"}[5m]) >= 1'


def alert(alertname, sev, state="firing", minutes=60, value="1", **labels):
    return {"labels": {"alertname": alertname, "severity": sev, **labels}, "state": state,
            "activeAt": ts(minutes), "value": value, "annotations": {}}


RULES = {"status": "success", "data": {"groups": [
    {"name": "kubernetes-apps", "file": RULE_FILE, "rules": [
        {"type": "alerting", "name": "KubePodCrashLooping", "query": CRASH_EXPR, "duration": 900,
         "labels": {"severity": "warning"}, "health": "ok",
         "annotations": {"description": "Pod {{ $labels.namespace }}/{{ $labels.pod }} is in waiting state (reason: CrashLoopBackOff).",
                         "runbook_url": "https://github.com/openshift/runbooks/blob/master/alerts/KubePodCrashLooping.md"},
         "alerts": [alert("KubePodCrashLooping", "warning", minutes=45, namespace="shop", pod="api-7d9f-abcde", container="api")]},
        {"type": "alerting", "name": "KubeDeploymentReplicasMismatch", "query": "kube_deployment_spec_replicas != kube_deployment_status_replicas_available",
         "duration": 900, "labels": {"severity": "warning"}, "health": "ok", "annotations": {"summary": "Deployment has not matched the expected number of replicas."},
         "alerts": [alert("KubeDeploymentReplicasMismatch", "warning", namespace="shop", deployment="api")]},
        {"type": "alerting", "name": "KubePersistentVolumeFillingUp", "query": "kubelet_volume_stats_available_bytes / kubelet_volume_stats_capacity_bytes < 0.15",
         "duration": 3600, "labels": {"severity": "warning"}, "health": "ok", "annotations": {},
         "alerts": [alert("KubePersistentVolumeFillingUp", "warning", state="pending", minutes=5, namespace="shop", persistentvolumeclaim="data")]},
        {"type": "alerting", "name": "CPUThrottlingHigh", "query": "throttling > 0.25", "duration": 900,
         "labels": {"severity": "info"}, "health": "ok", "annotations": {},
         "alerts": [alert("CPUThrottlingHigh", "info", namespace="billing", pod="pay-1-aaaaa", container="pay")]},
        {"type": "recording", "name": "namespace:container_cpu:sum", "query": "sum(x)"},
    ]},
    {"name": "kubernetes-system-kubelet", "file": "/etc/x/openshift-monitoring-kubernetes-monitoring-rules.yaml", "rules": [
        {"type": "alerting", "name": "KubeNodeNotReady", "query": 'kube_node_status_condition{condition="Ready",status="true"} == 0',
         "duration": 900, "labels": {"severity": "critical"}, "health": "ok",
         "annotations": {"summary": "Node is not ready."},
         "alerts": [alert("KubeNodeNotReady", "critical", minutes=20, node="worker-3")]},
    ]},
    {"name": "payments-slo", "file": "/etc/x/billing-payments-alerts.yaml", "rules": [
        {"type": "alerting", "name": "PaymentsApiHighErrorRate", "query": 'rate(http_requests_total{code=~"5.."}[5m]) > 0.05',
         "duration": 300, "labels": {"severity": "High"}, "health": "ok",
         "annotations": {"summary": "Payments API 5xx rate above 5%"},
         "alerts": [alert("PaymentsApiHighErrorRate", "High", minutes=10, namespace="billing", service="payments-api")]},
        {"type": "alerting", "name": "PaymentsApiSlowRequests", "query": "latency > 1", "duration": 300,
         "labels": {"severity": "medium"}, "health": "ok", "annotations": {},
         "alerts": [alert("PaymentsApiSlowRequests", "medium", namespace="billing", service="payments-api")]},
    ]},
    {"name": "general.rules", "file": "/etc/prometheus/rules/x/openshift-monitoring-general.yaml", "rules": [
        {"type": "alerting", "name": "Watchdog", "query": "vector(1)", "labels": {"severity": "none"},
         "alerts": [alert("Watchdog", "none", minutes=9000)]},
    ]},
    {"name": "cluster-operators", "file": "/etc/x/openshift-cluster-version-cluster-version-operator.yaml", "rules": [
        {"type": "alerting", "name": "ClusterOperatorDegraded", "query": "cluster_operator_conditions{condition='Degraded'} == 1",
         "duration": 1800, "labels": {"severity": "warning"}, "health": "ok", "annotations": {},
         "alerts": [alert("ClusterOperatorDegraded", "warning", minutes=120, name="ingress", reason="IngressDegraded")]},
    ]},
]}}

AM_ALERTS = [
    {"labels": {"alertname": "CPUThrottlingHigh", "severity": "info", "namespace": "billing", "pod": "pay-1-aaaaa",
                "container": "pay", "prometheus": "openshift-monitoring/k8s"},
     "status": {"state": "suppressed", "silencedBy": ["s-1"], "inhibitedBy": []}, "receivers": [{"name": "Default"}]},
    {"labels": {"alertname": "KubePodCrashLooping", "severity": "warning", "namespace": "shop", "pod": "api-7d9f-abcde",
                "container": "api", "prometheus": "openshift-monitoring/k8s"},
     "status": {"state": "active", "silencedBy": [], "inhibitedBy": []}, "receivers": [{"name": "Default"}]},
]
SILENCES = [
    {"id": "s-1", "status": {"state": "active"}, "createdBy": "ravi", "endsAt": "2026-12-10T10:00:00.000Z",
     "comment": "billing team tuning CPU limits, CHG0012345",
     "matchers": [{"name": "alertname", "value": "CPUThrottlingHigh", "isRegex": False, "isEqual": True},
                  {"name": "namespace", "value": "billing", "isRegex": False, "isEqual": True}]},
    {"id": "s-0", "status": {"state": "expired"}, "createdBy": "old", "endsAt": "2026-11-01T00:00:00Z", "comment": "",
     "matchers": [{"name": "alertname", "value": "TargetDown", "isRegex": False}]},
]


def vector(*rows):
    return {"status": "success", "data": {"resultType": "vector",
                                          "result": [{"metric": m, "value": [1733630000, v]} for m, v in rows]}}


def answer_query(q: str):
    if q == CRASH_EXPR:
        return vector(({"namespace": "shop", "pod": "api-7d9f-abcde", "container": "api", "reason": "CrashLoopBackOff"}, "1"))
    if "count_over_time(ALERTS{alertname=\"KubePodCrashLooping\"" in q:
        return vector(({"namespace": "shop"}, "310"))
    if q.startswith("sum by (alertname, severity) (count_over_time(ALERTS"):
        return vector(({"alertname": "KubeNodeNotReady", "severity": "critical"}, "95"),
                      ({"alertname": "PaymentsApiHighErrorRate", "severity": "high"}, "60"),
                      ({"alertname": "KubePodCrashLooping", "severity": "warning"}, "1430"),
                      ({"alertname": "TargetDown", "severity": "warning"}, "200"),
                      ({"alertname": "Watchdog", "severity": "none"}, "1440"))
    if q.startswith("sum by (alertname) (changes(ALERTS_FOR_STATE"):
        return vector(({"alertname": "TargetDown"}, "17"), ({"alertname": "KubePodCrashLooping"}, "1"),
                      ({"alertname": "PaymentsApiHighErrorRate"}, "6"))
    if "kubelet_volume_stats_used_bytes" in q:
        return vector(({"namespace": "shop", "persistentvolumeclaim": "data"}, "0.93"))
    if q == "up == 0":
        return vector(({"__name__": "up", "job": "my-app", "namespace": "shop", "instance": "10.1.2.3:8080"}, "0"))
    return vector()


class FakeMonitoring(BaseHTTPRequestHandler):
    seen: list = []
    forbid_alertmanager = False

    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        qs = dict(urllib.parse.parse_qsl(url.query))
        FakeMonitoring.seen.append((url.path, qs, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._send(401, {"error": "unauthorized"})
        if url.path.startswith("/api/v2/") and FakeMonitoring.forbid_alertmanager:
            return self._send(403, {"error": "forbidden"})
        body = {"/api/v1/rules": RULES, "/api/v2/alerts": AM_ALERTS, "/api/v2/silences": SILENCES}.get(url.path)
        if url.path == "/api/v1/query":
            body = answer_query(qs.get("query", ""))
        if body is None:
            return self._send(404, {"error": "not found"})
        self._send(200, body)

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def mon_env(fake_env):
    httpd = HTTPServer(("127.0.0.1", 0), FakeMonitoring)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    tmp = fake_env["tmp"]
    clusters = (tmp / "clusters.yaml").read_text().replace(
        "description: DEV+QA}", f"description: DEV+QA, thanos_url: '{base}', alertmanager_url: '{base}'}}")
    (tmp / "clusters.yaml").write_text(clusters)
    rules = json.loads((tmp / "rules.json").read_text())
    rules.insert(1, {"match": ["whoami -t"], "stdout": TOKEN + "\n"})  # after the prod Unauthorized rule
    rules.append({"match": ["get node worker-3"], "stdout": json.dumps(
        {"metadata": {"name": "worker-3", "labels": {}}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}})})
    rules.append({"match": ["get clusteroperator ingress"], "stdout": json.dumps(
        {"metadata": {"name": "ingress"}, "status": {"conditions": [
            {"type": "Available", "status": "True"},
            {"type": "Degraded", "status": "True", "message": "The deployment has Available status condition set to False"}]}})})
    (tmp / "rules.json").write_text(json.dumps(rules))
    from ocp_troubleshooter.monitoring import MonitoringClient
    MonitoringClient._tokens.clear()
    FakeMonitoring.seen = []
    FakeMonitoring.forbid_alertmanager = False
    fake_env["server"]._state.clear()
    yield {**fake_env, "base": base}
    httpd.shutdown()
    MonitoringClient._tokens.clear()


def test_default_focus_includes_open_shift_warning(mon_env):
    out = mon_env["server"].list_alerts("dev-qa")
    assert "Focus: critical, high, warning only" in out
    assert "[critical] KubeNodeNotReady" in out and "node=worker-3" in out
    assert "[high] PaymentsApiHighErrorRate" in out  # "High" label normalised
    assert "[warning] KubePodCrashLooping" in out
    assert "[warning] ClusterOperatorDegraded" in out
    assert out.index("KubeNodeNotReady") < out.index("PaymentsApiHighErrorRate")  # most severe first
    for ignored in ("PaymentsApiSlowRequests", "CPUThrottlingHigh"):
        assert ignored not in out, ignored
    assert "ignored lower-severity: medium=1" in out
    assert "Watchdog" not in out.split("Next:")[0]


def test_severity_all_and_explicit(mon_env):
    s = mon_env["server"]
    out = s.list_alerts("dev-qa", severity="all")
    assert "Focus:" not in out and "KubePodCrashLooping" in out and "PaymentsApiSlowRequests" in out
    assert "CPUThrottlingHigh" not in out and "1 silenced/inhibited hidden" in out
    assert "[silenced]" in s.list_alerts("dev-qa", severity="all", include_silenced=True)
    out = s.list_alerts("dev-qa", severity="critical,warning")
    assert "KubeNodeNotReady" in out and "KubePodCrashLooping" in out and "PaymentsApiHighErrorRate" not in out
    assert s.list_alerts("dev-qa", severity="bogus").startswith("ERROR")


def test_list_alerts_filters(mon_env):
    s = mon_env["server"]
    out = s.list_alerts("dev-qa", state="pending", severity="all")
    assert "KubePersistentVolumeFillingUp" in out and "KubePodCrashLooping" not in out
    out = s.list_alerts("dev-qa", namespace="billing")
    assert "PaymentsApiHighErrorRate" in out and "medium=1" in out and "KubeNodeNotReady" not in out
    out = s.list_alerts("dev-qa", namespace="shop")
    assert "2 alert instance(s)" in out and "warning=2" in out and "KubePodCrashLooping" in out


def test_focus_is_configurable(mon_env):
    tmp = mon_env["tmp"]
    y = (tmp / "clusters.yaml").read_text().replace("settings: {", "settings: {alert_severities: [critical, high, warning], ")
    (tmp / "clusters.yaml").write_text(y)
    mon_env["server"]._state.clear()
    out = mon_env["server"].list_alerts("dev-qa")
    assert "Focus: critical, high, warning only" in out and "KubePodCrashLooping" in out


def test_token_is_used_but_never_shown_or_logged(mon_env):
    out = mon_env["server"].list_alerts("dev-qa")
    assert all(h == f"Bearer {TOKEN}" for _, _, h in FakeMonitoring.seen)
    assert TOKEN not in out
    audit = (mon_env["tmp"] / "audit.log").read_text()
    assert TOKEN not in audit and "[http:thanos] GET /api/v1/rules" in audit


def test_diagnose_alert_end_to_end(mon_env):
    out = mon_env["server"].diagnose_alert("dev-qa", "KubePodCrashLooping", detail="full")
    assert "for=900s" in out and "openshift-monitoring-kubernetes-monitoring-rules" in out
    assert "1b2c3d4e" not in out  # uid stripped from rule source
    assert "Red Hat runbook: https://github.com/openshift/runbooks" in out
    assert "1 firing, 0 pending" in out
    assert "below the team focus" not in out  # warning is part of the default focus
    assert "Expression right now" in out and "pod=api-7d9f-abcde" in out
    assert "namespace shop => 310" in out  # 24h history
    assert "--- pod shop/api-7d9f-abcde ---" in out and "OOMKilled" in out  # correlated with oc
    assert "Playbook:" in out and "runbook: crashloopbackoff" in out.lower()
    assert TOKEN not in out


def test_diagnose_alert_correlates_operator(mon_env):
    out = mon_env["server"].diagnose_alert("dev-qa", "ClusterOperatorDegraded")
    assert "--- clusteroperator ingress ---" in out and "Degraded" in out


def test_diagnose_alert_unknown_suggests(mon_env):
    out = mon_env["server"].diagnose_alert("dev-qa", "KubePodCrashloop")
    assert "No alerting rule named" in out and "KubePodCrashLooping" in out


def test_diagnose_alert_rejects_promql_injection(mon_env):
    out = mon_env["server"].diagnose_alert("dev-qa", 'X"} or vector(1) #')
    assert out.startswith("ERROR: Invalid alert name")


def test_alertmanager_forbidden_degrades_gracefully(mon_env):
    FakeMonitoring.forbid_alertmanager = True
    out = mon_env["server"].list_alerts("dev-qa")
    assert "KubeNodeNotReady" in out
    assert "monitoring-alertmanager-view" in out
    assert "monitoring-alertmanager-view" in mon_env["server"].list_silences("dev-qa")


def test_noise_report_focus(mon_env):
    out = mon_env["server"].alert_noise_report("dev-qa", hours=24)
    assert "KubeNodeNotReady: 95 min" in out and "PaymentsApiHighErrorRate: 60 min, ~6" in out and "FLAPPING" in out
    assert "TargetDown" in out and "KubePodCrashLooping" in out and "Watchdog" not in out
    sent = [q["query"] for p, q, _ in FakeMonitoring.seen if p == "/api/v1/query"]
    assert any('severity=~"critical|high|warning"' in q for q in sent)


def test_noise_report_all(mon_env):
    out = mon_env["server"].alert_noise_report("dev-qa", hours=24, severity="all")
    assert "KubePodCrashLooping: 1430 min" in out and "ALWAYS FIRING" in out
    assert "TargetDown: 200 min, ~17" in out
    sent = [q["query"] for p, q, _ in FakeMonitoring.seen if p == "/api/v1/query"]
    assert not any("severity=~" in q for q in sent)


def test_silences(mon_env):
    out = mon_env["server"].list_silences("dev-qa")
    assert "1 active silence(s)" in out and "alertname=CPUThrottlingHigh" in out and "by ravi" in out
    assert "TargetDown" not in out


def test_query_metrics(mon_env):
    out = mon_env["server"].query_metrics("dev-qa", "up == 0")
    assert "shop: " in out and "job=my-app" in out and "=> 0" in out
    assert mon_env["server"].query_metrics("dev-qa", "x" * 3000).startswith("ERROR")


def test_cluster_health_includes_alert_summary(mon_env):
    out = mon_env["server"].cluster_health("dev-qa")
    assert "Alerts firing: critical=1, high=1, warning=3 | ignored lower-severity: medium=1" in out
    assert "KubeNodeNotReady(x1)" in out and "KubePodCrashLooping" not in out


def test_expired_session_on_monitoring(mon_env):
    out = mon_env["server"].list_alerts("prod")
    assert "ocp_login.py prod" in out


def test_tls_and_url_derivation():
    from ocp_troubleshooter.config import Cluster
    c = Cluster(name="p", api="https://api.prod.corp.local:6443", tier="prod",
                console="https://console-openshift-console.apps.prod.corp.local")
    assert c.thanos == "https://thanos-querier-openshift-monitoring.apps.prod.corp.local"
    assert c.alertmanager == "https://alertmanager-main-openshift-monitoring.apps.prod.corp.local"
    c2 = Cluster(name="p", api="https://api.dr.corp.local:6443", tier="prod")
    assert c2.thanos == "https://thanos-querier-openshift-monitoring.apps.dr.corp.local"


def test_playbooks_file_is_valid():
    from ocp_troubleshooter.alerts import load_playbooks
    books = load_playbooks()
    assert len(books) >= 30
    allowed = {"meaning", "causes", "check", "fix", "runbook"}
    for name, pb in books.items():
        assert set(pb) <= allowed, name
        for k in ("causes", "check", "fix"):
            assert isinstance(pb.get(k, []), list), (name, k)


def test_templates_rendered_in_summaries(mon_env):
    out = mon_env["server"].list_alerts("dev-qa", severity="all")
    assert "Pod shop/api-7d9f-abcde is in waiting state" in out and "{{" not in out


def test_diagnose_critical_alert_correlates_node(mon_env):
    out = mon_env["server"].diagnose_alert("dev-qa", "KubeNodeNotReady", detail="full")
    assert "below the team focus" not in out
    assert "--- node worker-3 ---" in out and "Meaning: A node has been NotReady" in out



def test_diagnose_alert_brief_is_compact(mon_env):
    s = mon_env["server"]
    brief = s.diagnose_alert("dev-qa", "KubePodCrashLooping")
    full = s.diagnose_alert("dev-qa", "KubePodCrashLooping", detail="full")
    assert len(brief) < len(full) * 0.6
    assert "last exit of api: OOMKilled code=137" in brief
    assert "no safe new limit can be calculated" in brief and "512Mi -> 768Mi" not in brief
    assert "Playbook fix:" in brief and "Common causes" not in brief


def _focus(mon_env, sevs):
    tmp = mon_env["tmp"]
    y = (tmp / "clusters.yaml").read_text().replace("settings: {", f"settings: {{alert_severities: [{sevs}], ")
    (tmp / "clusters.yaml").write_text(y)
    mon_env["server"]._state.clear()


def test_resolve_alerts_default_focus_includes_warning(mon_env):
    out = mon_env["server"].resolve_alerts("dev-qa")
    assert out.startswith("dev-qa (nonprod): 4 issue(s) from 5 alert(s)")
    assert "ignored lower-severity: medium=1; silenced: 1" in out
    assert "#1 [critical] KubeNodeNotReady - node worker-3" in out
    assert "PaymentsApiHighErrorRate - svc billing/payments-api" in out
    assert "fix: Platform team: check the VM/host" in out
    assert "KubePodCrashLooping" in out and "ClusterOperatorDegraded" in out


def test_resolve_alerts_groups_and_links_root_cause(mon_env):
    _focus(mon_env, "critical, high, warning")
    out = mon_env["server"].resolve_alerts("dev-qa")
    assert "KubeDeploymentReplicasMismatch + KubePodCrashLooping x2 - shop/api" in out  # grouped into one issue
    assert "last exit of api: OOMKilled code=137 (mem limit 512Mi)" in out
    assert "OutOfMemoryError" in out and "INFO starting api" not in out  # only error lines from logs
    assert "investigate OOMKilled container api" in out
    assert "no safe new limit can be calculated" in out
    assert "likely a symptom of #1 (its node worker-3 is alerting)" in out
    assert "operator ingress" in out and "Degraded=True" in out
    for leak in ("hunter22", "SuperSecret123", "sha256~FAKE"):
        assert leak not in out


def test_resolve_alerts_includes_warning_findings_by_default(mon_env):
    out = mon_env["server"].resolve_alerts("dev-qa", namespace="shop")
    assert "dev-qa (nonprod): 1 issue(s) from 2 alert(s) [warning=2]" in out
    assert "KubePodCrashLooping" in out and "ignored lower-severity: 0" in out


def test_resolve_is_one_call_and_small(mon_env):
    s = mon_env["server"]
    one = s.resolve_alerts("dev-qa")
    multi = s.list_alerts("dev-qa") + s.diagnose_alert("dev-qa", "KubeNodeNotReady", detail="full") \
        + s.diagnose_alert("dev-qa", "PaymentsApiHighErrorRate", detail="full")
    assert len(one) < len(multi) * 0.75
    assert len(one) // 4 < 400  # ~tokens for two issues


def test_error_lines_dedupes_and_filters():
    from ocp_troubleshooter.alerts import error_lines
    log = "\n".join([f"2026-12-08T10:00:0{i}Z ERROR db timeout after 3000{i}ms" for i in range(9)]
                    + ["INFO all good", "Caused by: java.net.ConnectException: Connection refused"])
    out = error_lines(log)
    assert len(out) == 2 and "Connection refused" in out[-1] and "INFO" not in " ".join(out)


def test_workload_of_pod():
    from ocp_troubleshooter.alerts import workload_of_pod
    assert workload_of_pod("api-7d9f8c6b5-abcde") == "api"
    assert workload_of_pod("kafka-2") == "kafka"
    assert workload_of_pod("fluentd-x7k2p") == "fluentd"
