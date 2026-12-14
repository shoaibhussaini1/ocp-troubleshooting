"""Tool behaviour against a fake `oc` (no cluster needed)."""


def test_list_clusters_shows_login_state(fake_env):
    out = fake_env["server"].list_clusters()
    assert "dev-qa [nonprod" in out and "logged in as shoaib" in out
    assert "prod [prod, read-only]" in out and "NOT logged in -> python scripts/ocp_login.py prod" in out


def test_every_call_is_pinned_to_tier_kubeconfig_and_context(fake_env):
    fake_env["server"].find_unhealthy_pods("dev-qa", "shop")
    (call,) = fake_env["calls"]()
    assert call[0] == "--kubeconfig" and call[1].endswith("nonprod.kubeconfig")
    assert call[2:4] == ["--context", "dev-qa"]


def test_find_unhealthy_pods_namespace(fake_env):
    out = fake_env["server"].find_unhealthy_pods("dev-qa", "shop")
    assert "2 of 4 pods need attention" in out
    assert "api-7d9f-abcde" in out and "CrashLoopBackOff" in out and "OOMKilled(last)" in out
    assert "worker-0" in out and "Unschedulable" in out
    assert "web-5c6b" not in out and "job-29" not in out


def test_cluster_health(fake_env):
    out = fake_env["server"].cluster_health("dev-qa")
    assert "OpenShift version: 4.16.21" in out
    assert "ClusterOperators: 1/2 healthy" in out and "ingress: Degraded" in out
    assert "worker-3 (worker): MemoryPressure" in out
    assert "3 of 6 pods need attention" in out and "billing/pay-1-aaaaa" in out


def test_namespace_health(fake_env):
    out = fake_env["server"].namespace_health("dev-qa", "shop")
    assert "Workloads: 1/2 fully available" in out and "MinimumReplicasUnavailable" in out
    assert "data: Pending" in out
    assert "limits.memory used 7680Mi of 8Gi (94%)" in out
    assert "FailedScheduling" in out and "Pulled" not in out  # warnings only


def test_diagnose_pod_uses_previous_logs_and_redacts(fake_env):
    out = fake_env["server"].diagnose_pod("dev-qa", "shop", "api-7d9f-abcde")
    assert "last: terminated reason=OOMKilled exitCode=137" in out
    assert "previous logs of api" in out and "OutOfMemoryError" in out
    assert "OOMKilled:" in out and "runbook: oomkilled" in out
    for leaked in ("SuperSecret123", "hunter22", "eyJhbGciOiJIUzI1NiJ9"):
        assert leaked not in out
    assert any("--previous" in c for c in fake_env["calls"]())


def test_oom_recommendation_names_only_the_oomkilled_container(fake_env):
    import copy
    import json
    from conftest import CRASH_POD

    pod = copy.deepcopy(CRASH_POD)
    pod["spec"]["containers"].append({"name": "sidecar", "resources": {"limits": {"memory": "2Gi"}}})
    pod["status"]["containerStatuses"].append({
        "name": "sidecar", "restartCount": 1,
        "lastState": {"terminated": {"reason": "Error", "exitCode": 137}},
    })
    rules_file = fake_env["tmp"] / "rules.json"
    rules = json.loads(rules_file.read_text())
    next(rule for rule in rules if "get pod api-7d9f-abcde -n shop" in " ".join(rule["match"]))["stdout"] = json.dumps(pod)
    rules_file.write_text(json.dumps(rules))

    evidence, fixes, _ = fake_env["server"]._pod_evidence(
        fake_env["server"].cluster("dev-qa"), "shop", "api-7d9f-abcde")
    assert any("last exit of api" in line for line in evidence)
    assert any("last exit of sidecar: Error code=137" in line for line in evidence)
    assert len(fixes) == 1 and "OOMKilled container api" in fixes[0]
    assert "sidecar" not in fixes[0] and "->" not in fixes[0]


def test_diagnose_workload_drills_into_first_bad_pod(fake_env):
    out = fake_env["server"].diagnose_workload("dev-qa", "shop", "api")
    assert "Deployment api: desired=2 ready=0" in out
    assert "Selector: app=api" in out
    assert "First broken pod deep-dive (api-7d9f-abcde)" in out


def test_diagnose_application_builds_uid_backed_dependency_chain(fake_env):
    import copy
    import json
    from conftest import CRASH_POD

    rules_file = fake_env["tmp"] / "rules.json"
    rules = json.loads(rules_file.read_text())
    deployment = copy.deepcopy(next(rule for rule in rules if "get deployment api -n shop" in " ".join(rule["match"])) )
    deployment_obj = json.loads(deployment["stdout"])
    deployment_obj["metadata"]["uid"] = "deployment-uid"
    deployment_obj["metadata"]["namespace"] = "shop"
    deployment["stdout"] = json.dumps(deployment_obj)
    next(rule for rule in rules if "get deployment api -n shop" in " ".join(rule["match"]))["stdout"] = deployment["stdout"]

    pod = copy.deepcopy(CRASH_POD)
    pod["metadata"]["uid"] = "pod-uid"
    pod["metadata"]["labels"] = {"app": "api"}
    pod["metadata"]["ownerReferences"] = [{"kind": "ReplicaSet", "name": "api-7d9f", "uid": "rs-uid"}]
    pod["spec"]["volumes"] = [{"name": "data", "persistentVolumeClaim": {"claimName": "data"}}]
    rules.extend([
        {"match": ["get pods -n shop -l app=api --limit=100"], "stdout": json.dumps({"items": [pod]})},
        {"match": ["get services -n shop --limit=100"], "stdout": json.dumps({"items": [
            {"metadata": {"name": "api", "namespace": "shop", "uid": "svc-uid"},
             "spec": {"selector": {"app": "api"}}}]})},
        {"match": ["get routes -n shop --limit=100"], "stdout": json.dumps({"items": [
            {"metadata": {"name": "api", "namespace": "shop", "uid": "route-uid"},
             "spec": {"to": {"name": "api"}}}]})},
        {"match": ["get replicasets -n shop -l app=api --limit=100"], "stdout": json.dumps({"items": [
            {"metadata": {"name": "api-7d9f", "namespace": "shop", "uid": "rs-uid",
                           "ownerReferences": [{"kind": "Deployment", "uid": "deployment-uid"}]}}]})},
        {"match": ["get pvc data -n shop"], "stdout": json.dumps({"metadata": {"name": "data", "namespace": "shop",
                                                                     "uid": "pvc-uid"}, "spec": {"volumeName": "pv-data"}})},
        {"match": ["get pv pv-data"], "stdout": json.dumps({"metadata": {"name": "pv-data", "uid": "pv-uid"},
                                                                "spec": {"storageClassName": "fast"}})},
    ])
    rules_file.write_text(json.dumps(rules))

    out = fake_env["server"].diagnose_application("dev-qa", "shop", "api")
    assert "Deployment shop/api --owns--> ReplicaSet shop/api-7d9f" in out
    assert "ReplicaSet shop/api-7d9f --owns--> Pod shop/api-7d9f-abcde" in out
    assert "Service shop/api --selects--> Pod shop/api-7d9f-abcde" in out
    assert "Pod shop/api-7d9f-abcde --mounts--> PersistentVolumeClaim shop/data" in out
    assert "PersistentVolume shop/pv-data" not in out  # PV is cluster-scoped
    assert "PersistentVolume pv-data --uses--> StorageClass fast" in out


def test_diagnose_application_resolves_deploymentconfig_plain_map_selector(fake_env):
    import copy
    import json
    from conftest import CRASH_POD

    rules_file = fake_env["tmp"] / "rules.json"
    rules = json.loads(rules_file.read_text())
    pod = copy.deepcopy(CRASH_POD)
    pod["metadata"]["name"] = "payments-1-abcde"
    pod["metadata"]["uid"] = "pod-uid"
    pod["metadata"]["labels"] = {"app": "payments"}
    pod["metadata"]["ownerReferences"] = [{"kind": "ReplicationController", "name": "payments-1", "uid": "rc-uid"}]
    dc = {"kind": "DeploymentConfig",
          "metadata": {"name": "payments", "namespace": "shop", "uid": "dc-uid"},
          "spec": {"replicas": 1, "selector": {"app": "payments"}}}
    rc = {"metadata": {"name": "payments-1", "namespace": "shop", "uid": "rc-uid",
                       "ownerReferences": [{"kind": "DeploymentConfig", "name": "payments", "uid": "dc-uid"}]}}
    rules[:0] = [
        {"match": ["get deploymentconfig payments -n shop"], "stdout": json.dumps(dc)},
        {"match": ["get pods -n shop -l app=payments --limit=100"], "stdout": json.dumps({"items": [pod]})},
        {"match": ["get replicationcontrollers -n shop -l app=payments --limit=100"],
         "stdout": json.dumps({"items": [rc]})},
        {"match": ["get services -n shop --limit=100"], "stdout": json.dumps({"items": []})},
        {"match": ["get routes -n shop --limit=100"], "stdout": json.dumps({"items": []})},
    ]
    rules_file.write_text(json.dumps(rules))

    out = fake_env["server"].diagnose_application("dev-qa", "shop", "payments", resource_kind="dc")
    assert "Invalid label selector" not in out
    assert "payments-1-abcde" in out
    assert "DeploymentConfig shop/payments --owns--> ReplicationController shop/payments-1" in out
    assert "ReplicationController shop/payments-1 --owns--> Pod shop/payments-1-abcde" in out


def test_check_route_finds_port_and_readiness_breaks(fake_env):
    out = fake_env["server"].check_route("dev-qa", "shop", "api")
    assert "targetPort 'http' matches no Service port" in out
    assert "none are Ready" in out


def test_logs_filter(fake_env):
    out = fake_env["server"].get_pod_logs("dev-qa", "shop", "api-7d9f-abcde", previous=True, contains="error")
    assert "1 of last" in out and "OutOfMemoryError" in out and "INFO" not in out


def test_unknown_cluster_is_friendly(fake_env):
    out = fake_env["server"].cluster_health("staging")
    assert out.startswith("ERROR: Unknown cluster 'staging'") and "dev-qa" in out


def test_expired_session_gives_login_command(fake_env):
    out = fake_env["server"].find_unhealthy_pods("prod")
    assert "session expired or not logged in" in out
    assert "python scripts/ocp_login.py prod" in out


def test_missing_kubeconfig_gives_login_command(fake_env):
    (fake_env["tmp"] / "kube" / "prod.kubeconfig").unlink()
    out = fake_env["server"].cluster_health("prod")
    assert "no kubeconfig yet" in out and "ocp_login.py prod" in out
    assert fake_env["calls"]() == []


def test_audit_log_written(fake_env):
    fake_env["server"].find_unhealthy_pods("dev-qa", "shop")
    audit = (fake_env["tmp"] / "audit.log").read_text()
    assert '"cluster": "dev-qa"' in audit and "get pods -n shop" in audit


def test_runbooks(fake_env):
    s = fake_env["server"]
    assert "oomkilled" in s.list_runbooks()
    assert "OOMKilled" in s.get_runbook("oomkilled")
    assert s.get_runbook("../README").startswith("ERROR")
    assert s.get_runbook("../../config/clusters").startswith("ERROR")
