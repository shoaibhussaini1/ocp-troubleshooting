import json
import os
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FAKE_OC = ROOT / "tests" / "bin" / "fake_oc.py"

NOW = datetime.now(timezone.utc)


def ts(minutes_ago: int) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def tsv(*rows):
    return "".join("\t".join(r) + "\n" for r in rows)


PODS_SHOP = tsv(
    ["shop", "api-7d9f-abcde", "Running", "", "false", "14", "CrashLoopBackOff", "OOMKilled", "", "Scheduled", ts(300)],
    ["shop", "web-5c6b-xyz12", "Running", "", "true", "0", "", "", "", "Scheduled", ts(300)],
    ["shop", "worker-0", "Pending", "", "", "", "", "", "", "Unschedulable", ts(30)],
    ["shop", "job-29-zz", "Succeeded", "", "false", "0", "", "", "", "Scheduled", ts(90)],
)
PODS_ALL = PODS_SHOP + tsv(
    ["billing", "pay-1-aaaaa", "Running", "", "false", "0", "ImagePullBackOff", "", "", "Scheduled", ts(20)],
    ["infra", "fluent-xx", "Running", "", "true", "1", "", "", "", "Scheduled", ts(900)],
)

CRASH_POD = {
    "kind": "Pod",
    "metadata": {"name": "api-7d9f-abcde", "namespace": "shop", "creationTimestamp": ts(300),
                 "ownerReferences": [{"kind": "ReplicaSet", "name": "api-7d9f"}]},
    "spec": {"nodeName": "worker-3", "containers": [{
        "name": "api", "image": "registry/shop/api:1.4",
        "resources": {"requests": {"memory": "256Mi"}, "limits": {"memory": "512Mi"}},
        "readinessProbe": {"httpGet": {"path": "/health", "port": 8080}}}]},
    "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "False", "reason": "ContainersNotReady",
                                                  "message": "containers with unready status: [api]"}],
               "containerStatuses": [{
                   "name": "api", "ready": False, "restartCount": 14, "image": "registry/shop/api:1.4",
                   "state": {"waiting": {"reason": "CrashLoopBackOff", "message": "back-off 5m0s restarting"}},
                   "lastState": {"terminated": {"reason": "OOMKilled", "exitCode": 137, "finishedAt": ts(3)}}}]},
}

EVENTS_SHOP = {"items": [
    {"type": "Warning", "reason": "BackOff", "count": 40, "lastTimestamp": ts(2),
     "message": "Back-off restarting failed container api", "involvedObject": {"kind": "Pod", "name": "api-7d9f-abcde"}},
    {"type": "Warning", "reason": "FailedScheduling", "count": 3, "lastTimestamp": ts(5),
     "message": "0/6 nodes are available: 6 Insufficient memory.", "involvedObject": {"kind": "Pod", "name": "worker-0"}},
    {"type": "Normal", "reason": "Pulled", "lastTimestamp": ts(4), "message": "Container image already present",
     "involvedObject": {"kind": "Pod", "name": "api-7d9f-abcde"}},
]}

DEPLOY_API = {"kind": "Deployment", "metadata": {"name": "api"},
              "spec": {"replicas": 2, "selector": {"matchLabels": {"app": "api"}},
                       "template": {"spec": {"containers": [{"name": "api", "image": "registry/shop/api:1.4",
                                                             "resources": {"limits": {"memory": "512Mi"}}}]}}},
              "status": {"readyReplicas": 0, "availableReplicas": 0, "updatedReplicas": 2,
                         "conditions": [{"type": "Available", "status": "False", "reason": "MinimumReplicasUnavailable",
                                         "message": "Deployment does not have minimum availability."}]}}
DEPLOY_WEB = {"kind": "Deployment", "metadata": {"name": "web"}, "spec": {"replicas": 1},
              "status": {"readyReplicas": 1, "availableReplicas": 1, "updatedReplicas": 1}}

ROUTE = {"metadata": {"name": "api"}, "spec": {"host": "api.apps.dev-qa", "to": {"name": "api"},
                                               "port": {"targetPort": "http"}, "tls": {"termination": "edge"}},
         "status": {"ingress": [{"routerName": "default", "conditions": [{"type": "Admitted", "status": "True"}]}]}}
SVC = {"metadata": {"name": "api"}, "spec": {"type": "ClusterIP", "selector": {"app": "api"},
                                             "ports": [{"name": "web", "port": 80, "targetPort": 8080}]}}
EP = {"subsets": [{"notReadyAddresses": [{"ip": "10.1.1.1"}]}]}

CO = {"items": [
    {"metadata": {"name": "ingress"}, "status": {"conditions": [
        {"type": "Available", "status": "True"}, {"type": "Degraded", "status": "True", "message": "router pods crashlooping"}]}},
    {"metadata": {"name": "dns"}, "status": {"conditions": [{"type": "Available", "status": "True"}]}},
]}
NODES = {"items": [
    {"metadata": {"name": "worker-3", "labels": {"node-role.kubernetes.io/worker": ""}},
     "status": {"conditions": [{"type": "Ready", "status": "True"}, {"type": "MemoryPressure", "status": "True"}]}},
    {"metadata": {"name": "master-0", "labels": {"node-role.kubernetes.io/master": ""}},
     "status": {"conditions": [{"type": "Ready", "status": "True"}]}},
]}
CV = {"status": {"desired": {"version": "4.16.21"}, "conditions": [{"type": "Failing", "status": "False"}]}}

SECRET_LOG = ("2026-12-05 INFO starting api\n"
              "2026-12-05 DEBUG db url=postgres://shop:SuperSecret123@db:5432/shop password=hunter22 user=shop\n"
              "2026-12-05 DEBUG Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop\n"
              "2026-12-05 ERROR java.lang.OutOfMemoryError: Java heap space\n")


def rules():
    j = json.dumps
    return [
        {"match": ["--context prod "], "stderr": "error: You must be logged in to the server (Unauthorized)", "rc": 1},
        {"match": ["whoami"], "stdout": "shoaib\n"},
        {"match": ["get pods -A", "jsonpath"], "stdout": PODS_ALL},
        {"match": ["get pods -n shop -l app=api", "jsonpath"], "stdout": PODS_SHOP.splitlines(True)[0]},
        {"match": ["get pods -n shop", "jsonpath"], "stdout": PODS_SHOP},
        {"match": ["get pod api-7d9f-abcde -n shop", "json"], "stdout": j(CRASH_POD)},
        {"match": ["get events", "involvedObject.name=api-7d9f-abcde"],
         "stdout": j({"items": [e for e in EVENTS_SHOP["items"] if e["involvedObject"]["name"] == "api-7d9f-abcde"]})},
        {"match": ["get events", "-n shop"], "stdout": j(EVENTS_SHOP)},
        {"match": ["logs api-7d9f-abcde", "--previous"], "stdout": SECRET_LOG},
        {"match": ["logs api-7d9f-abcde"], "stdout": "2026-12-05 INFO starting api\n"},
        {"match": ["get deployment,statefulset,daemonset -n shop"], "stdout": j({"items": [DEPLOY_API, DEPLOY_WEB]})},
        {"match": ["get deploymentconfig"], "stderr": 'error: the server doesn\'t have a resource type "deploymentconfig"', "rc": 1},
        {"match": ["get deployment api -n shop"], "stdout": j(DEPLOY_API)},
        {"match": ["get pvc -n shop"], "stdout": j({"items": [{"metadata": {"name": "data"}, "spec": {"storageClassName": "thin"},
                                                               "status": {"phase": "Pending"}}]})},
        {"match": ["get resourcequota -n shop"], "stdout": j({"items": [{"metadata": {"name": "compute"},
                                                                         "status": {"hard": {"limits.memory": "8Gi", "pods": "20"},
                                                                                    "used": {"limits.memory": "7680Mi", "pods": "4"}}}]})},
        {"match": ["get route api -n shop"], "stdout": j(ROUTE)},
        {"match": ["get service api -n shop"], "stdout": j(SVC)},
        {"match": ["get endpoints api -n shop"], "stdout": j(EP)},
        {"match": ["get clusterversion version"], "stdout": j(CV)},
        {"match": ["get clusteroperators"], "stdout": j(CO)},
        {"match": ["get nodes"], "stdout": j(NODES)},
        {"match": ["adm top nodes"], "stdout": "worker-3 1200m 30% 14000Mi 91%\nmaster-0 800m 20% 9000Mi 60%\n"},
    ]


@pytest.fixture()
def fake_env(tmp_path, monkeypatch):
    FAKE_OC.chmod(FAKE_OC.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    kc = tmp_path / "kube"
    kc.mkdir()
    (kc / "nonprod.kubeconfig").write_text("apiVersion: v1\nkind: Config\n")
    (kc / "prod.kubeconfig").write_text("apiVersion: v1\nkind: Config\n")
    clusters = tmp_path / "clusters.yaml"
    clusters.write_text(
        "clusters:\n"
        "  dev-qa: {api: 'https://api.dev-qa:6443', tier: nonprod, description: DEV+QA}\n"
        "  prod: {api: 'https://api.prod:6443', tier: prod, description: Production}\n"
        f"settings: {{audit_log: '{tmp_path / 'audit.log'}', max_output_chars: 20000}}\n")
    (tmp_path / "rules.json").write_text(json.dumps(rules()))
    log = tmp_path / "oc_calls.log"
    log.write_text("")
    monkeypatch.setenv("OCP_MCP_CLUSTERS_FILE", str(clusters))
    monkeypatch.setenv("OCP_MCP_KUBECONFIG_DIR", str(kc))
    monkeypatch.setenv("OCP_MCP_OC_BIN", str(FAKE_OC))
    monkeypatch.setenv("FAKE_OC_RULES", str(tmp_path / "rules.json"))
    monkeypatch.setenv("FAKE_OC_LOG", str(log))
    from ocp_troubleshooter import server
    server._state.clear()

    def calls():
        return [json.loads(x) for x in log.read_text().splitlines() if x.strip()]

    yield {"server": server, "calls": calls, "tmp": tmp_path}
    server._state.clear()