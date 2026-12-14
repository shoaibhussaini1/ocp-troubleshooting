from ocp_troubleshooter.dependencies import build_dependency_graph, kubernetes_selector


def obj(kind_name, uid, *, namespace="shop", labels=None, owners=None, spec=None):
    return {"kind": kind_name, "metadata": {"name": kind_name.lower(), "namespace": namespace, "uid": uid,
                                               "labels": labels or {}, "ownerReferences": owners or []},
            "spec": spec or {}}


def test_graph_uses_owner_uids_and_observed_dependency_edges():
    deployment = obj("Deployment", "deployment-uid")
    replica_set = obj("ReplicaSet", "rs-uid", owners=[{"uid": "deployment-uid", "kind": "Deployment"}])
    pod = obj("Pod", "pod-uid", labels={"app": "api", "tier": "backend"},
              owners=[{"uid": "rs-uid", "kind": "ReplicaSet"}],
              spec={"nodeName": "worker-a", "volumes": [{"name": "data",
                      "persistentVolumeClaim": {"claimName": "data"}}]})
    unrelated = obj("Pod", "other-uid", labels={"app": "api"},
                    owners=[{"uid": "old-rs", "kind": "ReplicaSet"}])
    service = obj("Service", "service-uid", spec={"selector": {"app": "api"}})
    route = obj("Route", "route-uid", spec={"to": {"name": "service"}})
    pvc = obj("PersistentVolumeClaim", "pvc-uid", spec={"volumeName": "pv"})
    pv = obj("PersistentVolume", "pv-uid", namespace="", spec={"storageClassName": "fast"})
    pvc["metadata"]["name"] = "data"
    pv["metadata"]["name"] = "pv"

    graph = build_dependency_graph(deployment, replica_sets=[replica_set], pods=[pod, unrelated],
                                   services=[service], routes=[route], pvcs=[pvc], pvs=[pv])
    relationships = {(e["relationship"], e["from"], e["to"]) for e in graph["edges"]}
    ids = {n["kind"]: n["id"] for n in graph["nodes"]}
    assert ("owns", ids["Deployment"], ids["ReplicaSet"]) in relationships
    assert ("owns", ids["ReplicaSet"], ids["Pod"]) in relationships
    assert ("selects", ids["Service"], ids["Pod"]) in relationships
    assert ("routes-to", ids["Route"], ids["Service"]) in relationships
    assert ("mounts", ids["Pod"], ids["PersistentVolumeClaim"]) in relationships
    assert ("bound-to", ids["PersistentVolumeClaim"], ids["PersistentVolume"]) in relationships
    assert not any(e["to"] == "Pod:other-uid" for e in graph["edges"])


def test_service_selector_only_links_matching_pod_labels():
    deployment = obj("StatefulSet", "sts-uid")
    matching = obj("Pod", "pod-match", labels={"app": "db", "track": "stable"},
                   owners=[{"uid": "sts-uid", "kind": "StatefulSet"}])
    nonmatching = obj("Pod", "pod-other", labels={"app": "db", "track": "canary"},
                      owners=[{"uid": "sts-uid", "kind": "StatefulSet"}])
    service = obj("Service", "svc", spec={"selector": {"app": "db", "track": "stable"}})
    graph = build_dependency_graph(deployment, pods=[matching, nonmatching], services=[service])
    selected = [e["to"] for e in graph["edges"] if e["relationship"] == "selects"]
    assert selected == ["Pod:pod-match"]


def test_workload_selector_includes_supported_expressions_safely():
    selector = {"matchLabels": {"app": "api"}, "matchExpressions": [
        {"key": "track", "operator": "In", "values": ["stable", "canary"]},
        {"key": "disabled", "operator": "DoesNotExist"},
    ]}
    assert kubernetes_selector(selector) == "app=api,track in (canary,stable),!disabled"


def test_workload_selector_rejects_unsupported_or_invalid_expression():
    import pytest

    with pytest.raises(ValueError):
        kubernetes_selector({"matchExpressions": [{"key": "x", "operator": "Gt", "values": ["1"]}]})


def test_deploymentconfig_graph_uses_replicationcontroller_owner_uid():
    dc = obj("DeploymentConfig", "dc-uid")
    rc = obj("ReplicationController", "rc-uid", owners=[{"uid": "dc-uid", "kind": "DeploymentConfig"}])
    pod = obj("Pod", "pod-uid", owners=[{"uid": "rc-uid", "kind": "ReplicationController"}])
    graph = build_dependency_graph(dc, replication_controllers=[rc], pods=[pod])
    assert [(edge["relationship"], edge["from"], edge["to"]) for edge in graph["edges"]] == [
        ("owns", "DeploymentConfig:dc-uid", "ReplicationController:rc-uid"),
        ("owns", "ReplicationController:rc-uid", "Pod:pod-uid"),
    ]
