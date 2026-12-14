"""Small deterministic dependency graph builder using Kubernetes owner UIDs and selectors."""

from __future__ import annotations

import re
from typing import Any


def _key(kind: str, obj: dict[str, Any]) -> str:
    meta = obj.get("metadata", {})
    ns = meta.get("namespace", "")
    uid = meta.get("uid")
    name = meta.get("name", "unknown")
    return f"{kind}:{uid}" if uid else f"{kind}:{ns}/{name}"


def _node(kind: str, obj: dict[str, Any]) -> dict[str, str]:
    meta = obj.get("metadata", {})
    return {"id": _key(kind, obj), "kind": kind, "name": str(meta.get("name", "unknown")),
            "namespace": str(meta.get("namespace", "")), "uid": str(meta.get("uid", ""))}


def _owner_uids(obj: dict[str, Any]) -> set[str]:
    return {str(ref.get("uid")) for ref in obj.get("metadata", {}).get("ownerReferences", []) if ref.get("uid")}


def _selector_matches(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    for key, value in (selector.get("matchLabels") or {}).items():
        if labels.get(key) != str(value):
            return False
    for expr in selector.get("matchExpressions", []) or []:
        key, op, values = expr.get("key"), expr.get("operator"), set(map(str, expr.get("values", []) or []))
        present = key in labels
        if op == "In" and (not present or labels[key] not in values):
            return False
        if op == "NotIn" and present and labels[key] in values:
            return False
        if op == "Exists" and not present:
            return False
        if op == "DoesNotExist" and present:
            return False
        if op not in {"In", "NotIn", "Exists", "DoesNotExist"}:
            return False
    return True


_LABEL_PART = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?$")
_LABEL_KEY = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?/)?"
                        r"[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,61}[A-Za-z0-9])?$")


def kubernetes_selector(selector: dict[str, Any]) -> str:
    """Convert standard workload selector requirements into a safe kubectl label selector."""
    clauses: list[str] = []
    for key, value in sorted((selector.get("matchLabels") or {}).items()):
        if not _LABEL_KEY.fullmatch(str(key)) or not _LABEL_PART.fullmatch(str(value)):
            raise ValueError("Workload selector contains an invalid label key/value")
        clauses.append(f"{key}={value}")
    for requirement in selector.get("matchExpressions", []) or []:
        key = str(requirement.get("key", ""))
        op = requirement.get("operator")
        values = sorted(set(map(str, requirement.get("values", []) or [])))
        if not _LABEL_KEY.fullmatch(key) or any(not _LABEL_PART.fullmatch(value) for value in values):
            raise ValueError("Workload selector contains an invalid expression key/value")
        if op in {"In", "NotIn"} and values:
            clauses.append(f"{key} {'in' if op == 'In' else 'notin'} ({','.join(values)})")
        elif op == "Exists" and not values:
            clauses.append(key)
        elif op == "DoesNotExist" and not values:
            clauses.append(f"!{key}")
        else:
            raise ValueError(f"Unsupported workload selector expression: {op}")
    return ",".join(clauses)


def build_dependency_graph(workload: dict[str, Any], *, replica_sets: list[dict[str, Any]] | None = None,
                           replication_controllers: list[dict[str, Any]] | None = None,
                           pods: list[dict[str, Any]] | None = None, services: list[dict[str, Any]] | None = None,
                           routes: list[dict[str, Any]] | None = None, pvcs: list[dict[str, Any]] | None = None,
                           pvs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build observed workload relationships; owner edges require matching authoritative UIDs."""
    replica_sets, replication_controllers, pods = replica_sets or [], replication_controllers or [], pods or []
    services, routes, pvcs, pvs = services or [], routes or [], pvcs or [], pvs or []
    nodes: dict[str, dict[str, str]] = {}
    edges: set[tuple[str, str, str]] = set()

    def add(kind: str, obj: dict[str, Any]) -> str:
        n = _node(kind, obj)
        nodes[n["id"]] = n
        return n["id"]

    wk_kind = str(workload.get("kind", "Workload"))
    wk_id = add(wk_kind, workload)
    wk_uid = str(workload.get("metadata", {}).get("uid", ""))
    is_dc = wk_kind.lower() == "deploymentconfig"
    controller_kind = "ReplicationController" if is_dc else "ReplicaSet"
    controllers = replication_controllers if is_dc else replica_sets
    controller_by_uid: dict[str, dict[str, Any]] = {}
    for rs in controllers:
        if wk_uid and wk_uid in _owner_uids(rs):
            rs_id = add(controller_kind, rs)
            rs_uid = str(rs.get("metadata", {}).get("uid", ""))
            if rs_uid:
                controller_by_uid[rs_uid] = rs
                edges.add((wk_id, rs_id, "owns"))

    pod_ids: list[tuple[dict[str, Any], str]] = []
    for pod in pods:
        owner_uids = _owner_uids(pod)
        owner_id = ""
        if wk_kind.lower() in {"deployment", "deploymentconfig"}:
            owner_id = next((_key(controller_kind, rs) for uid, rs in controller_by_uid.items()
                             if uid in owner_uids), "")
            if not owner_id and wk_kind.lower() == "deploymentconfig":
                owner_id = wk_id if wk_uid and wk_uid in owner_uids else ""
        elif wk_uid and wk_uid in owner_uids:
            owner_id = wk_id
        if not owner_id:
            continue
        pod_id = add("Pod", pod)
        edges.add((owner_id, pod_id, "owns"))
        pod_ids.append((pod, pod_id))
        node_name = pod.get("spec", {}).get("nodeName")
        if node_name:
            node_obj = {"metadata": {"name": node_name}}
            node_id = add("Node", node_obj)
            edges.add((pod_id, node_id, "scheduled-on"))

    pod_labels = [(pod, pid, pod.get("metadata", {}).get("labels", {}) or {}) for pod, pid in pod_ids]
    for service in services:
        selector = service.get("spec", {}).get("selector") or {}
        if not selector:
            continue
        svc_id = add("Service", service)
        for _, pod_id, labels in pod_labels:
            if _selector_matches({"matchLabels": selector}, labels):
                edges.add((svc_id, pod_id, "selects"))

    service_by_name = {str(s.get("metadata", {}).get("name", "")): s for s in services}
    for route in routes:
        service_name = route.get("spec", {}).get("to", {}).get("name")
        service = service_by_name.get(str(service_name))
        if service:
            edges.add((add("Route", route), _key("Service", service), "routes-to"))

    pvc_by_name = {str(p.get("metadata", {}).get("name", "")): p for p in pvcs}
    pv_by_name = {str(p.get("metadata", {}).get("name", "")): p for p in pvs}
    for pod, pod_id in pod_ids:
        for volume in pod.get("spec", {}).get("volumes", []) or []:
            claim_name = volume.get("persistentVolumeClaim", {}).get("claimName")
            pvc = pvc_by_name.get(str(claim_name))
            if not pvc:
                continue
            pvc_id = add("PersistentVolumeClaim", pvc)
            edges.add((pod_id, pvc_id, "mounts"))
            pv_name = pvc.get("spec", {}).get("volumeName")
            pv = pv_by_name.get(str(pv_name))
            if pv:
                pv_id = add("PersistentVolume", pv)
                edges.add((pvc_id, pv_id, "bound-to"))
                sc_name = pv.get("spec", {}).get("storageClassName")
                if sc_name:
                    sc_id = f"StorageClass:{sc_name}"
                    nodes.setdefault(sc_id, {"id": sc_id, "kind": "StorageClass", "name": str(sc_name),
                                             "namespace": "", "uid": ""})
                    edges.add((pv_id, sc_id, "uses"))
    return {"nodes": list(nodes.values()), "edges": [
        {"from": source, "to": target, "relationship": relation}
        for source, target, relation in sorted(edges)
    ]}
