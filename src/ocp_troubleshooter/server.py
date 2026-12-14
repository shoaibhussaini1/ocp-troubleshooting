"""ocp-troubleshooter: read-only, opinionated OpenShift troubleshooting tools over MCP (stdio).

Each tool does several `oc` reads in one go and returns a short diagnosis, so the assistant
needs fewer round trips (fewer premium requests / AI credits) than with raw get/list tools.
"""

from __future__ import annotations

import difflib
import functools
import inspect
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from mcp.types import ToolAnnotations

try:  # mcp >= 2.0
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]

from . import alerts as al
from . import analyzers as az
from . import configuration as conf
from . import dependencies as dep
from .config import REPO_ROOT, Cluster, Config, load_config
from .monitoring import MonitoringClient, MonitoringError
from .oc import (OcError, OcRunner, UnsafeRequest, redact, trim, valid_kind, valid_name,
                 valid_namespace, valid_selector)

INSTRUCTIONS = """\
Read-only OpenShift troubleshooting for our team's clusters. Workflow:
1. list_clusters if you don't know the cluster name. Never guess one.
2. Start broad (cluster_health / namespace_health / find_unhealthy_pods), then go narrow
   (diagnose_workload, diagnose_configuration, diagnose_pod, check_route), then raw data
   (get_pod_logs, describe_resource).
3. Finish with: symptom, evidence (quote the exact event/log line), most likely root cause,
   suggested fix, and whether the fix needs a change in prod (humans do prod changes).
For alerts (critical/high prioritized; warning included by default): resolve_alerts -> diagnose_alert (rule, live evidence, affected objects, playbook) ->
the pod/workload tools. alert_noise_report finds noisy/flapping alerts; query_metrics runs PromQL.
If a tool says the session expired, ask the user to run the login command it prints.
Secrets are never readable through these tools; do not try to work around that."""

ALERTS_INSTRUCTIONS = """\
OpenShift alert troubleshooting (read-only). Call resolve_alerts once; it already groups alerts, gathers
evidence and proposes fixes. Relay its issues briefly. Only if the user asks about one issue, use
diagnose_alert or get_pod_logs. Prod tiers: humans apply fixes. If a session expired, show the login command."""

# Tool profiles: every registered tool's definition is sent to the model on EVERY request, so the
# smaller the profile, the fewer tokens each turn costs. Set with OCP_MCP_PROFILE (scripts/setup.py).
PROFILES = {
    "alerts": {"resolve_alerts", "diagnose_alert", "get_pod_logs"},
    "full": None,  # everything
}
PROFILE = os.environ.get("OCP_MCP_PROFILE", "full").strip().lower()
if PROFILE not in PROFILES:
    PROFILE = "full"

RUNBOOK_DIR = REPO_ROOT / "runbooks"
WORKLOAD_KINDS = {"deployment": "deployment", "deploy": "deployment", "statefulset": "statefulset",
                  "sts": "statefulset", "daemonset": "daemonset", "ds": "daemonset",
                  "deploymentconfig": "deploymentconfig", "dc": "deploymentconfig"}
CONFIGURATION_KINDS = {**WORKLOAD_KINDS, "job": "job", "cronjob": "cronjob"}

mcp = _Server("ocp-troubleshooter", instructions=ALERTS_INSTRUCTIONS if PROFILE == "alerts" else INSTRUCTIONS)

_state: dict = {}


def cfg() -> Config:
    if "cfg" not in _state:
        _state["cfg"] = load_config()
        _state["oc"] = OcRunner(_state["cfg"].settings)
    return _state["cfg"]


def oc() -> OcRunner:
    cfg()
    return _state["oc"]


def cluster(name: str) -> Cluster:
    return cfg().get(name)


def _limit() -> int:
    return cfg().settings.max_output_chars


def tool(fn: Callable[..., str]) -> Callable[..., str]:
    """Register a read-only tool; turn known errors into readable text; redact + trim all output."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            out = fn(*args, **kwargs)
        except (OcError, UnsafeRequest, ValueError) as e:
            out = f"ERROR: {e}"
        return trim(redact(out), _limit(), keep="tail" if "log" in fn.__name__ else "head")

    wrapper.__signature__ = inspect.signature(fn)  # type: ignore[attr-defined]
    allowed = PROFILES[PROFILE]
    if allowed is not None and fn.__name__ not in allowed:
        return wrapper  # still callable internally, just not advertised to the model
    ann = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    try:
        mcp.tool(annotations=ann, structured_output=False)(wrapper)
    except TypeError:  # older SDKs without structured_output
        mcp.tool(annotations=ann)(wrapper)
    return wrapper


def _parallel(**calls: Callable[[], object]) -> dict[str, object]:
    """Run independent oc calls concurrently; a failed call returns its exception instead of raising."""

    def safe(f):
        try:
            return f()
        except (OcError, UnsafeRequest) as e:
            return e

    with ThreadPoolExecutor(max_workers=min(6, len(calls))) as ex:
        futs = {k: ex.submit(safe, f) for k, f in calls.items()}
        return {k: f.result() for k, f in futs.items()}


def _or_err(value, fmt: Callable[[object], str]) -> str:
    if isinstance(value, Exception):
        if isinstance(value, OcError) and ("session expired" in str(value) or "no kubeconfig" in str(value)):
            raise value  # no point continuing without a login
        return f"(unavailable: {str(value)[:300]})"
    return fmt(value)


def _pods_tsv(c: Cluster, namespace: str = "", selector: str = "") -> list[az.PodRow]:
    args = ["get", "pods"] + (["-n", valid_namespace(namespace)] if namespace else ["-A"])
    if selector:
        args += ["-l", valid_selector(selector)]
    return az.parse_pod_tsv(oc().run(c, [*args, "-o", az.POD_TSV_JSONPATH]))


# =========================================================================== tools

@tool
def list_clusters(check_login: bool = True) -> str:
    """List the team's OpenShift clusters (name, tier, access) and whether you are logged in to each."""
    conf = cfg()
    whoami: dict[str, object] = {}
    if check_login and conf.clusters:
        whoami = _parallel(**{n: (lambda c=c: oc().run(c, ["whoami"], timeout=10).strip())
                              for n, c in conf.clusters.items()})
    lines = []
    for n, c in conf.clusters.items():
        status = ""
        if check_login:
            w = whoami.get(n)
            status = f"  logged in as {w}" if isinstance(w, str) else \
                f"  NOT logged in -> python scripts/ocp_login.py {n}"
        lines.append(f"- {n} [{c.tier}, {c.access}] {c.description}{status}")
    return "Clusters:\n" + "\n".join(lines)


@tool
def cluster_health(cluster_name: str) -> str:
    """One-shot cluster overview: OpenShift version/upgrade state, degraded ClusterOperators,
    unhealthy nodes, node CPU/memory, and a count of broken pods across all namespaces."""
    c = cluster(cluster_name)
    r = _parallel(
        cv=lambda: oc().json(c, ["get", "clusterversion", "version"]),
        co=lambda: oc().json(c, ["get", "clusteroperators"]),
        nodes=lambda: oc().json(c, ["get", "nodes"]),
        top=lambda: oc().run(c, ["adm", "top", "nodes", "--no-headers"]),
        pods=lambda: _pods_tsv(c),
        alerts=lambda: al.flatten_alerts(mon(c).alert_rules()),
    )
    parts = [
        f"== {c.name} ({c.tier}) ==",
        _or_err(r["alerts"], lambda a: al.firing_summary(a, severities=_focus())),
        _or_err(r["cv"], az.clusterversion_report),
        _or_err(r["co"], az.cluster_operators_report),
        _or_err(r["nodes"], az.nodes_report),
        "Node usage (NAME CPU CPU% MEM MEM%):\n" + _or_err(r["top"], lambda t: t.strip() or "(no metrics)"),
        "Pods: " + _or_err(r["pods"], lambda rows: az.unhealthy_pods_report(rows, limit=15)),
    ]
    return "\n\n".join(parts)


@tool
def find_unhealthy_pods(cluster_name: str, namespace: str = "", limit: int = 40) -> str:
    """Find pods that are crash-looping, failing image pulls, pending, OOMKilled, not ready or
    restarting a lot. Leave namespace empty to scan all namespaces you can see."""
    c = cluster(cluster_name)
    rows = _pods_tsv(c, namespace)
    return az.unhealthy_pods_report(rows, limit=max(1, min(limit, 200)), show_namespace=not namespace)


@tool
def namespace_health(cluster_name: str, namespace: str) -> str:
    """Health of one namespace/project: broken pods, workloads with missing replicas,
    unbound PVCs, quotas near their limit, and recent warning events."""
    c, ns = cluster(cluster_name), valid_namespace(namespace)
    r = _parallel(
        pods=lambda: _pods_tsv(c, ns),
        wl=lambda: oc().json(c, ["get", "deployment,statefulset,daemonset", "-n", ns]),
        dc=lambda: oc().json(c, ["get", "deploymentconfig", "-n", ns]),
        pvc=lambda: oc().json(c, ["get", "pvc", "-n", ns]),
        quota=lambda: oc().json(c, ["get", "resourcequota", "-n", ns]),
        ev=lambda: oc().json(c, ["get", "events", "-n", ns]),
    )

    def workloads(_):
        items = []
        for key in ("wl", "dc"):
            if not isinstance(r[key], Exception):
                items += r[key].get("items", [])
        bad = [txt for txt, ok in (az.workload_summary(o) for o in items) if not ok]
        head = f"Workloads: {len(items) - len(bad)}/{len(items)} fully available"
        return head + ("\n" + "\n".join(bad) if bad else "")

    return "\n\n".join([
        f"== {c.name} / {ns} ==",
        "Pods: " + _or_err(r["pods"], lambda rows: az.unhealthy_pods_report(rows, show_namespace=False)),
        _or_err(r["wl"], workloads),
        _or_err(r["pvc"], az.pvc_report),
        _or_err(r["quota"], az.quota_report),
        "Recent warning events:\n" + _or_err(r["ev"], lambda e: az.events_report(e, limit=20)),
    ])


def _logs(c: Cluster, ns: str, pod: str, container: str = "", previous: bool = False, tail: int = 60) -> str:
    args = ["logs", pod, "-n", ns, f"--tail={tail}"]
    args += ["-c", valid_name(container, "container")] if container else ["--all-containers=true", "--prefix=true"]
    if previous:
        args.append("--previous")
    return oc().run(c, args)


@tool
def diagnose_pod(cluster_name: str, namespace: str, pod: str, log_lines: int = 60) -> str:
    """Deep-dive one pod: container states and exit codes, last termination reason, resources,
    probes, the pod's events, and the most relevant logs (previous container logs if it crashed),
    plus likely causes and the matching runbook."""
    c, ns, pod = cluster(cluster_name), valid_namespace(namespace), valid_name(pod, "pod")
    log_lines = max(10, min(log_lines, 500))
    r = _parallel(pod=lambda: oc().json(c, ["get", "pod", pod, "-n", ns]),
                  ev=lambda: oc().json(c, ["get", "events", "-n", ns, f"--field-selector=involvedObject.name={pod}"]))
    if isinstance(r["pod"], Exception):
        raise r["pod"]
    detail, problems = az.pod_detail(r["pod"])
    events = _or_err(r["ev"], lambda e: az.events_report(e, warnings_only=False, limit=15))

    statuses = r["pod"].get("status", {}).get("containerStatuses", [])
    crashed = [s["name"] for s in statuses if s.get("restartCount", 0) > 0 or s.get("lastState", {}).get("terminated")]
    logs = []
    if crashed:
        for name in crashed[:2]:
            try:
                logs.append(f"--- previous logs of {name} (the run that died) ---\n"
                            + _logs(c, ns, pod, name, previous=True, tail=log_lines))
            except OcError as e:
                logs.append(f"--- previous logs of {name}: {e}")
    phase = r["pod"].get("status", {}).get("phase")
    if statuses and (phase in ("Running", "Failed") or not crashed):
        if len(statuses) == 1:
            cname = statuses[0]["name"]
        elif crashed:
            cname = crashed[0]
        else:
            cname = ""  # all containers, prefixed
        try:
            logs.append("--- current logs ---\n" + (_logs(c, ns, pod, cname, tail=log_lines) or "(empty)"))
        except OcError as e:
            logs.append(f"--- current logs: {e}")
    hints = az.hints_for(problems, events)
    return "\n\n".join(filter(None, [
        detail,
        "Detected: " + (", ".join(problems) if problems else "no obvious container-level problem"),
        "Events for this pod:\n" + events,
        "\n".join(logs) if logs else "",
        "Likely causes / next steps:\n" + hints if hints else "",
    ]))


@tool
def diagnose_workload(cluster_name: str, namespace: str, name: str, kind: str = "deployment") -> str:
    """Diagnose a Deployment, StatefulSet, DaemonSet or DeploymentConfig: replica/rollout status,
    its pods, the first broken pod's details and logs, and related warning events."""
    c, ns, name = cluster(cluster_name), valid_namespace(namespace), valid_name(name)
    k = WORKLOAD_KINDS.get(kind.lower())
    if not k:
        raise ValueError(f"kind must be one of {sorted(set(WORKLOAD_KINDS.values()))}")
    obj = oc().json(c, ["get", k, name, "-n", ns])
    summary, healthy = az.workload_summary(obj)
    sel = az.selector_string(obj)
    r = _parallel(pods=(lambda: _pods_tsv(c, ns, sel)) if sel else (lambda: []),
                  ev=lambda: oc().json(c, ["get", "events", "-n", ns]))
    pods_txt = _or_err(r["pods"], lambda rows: az.unhealthy_pods_report(rows, show_namespace=False))
    parts = [f"== {c.name} / {ns} / {k} {name} ==", summary, f"Selector: {sel}", "Pods: " + pods_txt,
             "Related warning events:\n" + _or_err(r["ev"], lambda e: az.events_report(e, limit=15, name_prefix=name))]
    if not isinstance(r["pods"], Exception):
        bad = [p for p in r["pods"] if p.problems()]
        if bad:
            try:
                deep = diagnose_pod.__wrapped__(c.name, ns, bad[0].name, 40)  # type: ignore[attr-defined]
            except (OcError, UnsafeRequest) as e:
                deep = f"(could not inspect: {e})"
            parts.append(f"First broken pod deep-dive ({bad[0].name}):\n{deep}")
        elif healthy:
            parts.append("Workload and pods look healthy at the Kubernetes level; check app logs / dependencies.")
    return "\n\n".join(parts)


@tool
def diagnose_application(cluster_name: str, namespace: str, application_name: str,
                         resource_kind: str = "deployment", detail: str = "brief") -> str:
    """Discover observed workload dependencies using owner UIDs, service selectors, Routes, PVCs,
    PVs and node placement. This is a bounded read-only graph; external middleware is not probed."""
    c, ns, name = cluster(cluster_name), valid_namespace(namespace), valid_name(application_name)
    kind = WORKLOAD_KINDS.get(resource_kind.lower())
    if not kind:
        raise ValueError(f"resource_kind must be one of {sorted(set(WORKLOAD_KINDS.values()))}")
    workload = oc().json(c, ["get", kind, name, "-n", ns])
    raw = workload.get("spec", {}).get("selector") or {}
    if raw and not ({"matchLabels", "matchExpressions"} & raw.keys()):
        raw = {"matchLabels": raw}  # DeploymentConfig uses a plain label map
    selector = dep.kubernetes_selector(raw)
    calls = {
        "pods": (lambda: oc().json(c, ["get", "pods", "-n", ns, "-l", valid_selector(selector),
                                           "--limit=100"])) if selector else (lambda: {"items": []}),
        "services": lambda: oc().json(c, ["get", "services", "-n", ns, "--limit=100"]),
        "routes": lambda: oc().json(c, ["get", "routes", "-n", ns, "--limit=100"]),
    }
    if kind == "deployment":
        calls["replica_sets"] = lambda: oc().json(c, ["get", "replicasets", "-n", ns,
                                                     "-l", valid_selector(selector), "--limit=100"])
    elif kind == "deploymentconfig":
        calls["replication_controllers"] = lambda: oc().json(c, ["get", "replicationcontrollers", "-n", ns,
                                                                 "-l", valid_selector(selector), "--limit=100"])
    base = _parallel(**calls)
    pod_items = base["pods"].get("items", []) if isinstance(base["pods"], dict) else []
    claim_names = sorted({v.get("persistentVolumeClaim", {}).get("claimName")
                          for p in pod_items for v in p.get("spec", {}).get("volumes", [])
                          if v.get("persistentVolumeClaim", {}).get("claimName")})[:40]
    pvc_results = _parallel(**{f"p{i}": (lambda claim=claim: oc().json(c, ["get", "pvc", claim, "-n", ns]))
                               for i, claim in enumerate(claim_names)}) if claim_names else {}
    pvc_items = [r for r in pvc_results.values() if isinstance(r, dict)]
    pv_names = sorted({p.get("spec", {}).get("volumeName") for p in pvc_items
                       if p.get("spec", {}).get("volumeName")})[:40]
    pv_results = _parallel(**{f"v{i}": (lambda pv_name=pv: oc().json(c, ["get", "pv", pv_name]))
                              for i, pv in enumerate(pv_names)}) if pv_names else {}
    pv_items = [r for r in pv_results.values() if isinstance(r, dict)]
    rs_result = base.get("replica_sets", {"items": []})
    rc_result = base.get("replication_controllers", {"items": []})
    graph = dep.build_dependency_graph(
        workload,
        replica_sets=rs_result.get("items", []) if isinstance(rs_result, dict) else [],
        replication_controllers=rc_result.get("items", []) if isinstance(rc_result, dict) else [],
        pods=pod_items,
        services=base["services"].get("items", []) if isinstance(base["services"], dict) else [],
        routes=base["routes"].get("items", []) if isinstance(base["routes"], dict) else [],
        pvcs=pvc_items, pvs=pv_items)
    display = {n["id"]: f"{n['kind']} {n['namespace'] + '/' if n['namespace'] else ''}{n['name']}"
               for n in graph["nodes"]}
    lines = [f"== {c.name} / {ns} / {kind} {name} ==",
             f"Observed graph: {len(graph['nodes'])} objects, {len(graph['edges'])} relationships."]
    for edge in graph["edges"]:
        lines.append(f"- {display.get(edge['from'], edge['from'])} --{edge['relationship']}--> "
                     f"{display.get(edge['to'], edge['to'])}")
    unavailable = [f"{key}: {value}" for key, value in base.items() if isinstance(value, Exception)]
    unavailable += [f"PVC read: {value}" for value in pvc_results.values() if isinstance(value, Exception)]
    unavailable += [f"PV read: {value}" for value in pv_results.values() if isinstance(value, Exception)]
    if unavailable:
        lines.append("Evidence unavailable (not treated as absent): " + "; ".join(unavailable[:8]))
    lines.append("Coverage: external databases, Kafka, DNS, TLS and network-flow dependencies were not probed.")
    lines.append("Edges require matching owner UIDs or observed selectors; name-prefix matches are not used.")
    return "\n".join(lines)


@tool
def diagnose_configuration(cluster_name: str, namespace: str, workload_name: str,
                           resource_kind: str = "deployment") -> str:
    """Inspect a workload's ConfigMap/Secret references, SCC assignment, service-account RBAC
    bindings and installed Istio routing/security resources. Secret values are never read."""
    c, ns, name = cluster(cluster_name), valid_namespace(namespace), valid_name(workload_name)
    kind = CONFIGURATION_KINDS.get(resource_kind.lower())
    if not kind:
        raise ValueError(f"resource_kind must be one of {sorted(set(CONFIGURATION_KINDS.values()))}")
    workload = oc().json(c, ["get", kind, name, "-n", ns])
    refs = conf.references(workload)
    selector = az.selector_string(workload) or ""
    pod_result: dict = {"items": []}
    pod_error: Exception | None = None
    if selector:
        try:
            pod_result = oc().json(c, ["get", "pods", "-n", ns, "-l", valid_selector(selector), "--limit=100"])
        except (OcError, UnsafeRequest) as e:
            pod_error = e
    pods = pod_result.get("items", []) if isinstance(pod_result, dict) else []
    out = [f"== {c.name} / {ns} / {kind} {name} configuration ==",
           f"ServiceAccount: {ns}/{refs['service_account']}"]

    # ConfigMap reads are exact-name and output only metadata/key names.
    for cm_name, keys in refs["configmaps"].items():
        try:
            cm = oc().json(c, ["get", "configmap", valid_name(cm_name, "ConfigMap") , "-n", ns])
            out.append(conf.configmap_summary(cm, keys, refs["optional_configmap_keys"].get(cm_name, [])))
        except (OcError, UnsafeRequest) as e:
            optional = cm_name in refs["optional_configmaps"]
            label = "Optional ConfigMap reference" if optional else "ConfigMap"
            note = "; an optional reference does not imply a workload failure" if optional else "; not treated as absent"
            out.append(f"{label} {ns}/{cm_name}: evidence unavailable ({e}){note}")
    if not refs["configmaps"]:
        out.append("ConfigMaps: no direct references found in the workload pod template.")
    out.append("Secret references (metadata only): " +
               (", ".join(refs["secrets"] + refs["image_pull_secrets"]) or "none found in the pod template") +
               ". Secret objects and values are never read; existence/key validity must be inferred from pod events.")
    if pods:
        event_results = _parallel(**{
            f"e{i}": (lambda pod_name=p.get("metadata", {}).get("name", ""):
                      oc().json(c, ["get", "events", "-n", ns,
                                    f"--field-selector=involvedObject.name={valid_name(pod_name, 'pod')}"]))
            for i, p in enumerate(pods[:30]) if p.get("metadata", {}).get("name")
        })
        event_reports = [az.events_report(result, warnings_only=False, limit=8)
                         for result in event_results.values() if isinstance(result, dict)]
        event_errors = [str(result) for result in event_results.values() if isinstance(result, Exception)]
        out.append("Selected pod events (may explain missing Secret/ConfigMap references):\n" +
                   ("\n".join(report for report in event_reports if "No events found" not in report)
                    or "No matching recent events found."))
        if event_errors:
            out.append("Some pod event reads were unavailable: " + "; ".join(event_errors[:3]))
    elif not pod_error:
        out.append("No selected pods are available for event/SCC evidence.")

    # Bindings are matched to this exact service account; rules are fetched by referenced role name.
    try:
        ns_binding_list = oc().json(c, ["get", "rolebindings", "-n", ns, "--limit=200"])
        ns_bindings = ns_binding_list.get("items", [])
    except (OcError, UnsafeRequest) as e:
        ns_binding_list = {}
        ns_bindings = []
        out.append(f"Namespaced RoleBindings: unavailable ({e})")
    try:
        cluster_binding_list = oc().json(c, ["get", "clusterrolebindings", "--limit=200"])
        cluster_bindings = cluster_binding_list.get("items", [])
    except (OcError, UnsafeRequest) as e:
        cluster_binding_list = {}
        cluster_bindings = []
        out.append(f"ClusterRoleBindings: unavailable ({e})")
    bindings = [(b, ns) for b in ns_bindings if conf.binding_matches(b, ns, refs["service_account"])]
    bindings += [(b, "") for b in cluster_bindings if conf.binding_matches(b, ns, refs["service_account"])]
    truncated_bindings = bool(ns_binding_list.get("metadata", {}).get("continue") or
                              cluster_binding_list.get("metadata", {}).get("continue"))
    if truncated_bindings:
        out.append("RBAC binding list reached its 200-item page limit; additional bindings may be omitted.")
    if not bindings:
        if not ns_binding_list and not cluster_binding_list:
            out.append("Direct service-account binding status: unavailable because both binding-list reads failed.")
        else:
            out.append("Direct service-account RoleBinding/ClusterRoleBinding matches: none found in the retrieved "
                       "binding pages; group membership and bindings beyond the 200-item query limit may be omitted.")
    for binding, binding_ns in bindings[:30]:
        bmeta = binding.get("metadata", {})
        ref = binding.get("roleRef", {})
        role_kind = str(ref.get("kind", ""))
        role_name = str(ref.get("name", ""))
        out.append(f"Binding {bmeta.get('namespace', binding_ns or 'cluster')}/{bmeta.get('name', '?')} -> "
                   f"{role_kind} {role_name}")
        if role_kind.lower() not in {"role", "clusterrole"} or not role_name:
            out.append("  role rules unavailable: unsupported or incomplete roleRef")
            continue
        try:
            role_args = ["get", role_kind.lower(), valid_name(role_name, "role")]
            if role_kind.lower() == "role":
                role_args += ["-n", ns]
            role_obj = oc().json(c, role_args)
            rule_lines = conf.role_rules_summary(role_obj)
            out.extend("  " + line for line in (rule_lines or ["(no rules)"])[:20])
        except (OcError, UnsafeRequest) as e:
            out.append(f"  role rules unavailable ({e})")

    # SCC used is authoritative pod admission metadata; detailed policy comes from its named SCC only.
    scc_names = sorted({str(p.get("metadata", {}).get("annotations", {}).get("openshift.io/scc", ""))
                        for p in pods if p.get("metadata", {}).get("annotations", {}).get("openshift.io/scc")})
    if pod_error:
        out.append(f"Pods/SCC assignment: unavailable ({pod_error})")
    elif not scc_names:
        out.append("SCC assignment: no openshift.io/scc annotation found on selected pods (or no pods matched).")
    for scc_name in scc_names[:20]:
        try:
            scc = oc().json(c, ["get", "securitycontextconstraints", valid_name(scc_name, "SCC")])
            s = scc.get("spec", scc)
            out.append(f"SCC {scc_name}: allowPrivilegedContainer={s.get('allowPrivilegedContainer', False)}; "
                       f"allowPrivilegeEscalation={s.get('allowPrivilegeEscalation', 'unspecified')}; "
                       f"runAsUser={s.get('runAsUser', {}).get('type', 'unspecified')}; "
                       f"seLinux={s.get('seLinuxContext', {}).get('type', 'unspecified')}; "
                       f"volumes={s.get('volumes', [])}; allowedCapabilities={s.get('allowedCapabilities', [])}; "
                       f"requiredDropCapabilities={s.get('requiredDropCapabilities', [])}")
        except (OcError, UnsafeRequest) as e:
            out.append(f"SCC {scc_name}: assignment observed; SCC detail unavailable ({e})")

    # Istio reads are optional; unavailable API/permissions are surfaced explicitly.
    istio_kinds = ["virtualservices.networking.istio.io", "destinationrules.networking.istio.io",
                   "gateways.networking.istio.io", "peerauthentications.security.istio.io",
                   "authorizationpolicies.security.istio.io", "serviceentries.networking.istio.io",
                   "sidecars.networking.istio.io"]
    out.append("Istio resources in namespace (installed APIs only):")
    found_istio = False
    unavailable_istio_apis: list[str] = []
    for istio_kind in istio_kinds:
        try:
            objects = oc().json(c, ["get", istio_kind, "-n", ns, "--limit=100"]).get("items", [])
            for obj in objects:
                found_istio = True
                out.extend("  " + line for line in conf.istio_summary(istio_kind, obj))
        except (OcError, UnsafeRequest) as e:
            # Avoid seven repetitive NotFound messages on clusters where Istio is not installed.
            msg = str(e)
            low = msg.lower()
            if any(hint in low for hint in ("not found", "no matches for kind", "doesn't have a resource type",
                                             "could not find the requested resource")):
                unavailable_istio_apis.append(istio_kind)
            else:
                out.append(f"  {istio_kind}: unavailable ({msg})")
    if not found_istio:
        out.append("  no readable Istio resources found in this namespace")
    if unavailable_istio_apis:
        out.append("  APIs absent/unavailable: " + ", ".join(unavailable_istio_apis))
    out.append("Scope: direct RoleBinding/ClusterRoleBinding matches only; group membership and effective "
               "authorization are not fully resolved. Istio summaries are static config evidence and do not "
               "prove proxy sync, live traffic behavior, or mTLS success. Secret resource reads are blocked.")
    return "\n".join(out)


@tool
def check_route(cluster_name: str, namespace: str, route: str) -> str:
    """Walk Route -> Service -> Endpoints -> Pods to find why an app URL gives 503/404/timeouts
    (route not admitted, wrong targetPort, selector matching no pods, pods not ready)."""
    c, ns, route = cluster(cluster_name), valid_namespace(namespace), valid_name(route, "route")
    rt = oc().json(c, ["get", "route", route, "-n", ns])
    svc_name = valid_name(rt.get("spec", {}).get("to", {}).get("name", ""), "service")
    r = _parallel(svc=lambda: oc().json(c, ["get", "service", svc_name, "-n", ns]),
                  ep=lambda: oc().json(c, ["get", "endpoints", svc_name, "-n", ns]))
    svc = None if isinstance(r["svc"], Exception) else r["svc"]
    ep = None if isinstance(r["ep"], Exception) else r["ep"]
    pods = None
    if svc and svc.get("spec", {}).get("selector"):
        sel = ",".join(f"{k}={v}" for k, v in svc["spec"]["selector"].items())
        try:
            pods = _pods_tsv(c, ns, sel)
        except OcError:
            pods = None
    return az.route_chain(rt, svc, ep, pods)


@tool
def get_events(cluster_name: str, namespace: str = "", warnings_only: bool = True,
               object_name: str = "", limit: int = 40) -> str:
    """Recent events, newest first. Empty namespace = all namespaces. object_name filters by
    name prefix (e.g. a deployment name also matches its pods/replicasets)."""
    c = cluster(cluster_name)
    args = ["get", "events"] + (["-n", valid_namespace(namespace)] if namespace else ["-A"])
    if warnings_only:
        args.append("--field-selector=type!=Normal")
    ev = oc().json(c, args)
    return az.events_report(ev, warnings_only=warnings_only, limit=max(1, min(limit, 200)),
                            name_prefix=valid_name(object_name) if object_name else None)


@tool
def get_pod_logs(cluster_name: str, namespace: str, pod: str, container: str = "",
                 previous: bool = False, tail: int = 150, contains: str = "") -> str:
    """Pod logs (secrets redacted). previous=true gives the logs of the last crashed run.
    contains = case-insensitive text filter applied locally (e.g. 'error', 'exception', 'timeout')."""
    c, ns, pod = cluster(cluster_name), valid_namespace(namespace), valid_name(pod, "pod")
    tail = max(1, min(tail or cfg().settings.default_log_tail, 2000 if contains else 500))
    text = _logs(c, ns, pod, container, previous, tail)
    if contains:
        needle = contains.lower()
        hits = [ln for ln in text.splitlines() if needle in ln.lower()]
        return f"{len(hits)} of last {tail} lines contain '{contains}':\n" + "\n".join(hits[-200:])
    return text or "(no log output)"


@tool
def describe_resource(cluster_name: str, kind: str, name: str, namespace: str = "") -> str:
    """`oc describe` any resource except Secrets (e.g. kind=node, pvc, route, hpa, networkpolicy,
    machineconfigpool). Use for detail the summary tools don't show."""
    c = cluster(cluster_name)
    args = ["describe", valid_kind(kind), valid_name(name)]
    if namespace:
        args += ["-n", valid_namespace(namespace)]
    return oc().run(c, args)


@tool
def top_usage(cluster_name: str, target: str = "pods", namespace: str = "", sort_by: str = "memory") -> str:
    """Live CPU/memory usage from cluster metrics. target = pods or nodes; sort_by = cpu or memory."""
    c = cluster(cluster_name)
    if target not in ("pods", "nodes"):
        raise ValueError("target must be 'pods' or 'nodes'")
    if sort_by not in ("cpu", "memory"):
        raise ValueError("sort_by must be 'cpu' or 'memory'")
    args = ["adm", "top", target, f"--sort-by={sort_by}"]
    if target == "pods":
        args += ["-n", valid_namespace(namespace)] if namespace else ["-A"]
    return "\n".join(oc().run(c, args).splitlines()[:60])


@tool
def list_runbooks() -> str:
    """List the team's troubleshooting runbooks (markdown in the repo's runbooks/ folder)."""
    files = sorted(RUNBOOK_DIR.glob("*.md"))
    out = []
    for f in files:
        first = next((ln.lstrip("# ").strip() for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()), "")
        out.append(f"- {f.stem}: {first}")
    return "Runbooks:\n" + "\n".join(out) if out else "No runbooks yet."


@tool
def get_runbook(name: str) -> str:
    """Read one team runbook by name (see list_runbooks)."""
    path = (RUNBOOK_DIR / f"{valid_name(name, 'runbook')}.md").resolve()
    if RUNBOOK_DIR.resolve() not in path.parents or not path.exists():
        raise ValueError(f"No runbook '{name}'. Use list_runbooks.")
    return path.read_text(encoding="utf-8")


# =========================================================================== alerts

_ALERTNAME = re.compile(r"^[A-Za-z_:][A-Za-z0-9_:]{0,200}$")


def _oneline(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _focus() -> set[str]:
    return {str(x).lower() for x in (cfg().settings.alert_severities or al.DEFAULT_FOCUS)}


def _severities(value: str) -> set[str] | None:
    """'' -> team focus (config), 'all' -> no filter, 'critical,warning' -> that set."""
    value = (value or "").strip().lower()
    if not value:
        return _focus()
    if value == "all":
        return None
    sevs = {v.strip() for v in value.split(",") if v.strip()}
    bad = sevs - set(al.SEVERITY_ORDER)
    if bad:
        raise ValueError(f"unknown severity {sorted(bad)}; use one or more of {list(al.SEVERITY_ORDER)} or 'all'")
    return sevs


def mon(c: Cluster) -> MonitoringClient:
    return MonitoringClient(c, oc(), timeout=cfg().settings.oc_timeout_seconds)


def _am_index(m: MonitoringClient) -> tuple[dict | None, str]:
    try:
        return al.am_index(m.am_alerts()), ""
    except MonitoringError as e:
        return None, f"\nNote: silence/inhibition status unavailable - {e}"


@tool
def list_alerts(cluster_name: str, severity: str = "", namespace: str = "", state: str = "firing",
                include_silenced: bool = False, limit: int = 30) -> str:
    """Alerts currently firing (or pending) on a cluster, grouped by alert name, most severe first,
    with affected namespaces/objects. By default ONLY the team's focus severities (critical, high) are
    shown; lower ones are just counted. severity: '' (focus) | 'all' | e.g. 'critical' or 'critical,warning'.
    Silenced/inhibited alerts are hidden unless include_silenced. state: firing | pending | all."""
    c = cluster(cluster_name)
    sevs = _severities(severity)
    if state not in ("firing", "pending", "all"):
        raise ValueError("state must be firing, pending or all")
    if namespace:
        valid_namespace(namespace)
    m = mon(c)
    r = _parallel(rules=m.alert_rules, am=m.am_alerts)
    if isinstance(r["rules"], Exception):
        raise r["rules"]
    idx, note = (None, f"\nNote: silence status unavailable - {r['am']}") if isinstance(r["am"], Exception) \
        else (al.am_index(r["am"]), "")
    report = al.alerts_report(al.flatten_alerts(r["rules"]), idx, severities=sevs, namespace=namespace,
                              state=state, include_suppressed=include_silenced, limit=max(1, min(limit, 100)))
    return f"== {c.name} alerts ==\n{report}{note}"


def _correlate(c: Cluster, target: tuple[str, str, str]) -> str:
    kind, ns, name = target
    try:
        if kind == "pod":
            return diagnose_pod.__wrapped__(c.name, ns, name, 25)  # type: ignore[attr-defined]
        if kind in ("deployment", "statefulset", "daemonset"):
            return az.workload_summary(oc().json(c, ["get", kind, valid_name(name), "-n", valid_namespace(ns)]))[0]
        if kind == "job":
            j = oc().json(c, ["get", "job", valid_name(name), "-n", valid_namespace(ns)])
            st = j.get("status", {})
            conds = "; ".join(f"{x.get('type')}: {x.get('reason', '')} {x.get('message', '')}"[:200]
                              for x in st.get("conditions", []))
            return (f"Job {name}: succeeded={st.get('succeeded', 0)} failed={st.get('failed', 0)} "
                    f"active={st.get('active', 0)} started {az.age(st.get('startTime'))} ago. {conds}")
        if kind == "hpa":
            return oc().run(c, ["describe", "hpa", valid_name(name), "-n", valid_namespace(ns)])[-1500:]
        if kind == "pvc":
            p = oc().json(c, ["get", "pvc", valid_name(name), "-n", valid_namespace(ns)])
            line = (f"PVC {name}: {p.get('status', {}).get('phase')} capacity={p.get('status', {}).get('capacity', {}).get('storage')} "
                    f"storageClass={p.get('spec', {}).get('storageClassName')}")
            try:
                used = mon(c).query(f'kubelet_volume_stats_used_bytes{{namespace="{ns}",persistentvolumeclaim="{name}"}}'
                                    f' / kubelet_volume_stats_capacity_bytes{{namespace="{ns}",persistentvolumeclaim="{name}"}}')
                if used:
                    line += f" used={float(used[0]['value'][1]):.0%}"
            except MonitoringError:
                pass
            return line
        if kind == "node":
            return az.nodes_report({"items": [oc().json(c, ["get", "node", valid_name(name)])]})
        if kind == "clusteroperator":
            return az.cluster_operators_report({"items": [oc().json(c, ["get", "clusteroperator", valid_name(name)])]})
    except (OcError, UnsafeRequest) as e:
        return f"(could not inspect {kind}/{name}: {e})"
    return ""


@tool
def diagnose_alert(cluster_name: str, alertname: str, namespace: str = "", max_instances: int = 5,
                   detail: str = "brief") -> str:
    """Deep-dive one alert: rule, firing instances, live PromQL value, 24h history, affected objects, playbook.
    detail: brief (default, compact) | full (complete pod diagnosis + full playbook)."""
    brief = detail != "full"
    c = cluster(cluster_name)
    if not _ALERTNAME.match(alertname or ""):
        raise ValueError(f"Invalid alert name '{alertname}'")
    if namespace:
        valid_namespace(namespace)
    m = mon(c)
    groups = m.alert_rules()
    rules = al.find_rules(groups, alertname)
    if not rules:
        names = sorted({r.get("name") for g in groups for r in g.get("rules", []) if r.get("name")})
        close = difflib.get_close_matches(alertname, names, n=5, cutoff=0.5)
        return (f"No alerting rule named '{alertname}' on {c.name}."
                + (f" Did you mean: {', '.join(close)}?" if close else "")
                + " (You only see rules your RBAC allows.)")

    instances = [a for a in al.flatten_alerts(groups) if a["alertname"] == alertname
                 and (not namespace or a["labels"].get("namespace") == namespace)]
    instances.sort(key=lambda a: (a["state"] != "firing", a.get("activeAt") or ""))
    idx, am_note = _am_index(m)

    sel = f'alertname="{alertname}",alertstate="firing"' + (f',namespace="{namespace}"' if namespace else "")
    rule0 = rules[0][1]
    r = _parallel(
        now=lambda: m.query(rule0.get("query", "")),
        hist=lambda: m.query(f"sum by (namespace) (count_over_time(ALERTS{{{sel}}}[24h:1m]))"),
    )

    out = [f"== {alertname} on {c.name}{' / ' + namespace if namespace else ''} =="]
    rule_sevs = {str(r.get("labels", {}).get("severity", "none")).lower() for _, r in rules}
    if not rule_sevs & _focus():
        out.append(f"NOTE: severity {'/'.join(sorted(rule_sevs))} is below the team focus "
                   f"({', '.join(sorted(_focus()))}); usually not worth investigating unless it's causing a bigger issue.")
    for g, rule in rules:
        lab = rule.get("labels", {})
        ann = rule.get("annotations", {})
        expr = _oneline(rule.get("query", ""))[:600]
        err = f" ERROR: {rule['lastError']}" if rule.get("lastError") else ""
        out.append(f"Rule: severity={lab.get('severity', '?')} for={al.duration_s(rule.get('duration'))}s "
                   f"health={rule.get('health', '?')}{err}"
                   f"\n  defined in: {al.rule_source(g.get('file', ''))} (group {g.get('name')})"
                   f"\n  expr: {expr}")
        if ann.get("description") or ann.get("summary"):
            out.append("  description: " + _oneline(ann.get("description") or ann.get("summary"))[:400])
        if ann.get("runbook_url"):
            out.append(f"  Red Hat runbook: {ann['runbook_url']}")

    firing = [a for a in instances if a["state"] == "firing"]
    pending = [a for a in instances if a["state"] == "pending"]
    if instances:
        out.append(f"\nInstances: {len(firing)} firing, {len(pending)} pending")
        for a in instances[:max(1, min(max_instances, 20))]:
            tag = al.suppression(a, idx)
            out.append(f"- [{a['state']}] {al.ident(a['labels'])} since {az.age(a.get('activeAt'))} "
                       f"value={al.fmt_value(a.get('value'))}{' [' + tag + ']' if tag else ''}")
        if len(instances) > max_instances:
            out.append(f"  ... {len(instances) - max_instances} more")
    else:
        out.append("\nNot firing or pending right now.")

    def now_fmt(res):
        if namespace:
            res = [s for s in res if s.get("metric", {}).get("namespace") == namespace]
        return al.query_result_report(res, limit=3 if brief else 10)

    out.append("\nExpression right now (what the alert sees):\n" + _or_err(r["now"], now_fmt))
    out.append("Firing history, last 24h (minutes):\n" + _or_err(
        r["hist"], lambda res: al.query_result_report(res, limit=8) if res else "did not fire in the last 24h"))

    targets: list[tuple[str, str, str]] = []
    for a in (firing or pending)[:3]:
        for t in al.targets_from_labels(a["labels"]):
            if t not in targets:
                targets.append(t)
    if targets:
        out.append("\nAffected objects:")
        for t in targets[:2 if brief else 3]:
            if brief and t[0] in ("pod", "node", "clusteroperator", "pvc"):
                kind = "workload" if t[0] == "pod" else t[0]
                ev_lines, fixes, _ = _evidence(c, kind, t[1], t[2], [a for a in (firing or pending)
                                                                    if a["labels"].get(t[0] if t[0] != "pod" else "pod") == t[2]]
                                               or (firing or pending))
                out.append(f"--- {t[0]} {t[1] + '/' if t[1] else ''}{t[2]} ---\n" + "\n".join(ev_lines)
                           + ("\nfix: " + "; ".join(fixes) if fixes else ""))
            else:
                out.append(f"--- {t[0]} {t[1] + '/' if t[1] else ''}{t[2]} ---\n{_correlate(c, t)}")

    books = al.load_playbooks()
    if brief:
        fix = al.playbook_fix(alertname, books, 3)
        out.append("\nPlaybook fix: " + ("; ".join(fix) if fix else "none yet (add to runbooks/alert-playbooks.yaml)"))
    else:
        pb = al.playbook_text(alertname, books)
        out.append("\nPlaybook:\n" + (pb or "No team playbook for this alert yet - add one to runbooks/alert-playbooks.yaml."))
    if am_note:
        out.append(am_note)
    return "\n".join(out)


@tool
def alert_noise_report(cluster_name: str, hours: int = 24, limit: int = 20, severity: str = "") -> str:
    """Which alerts fired the longest and which flap (re-fire repeatedly) over the last N hours (max 168).
    Use for alert-fatigue reviews and tuning thresholds / for: durations.
    severity: '' = team focus (critical, high) | 'all' | comma list."""
    c = cluster(cluster_name)
    h = max(1, min(hours, 168))
    sevs = _severities(severity)
    sev_sel = f',severity=~"{"|".join(sorted(sevs))}"' if sevs else ""  # values validated against a fixed list
    m = mon(c)
    r = _parallel(
        minutes=lambda: m.query(
            f'sum by (alertname, severity) (count_over_time(ALERTS{{alertstate="firing"{sev_sel}}}[{h}h:1m]))', 60),
        refires=lambda: m.query(f"sum by (alertname) (changes(ALERTS_FOR_STATE{{{sev_sel.lstrip(',')}}}[{h}h]))", 60),
    )
    if isinstance(r["minutes"], Exception):
        raise r["minutes"]
    refires = [] if isinstance(r["refires"], Exception) else r["refires"]
    return f"== {c.name} ==\n" + al.noise_report(r["minutes"], refires, h, max(1, min(limit, 50)), severities=sevs)


@tool
def list_silences(cluster_name: str, active_only: bool = True) -> str:
    """Alertmanager silences (who silenced what, until when, why). Read-only: silences are created
    by humans in the console (Observe -> Alerting -> Silences)."""
    c = cluster(cluster_name)
    return f"== {c.name} ==\n" + al.silences_report(mon(c).am_silences(), active_only)


@tool
def query_metrics(cluster_name: str, promql: str, limit: int = 15) -> str:
    """Run an instant PromQL query against the cluster's Thanos Querier (platform + user-workload metrics).
    Examples: up{job="my-app"} == 0 ; topk(5, container_memory_working_set_bytes{namespace="shop"}).
    Keep queries targeted; results are capped."""
    c = cluster(cluster_name)
    return al.query_result_report(mon(c).query(promql), limit=max(1, min(limit, 50)))


# =========================================================================== one-call alert resolution

def _pod_evidence(c: Cluster, ns: str, pod: str) -> tuple[list[str], list[str], str]:
    p = oc().json(c, ["get", "pod", valid_name(pod, "pod"), "-n", valid_namespace(ns)])
    _, problems = az.pod_detail(p)
    spec, st = p.get("spec", {}), p.get("status", {})
    statuses = st.get("containerStatuses", [])
    restarts = sum(x.get("restartCount", 0) for x in statuses)
    ev, fixes = [f"pod {pod}: {', '.join(problems) or st.get('phase', '?')}, restarts={restarts}"], []
    limits = {x["name"]: x.get("resources", {}).get("limits", {}) for x in spec.get("containers", [])}
    crashed: list[str] = []
    oom_containers: list[str] = []
    for cs in statuses:
        lt = cs.get("lastState", {}).get("terminated") or {}
        if lt:
            if cs.get("name"):
                crashed.append(cs["name"])
            if lt.get("reason") == "OOMKilled":
                oom_containers.append(cs["name"])
            ev.append(f"last exit of {cs['name']}: {lt.get('reason')} code={lt.get('exitCode')} "
                      f"(mem limit {limits.get(cs['name'], {}).get('memory', 'none')})")
    try:
        evs = oc().json(c, ["get", "events", "-n", ns, f"--field-selector=involvedObject.name={pod}"])
        warn = [e for e in evs.get("items", []) if e.get("type") != "Normal"]
        warn.sort(key=lambda e: e.get("lastTimestamp") or "", reverse=True)
        for e in warn[:2]:
            ev.append(f"event {e.get('reason')}: {(e.get('message') or '').strip()[:160]}")
    except OcError as e:
        ev.append(f"events unavailable: {str(e)[:180]}")
    try:
        log_container = crashed[0] if len(crashed) == 1 else (statuses[0]["name"] if len(statuses) == 1 else "")
        logs = _logs(c, ns, pod, log_container, previous=bool(crashed), tail=300)
        errs = al.error_lines(logs, 4)
        if errs:
            ev.append("log: " + "\n        ".join(errs))
    except OcError as e:
        ev.append(f"logs unavailable: {str(e)[:180]}")
    if oom_containers:
        for name in oom_containers:
            limit = limits.get(name, {}).get("memory", "not configured")
            fixes.append(f"investigate OOMKilled container {name}: verify historical demand against its "
                         f"{limit} limit, node memory pressure, and runtime memory settings; no safe new limit "
                         "can be calculated from the available evidence")
    elif "ImagePullBackOff" in problems or "ErrImagePull" in problems:
        fixes.append("fix the image name/tag or the pull secret named in the event")
    elif "CreateContainerConfigError" in problems:
        fixes.append("create the missing ConfigMap/Secret key named in the event, or fix the reference")
    elif "Unschedulable" in problems or "Pending" in problems:
        fixes.append("free capacity / lower requests / fix nodeSelector-taints per the FailedScheduling event")
    elif "CrashLoopBackOff" in problems:
        fixes.append("fix the application error in the log line(s) above, then roll out")
    elif "NotReady" in problems:
        fixes.append("fix the readiness probe path/port or the app's dependency it waits on")
    return ev, fixes, spec.get("nodeName", "")


def _evidence(c: Cluster, kind: str, ns: str, name: str, alerts: list[dict]) -> tuple[list[str], list[str], str]:
    """Compact evidence + concrete fixes for one issue. Never raises."""
    try:
        if kind == "workload":
            pods = [a["labels"]["pod"] for a in alerts if a["labels"].get("pod")]
            if pods:
                return _pod_evidence(c, ns, pods[0])
            lb = alerts[0]["labels"]
            wk = next((k for k in ("deployment", "statefulset", "daemonset") if lb.get(k)), None)
            if wk:
                obj = oc().json(c, ["get", wk, valid_name(name), "-n", valid_namespace(ns)])
                text, _ = az.workload_summary(obj)
                ev = [ln.strip() for ln in text.splitlines() if not ln.strip().startswith("container ")][:3]
                sel = az.selector_string(obj)
                bad = [r for r in _pods_tsv(c, ns, sel) if r.problems()] if sel else []
                if bad:
                    pev, fixes, node = _pod_evidence(c, ns, bad[0].name)
                    return ev + pev, fixes, node
                return ev, [], ""
            if lb.get("job_name"):
                return [_correlate(c, ("job", ns, name))[:300]], [], ""
        if kind == "node":
            n = oc().json(c, ["get", "node", valid_name(name)])
            conds = n.get("status", {}).get("conditions", [])
            bad = [f"{x['type']}={x.get('status')} {x.get('reason', '')}: {(x.get('message') or '')[:120]}"
                   for x in conds if (x["type"] == "Ready") != (x.get("status") == "True")]
            if n.get("spec", {}).get("unschedulable"):
                bad.append("SchedulingDisabled (cordoned)")
            return [f"node {name}: " + ("; ".join(bad) if bad else "conditions look OK now")], [], ""
        if kind == "clusteroperator":
            co = oc().json(c, ["get", "clusteroperator", valid_name(name)])
            conds = {x["type"]: x for x in co.get("status", {}).get("conditions", [])}
            bits = [f"{t}={conds[t].get('status')}: {(conds[t].get('message') or '')[:200]}"
                    for t in ("Available", "Degraded") if t in conds
                    and (conds[t].get("status") == "True") == (t == "Degraded")]
            return [f"clusteroperator {name}: " + ("; ".join(bits) or "healthy now")], \
                   [f"check the pods in openshift-{name} and follow the Degraded message"], ""
        if kind == "pvc":
            pvc = oc().json(c, ["get", "pvc", valid_name(name), "-n", valid_namespace(ns)])
            cap = pvc.get("status", {}).get("capacity", {}).get("storage", "?")
            line = f"pvc {name}: capacity={cap} storageClass={pvc.get('spec', {}).get('storageClassName')}"
            usage_pct = None
            try:
                used = mon(c).query(f'kubelet_volume_stats_used_bytes{{namespace="{ns}",persistentvolumeclaim="{name}"}}'
                                    f' / kubelet_volume_stats_capacity_bytes{{namespace="{ns}",persistentvolumeclaim="{name}"}}')
                if used:
                    usage_pct = float(used[0]["value"][1])
                    line += f" used={usage_pct:.0%}"
            except MonitoringError:
                line += " usage metrics unavailable"
            next_step = ("review historical growth, backend free capacity, StorageClass expansion policy, "
                         "and workload retention before proposing a new size; no safe target can be calculated "
                         "from the available evidence")
            if usage_pct is not None and usage_pct >= 0.9:
                next_step = ("capacity is high in the current sample; verify historical growth and backend free "
                             "capacity, then use the approved storage expansion procedure. No target size is inferred.")
            return [line], [next_step], ""
        q = alerts[0]["rule"].get("query", "")
        res = mon(c).query(q) if q else []
        return ["now: " + al.query_result_report(res, limit=3).replace("\n", "; ")], [], ""
    except (OcError, UnsafeRequest, ValueError) as e:
        return [f"(evidence unavailable: {str(e)[:200]})"], [], ""


@tool
def resolve_alerts(cluster_name: str, namespace: str = "", max_issues: int = 5) -> str:
    """ONE call for alert troubleshooting: fetches critical/high firing alerts, groups them into issues by
    root object (node, operator, workload, PVC), gathers evidence (exit codes, events, error log lines,
    node/operator conditions, PVC usage) and returns a cause + concrete fix per issue. Use this first."""
    c = cluster(cluster_name)
    if namespace:
        valid_namespace(namespace)
    focus = _focus()
    m = mon(c)
    r = _parallel(rules=m.alert_rules, am=m.am_alerts)
    if isinstance(r["rules"], Exception):
        raise r["rules"]
    idx = None if isinstance(r["am"], Exception) else al.am_index(r["am"])
    firing = [a for a in al.flatten_alerts(r["rules"]) if a["state"] == "firing"
              and a["alertname"] not in al.ALWAYS_ON and (not namespace or a["labels"].get("namespace") == namespace)]
    silenced = [a for a in firing if al.suppression(a, idx)]
    firing = [a for a in firing if not al.suppression(a, idx)]
    ignored = [a for a in firing if a["severity"] not in focus]
    firing = [a for a in firing if a["severity"] in focus]
    foot = (f"ignored lower-severity: {al._sev_counts(ignored) or 0}; silenced: {len(silenced)}"
            + ("" if idx is not None else " (silence status unknown)"))
    if not firing:
        return f"{c.name}: no {'/'.join(sorted(focus))} alerts firing{' in ' + namespace if namespace else ''}. {foot}"

    issues: dict[tuple, list[dict]] = {}
    for a in firing:
        issues.setdefault(al.issue_key(a), []).append(a)
    # merge pod-derived names into a workload named by another alert (api-7d9f -> api)
    for k in sorted([k for k in issues if k[0] == "workload"], key=lambda k: -len(k[2])):
        parent = next((p for p in issues if p[0] == "workload" and p[1] == k[1] and p != k
                       and k[2].startswith(p[2] + "-")), None)
        if parent:
            issues[parent] += issues.pop(k)
    ranked = sorted(issues.items(), key=lambda kv: (min(al.SEVERITY_ORDER.get(a["severity"], 6) for a in kv[1]),
                                                    -len(kv[1])))
    shown = ranked[:max(1, min(max_issues, 10))]
    ev = _parallel(**{f"i{i}": (lambda k=k, al_=al_: _evidence(c, k[0], k[1], k[2], al_))
                      for i, (k, al_) in enumerate(shown)})
    books = al.load_playbooks()
    node_issue = {k[2]: i + 1 for i, (k, _) in enumerate(shown) if k[0] == "node"}

    sev_count = al._sev_counts([a for _, items in ranked for a in items])
    out = [f"{c.name} ({c.tier}): {len(ranked)} issue(s) from {len(firing)} alert(s) [{sev_count}]. {foot}",
           "Fixes on this tier: " + ("apply on dev-qa directly or via Git." if c.tier == "nonprod"
                                     else "read-only - raise a change / fix in Git (Argo CD); don't edit live.")]
    for i, (k, items) in enumerate(shown, 1):
        result = ev[f"i{i - 1}"]
        lines, fixes, node = result if not isinstance(result, Exception) else ([f"(error: {result})"], [], "")
        names = sorted({a["alertname"] for a in items})
        sev = min((a["severity"] for a in items), key=lambda x: al.SEVERITY_ORDER.get(x, 6))
        oldest = min((a.get("activeAt") or "" for a in items), default="")
        where = {"workload": f"{k[1]}/{k[2]}", "node": f"node {k[2]}", "clusteroperator": f"operator {k[2]}",
                 "pvc": f"pvc {k[1]}/{k[2]}", "service": f"svc {k[1]}/{k[2]}"}.get(k[0], k[1] or "cluster")
        out.append(f"\n#{i} [{sev}] {' + '.join(names)}{f' x{len(items)}' if len(items) > 1 else ''} - {where} "
                   f"({az.age(oldest)})")
        out += [f"   {ln}" for ln in lines]
        if node and node in node_issue and node_issue[node] != i:
            out.append(f"   likely a symptom of #{node_issue[node]} (its node {node} is alerting)")
        fix = fixes or [f for n in names for f in al.playbook_fix(n, books, 1)]
        if fix:
            out.append("   fix: " + "\n        ".join(dict.fromkeys(fix[:3])))
        url = next((a["annotations"].get("runbook_url") for a in items if a["annotations"].get("runbook_url")), "")
        if url:
            out.append(f"   ref: {url}")
    if len(ranked) > len(shown):
        out.append(f"\n+{len(ranked) - len(shown)} more issue(s); raise max_issues or filter by namespace.")
    out.append("\nMore detail on one issue: diagnose_alert(cluster_name, alertname).")
    return "\n".join(out)


# =========================================================================== prompts (slash commands)

@mcp.prompt()
def triage(cluster_name: str, namespace: str, symptom: str = "app is down") -> str:
    """Structured triage of an issue in one namespace."""
    return (f"Troubleshoot this issue on cluster '{cluster_name}', namespace '{namespace}'. Symptom: {symptom}.\n"
            "Use the ocp-troubleshooter tools in this order: namespace_health -> diagnose_workload or "
            "check_route for the affected app -> diagnose_pod for the first broken pod -> get_runbook for the "
            "matching runbook. Keep tool calls to the minimum needed.\n"
            "Answer with: 1) Symptom 2) Evidence (exact event/log lines) 3) Root cause (confidence) "
            "4) Fix steps (say if it needs a prod change by a human) 5) How to verify.")


@mcp.prompt()
def handover_note(cluster_name: str, namespace: str = "") -> str:
    """Write an on-call handover note from the current state of a cluster or namespace."""
    scope = f"namespace '{namespace}'" if namespace else "the whole cluster"
    return (f"Check {scope} on cluster '{cluster_name}' using cluster_health or namespace_health "
            "(one call is enough unless something is broken). Then write a short on-call handover note: "
            "what is healthy, what is broken (with pod/workload names), what was already checked, "
            "and the next action for the incoming engineer. Plain text, under 15 lines.")


@mcp.prompt()
def alert_triage(cluster_name: str, severity: str = "") -> str:
    """Work through the critical and high alerts firing on a cluster (lower severities are ignored)."""
    which = severity or "critical and high"
    return (f"Triage the {which} alerts firing on cluster '{cluster_name}'. Call list_alerts once "
            f"(severity='{severity}'). Ignore medium/low/warning/info alerts unless one is clearly the root cause "
            "of a critical/high alert. Group alerts that share a cause (e.g. a NotReady node causing pod alerts) "
            "and run diagnose_alert only for the root-cause candidates, not for every symptom. For each issue give: "
            "alert(s), affected objects, evidence, root cause, fix, owner (platform team vs app team), and whether "
            "it needs a prod change by a human. End with alerts that look like noise and should be tuned.")


@mcp.prompt()
def fix_alerts(cluster_name: str, namespace: str = "") -> str:
    """Lowest-token alert fix: one resolve_alerts call, short answer."""
    scope = f", namespace '{namespace}'" if namespace else ""
    return (f"Call resolve_alerts once for cluster '{cluster_name}'{scope}. Do not call other tools. "
            "Answer in at most 4 lines per issue: what's wrong, evidence (one line), fix, who applies it. "
            "No preamble, no repetition of the tool output.")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
