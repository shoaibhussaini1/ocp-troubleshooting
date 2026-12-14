"""Pure functions: Kubernetes/OpenShift JSON in, short human-readable findings out.

No cluster access here, so everything is unit-testable with fixtures.
Output is deliberately compact text: fewer tokens per call = fewer AI credits burned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

# jsonpath that turns `oc get pods` into one tab-separated line per pod (tiny vs -o json)
POD_TSV_JSONPATH = (
    r'jsonpath={range .items[*]}'
    r'{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{.status.phase}{"\t"}{.status.reason}{"\t"}'
    r'{.status.containerStatuses[*].ready}{"\t"}{.status.containerStatuses[*].restartCount}{"\t"}'
    r'{.status.containerStatuses[*].state.waiting.reason}{"\t"}'
    r'{.status.containerStatuses[*].lastState.terminated.reason}{"\t"}'
    r'{.status.initContainerStatuses[*].state.waiting.reason}{"\t"}'
    r'{.status.conditions[?(@.type=="PodScheduled")].reason}{"\t"}'
    r'{.metadata.creationTimestamp}{"\n"}{end}'
)

BAD_WAITING = {
    "CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError",
    "CreateContainerError", "InvalidImageName", "RunContainerError", "ErrImageNeverPull",
}

HINTS: dict[str, tuple[str, str]] = {
    "CrashLoopBackOff": ("App starts then exits. Read PREVIOUS logs and the exact termination reason; "
                         "exit code 137 means SIGKILL and does not alone prove OOMKilled.", "crashloopbackoff"),
    "OOMKilled": ("A container reports an OOM kill. Attribute it to the exact container and compare historical "
                  "demand, its configured limit, node memory pressure, and runtime constraints before sizing changes.",
                  "oomkilled"),
    "ImagePullBackOff": ("Image cannot be pulled: check image name/tag, registry reachability and the "
                         "pull secret linked to the service account.", "imagepullbackoff"),
    "ErrImagePull": ("Image cannot be pulled: check image name/tag, registry reachability and the pull secret.",
                     "imagepullbackoff"),
    "CreateContainerConfigError": ("A referenced ConfigMap/Secret or key is missing. "
                                   "Check the pod events for the exact name.", "crashloopbackoff"),
    "Unschedulable": ("Scheduler cannot place the pod: read the FailedScheduling event (insufficient "
                      "cpu/memory, taints, node selectors, PVC zone).", "pending-pods"),
    "Pending": ("Pod not started yet: check FailedScheduling / FailedMount / quota events.", "pending-pods"),
    "NotReady": ("Containers run but readiness probe fails: check probe path/port and app startup time.",
                 "route-503"),
    "Evicted": ("Node evicted the pod (usually disk or memory pressure on the node).", "pending-pods"),
    "FailedMount": ("Volume could not be mounted: check PVC status, storage class and the referenced "
                    "ConfigMap/Secret names.", "pending-pods"),
}


# --------------------------------------------------------------------------- time helpers

def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def age(value: str | None, now: datetime | None = None) -> str:
    t = _ts(value)
    if not t:
        return "?"
    secs = int(((now or datetime.now(timezone.utc)) - t).total_seconds())
    if secs < 0:
        return "0s"
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{secs // size}{unit}"
    return f"{secs}s"


# --------------------------------------------------------------------------- pods (TSV)

@dataclass
class PodRow:
    namespace: str
    name: str
    phase: str
    reason: str = ""
    ready: list[bool] = field(default_factory=list)
    restarts: int = 0
    waiting: list[str] = field(default_factory=list)
    last_terminated: list[str] = field(default_factory=list)
    init_waiting: list[str] = field(default_factory=list)
    sched_reason: str = ""
    created: str = ""

    def problems(self, now: datetime | None = None) -> list[str]:
        p: list[str] = []
        if self.phase == "Succeeded":
            return p
        if self.phase == "Failed":
            p.append(self.reason or "Failed")
        if self.phase == "Unknown":
            p.append("Unknown (node unreachable?)")
        p += [f"Init:{w}" for w in self.init_waiting if w]
        p += [w for w in self.waiting if w in BAD_WAITING]
        if self.phase == "Pending":
            if self.sched_reason == "Unschedulable":
                p.append("Unschedulable")
            elif not p:
                created = _ts(self.created)
                stuck = created and ((now or datetime.now(timezone.utc)) - created).total_seconds() > 600
                if stuck:
                    p.append("Pending>10m" + (f" ({','.join(self.waiting)})" if self.waiting else ""))
        if "OOMKilled" in self.last_terminated:
            p.append("OOMKilled(last)")
        if self.phase == "Running" and self.ready and not all(self.ready) and not p:
            p.append("NotReady")
        if self.restarts >= 5:
            p.append(f"Restarts={self.restarts}")
        return list(dict.fromkeys(p))


def parse_pod_tsv(text: str) -> list[PodRow]:
    rows: list[PodRow] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        f = line.split("\t")
        f += [""] * (11 - len(f))
        restarts = sum(int(x) for x in f[5].split() if x.isdigit())
        rows.append(PodRow(
            namespace=f[0], name=f[1], phase=f[2], reason=f[3],
            ready=[x == "true" for x in f[4].split()], restarts=restarts,
            waiting=f[6].split(), last_terminated=f[7].split(), init_waiting=f[8].split(),
            sched_reason=f[9].strip(), created=f[10].strip(),
        ))
    return rows


def unhealthy_pods_report(rows: list[PodRow], limit: int = 50, now: datetime | None = None,
                          show_namespace: bool = True) -> str:
    bad = [(r, r.problems(now)) for r in rows]
    bad = [(r, p) for r, p in bad if p]
    if not rows:
        return "No pods found."
    if not bad:
        return f"All {len(rows)} pods look healthy (no crashloops, pull errors, pending, OOM or NotReady)."
    by_reason: dict[str, int] = {}
    for _, probs in bad:
        key = re.sub(r"[=(].*", "", probs[0])
        by_reason[key] = by_reason.get(key, 0) + 1
    out = [f"{len(bad)} of {len(rows)} pods need attention. By main reason: "
           + ", ".join(f"{k}={v}" for k, v in sorted(by_reason.items(), key=lambda kv: -kv[1]))]
    bad.sort(key=lambda rp: (-rp[0].restarts, rp[0].namespace, rp[0].name))
    for r, probs in bad[:limit]:
        where = f"{r.namespace}/{r.name}" if show_namespace else r.name
        out.append(f"- {where}  phase={r.phase} restarts={r.restarts} age={age(r.created, now)}  -> {', '.join(probs)}")
    if len(bad) > limit:
        out.append(f"... {len(bad) - limit} more not shown (filter by namespace).")
    return "\n".join(out)


# --------------------------------------------------------------------------- single pod (JSON)

def _state_str(state: dict) -> str:
    if not state:
        return "-"
    (kind, d), = state.items()
    bits = [kind]
    for k in ("reason", "exitCode", "signal"):
        if d.get(k) not in (None, ""):
            bits.append(f"{k}={d[k]}")
    if d.get("message"):
        bits.append(f"msg={d['message'][:200]!r}")
    if d.get("finishedAt"):
        bits.append(f"finished {age(d['finishedAt'])} ago")
    return " ".join(bits)


def pod_detail(pod: dict) -> tuple[str, list[str]]:
    """Returns (text summary, problem keywords)."""
    meta, spec, st = pod.get("metadata", {}), pod.get("spec", {}), pod.get("status", {})
    owners = ", ".join(f"{o.get('kind')}/{o.get('name')}" for o in meta.get("ownerReferences", []))
    lines = [f"Pod {meta.get('namespace')}/{meta.get('name')}  phase={st.get('phase')}"
             f"{' reason=' + st['reason'] if st.get('reason') else ''}  node={spec.get('nodeName', '-')}"
             f"  age={age(meta.get('creationTimestamp'))}  owner={owners or '-'}"]
    if st.get("message"):
        lines.append(f"  status message: {st['message'][:300]}")
    problems: list[str] = []
    for c in st.get("conditions", []):
        if c.get("status") != "True":
            lines.append(f"  condition {c.get('type')}=False {c.get('reason', '')}: {c.get('message', '')[:300]}")
            if c.get("reason") == "Unschedulable":
                problems.append("Unschedulable")
    spec_by_name = {c["name"]: c for c in spec.get("containers", []) + spec.get("initContainers", [])}
    statuses = [("init", s) for s in st.get("initContainerStatuses", [])] + \
               [("", s) for s in st.get("containerStatuses", [])]
    for kind, cs in statuses:
        name = cs.get("name")
        res = spec_by_name.get(name, {}).get("resources", {})
        lines.append(f"  {'init ' if kind else ''}container {name}: ready={cs.get('ready')} "
                     f"restarts={cs.get('restartCount', 0)} image={cs.get('image')}")
        lines.append(f"      now:  {_state_str(cs.get('state', {}))}")
        if cs.get("lastState"):
            lines.append(f"      last: {_state_str(cs['lastState'])}")
        if res:
            lines.append(f"      requests={res.get('requests', {})} limits={res.get('limits', {})}")
        w = cs.get("state", {}).get("waiting", {}).get("reason")
        if w in BAD_WAITING:
            problems.append(w)
        if cs.get("lastState", {}).get("terminated", {}).get("reason") == "OOMKilled" or \
           cs.get("state", {}).get("terminated", {}).get("reason") == "OOMKilled":
            problems.append("OOMKilled")
        if st.get("phase") == "Running" and not cs.get("ready") and not kind:
            problems.append("NotReady")
    if st.get("reason") == "Evicted":
        problems.append("Evicted")
    if st.get("phase") == "Pending" and not problems:
        problems.append("Pending")
    if "NotReady" in problems and len(set(problems)) > 1:
        problems = [p for p in problems if p != "NotReady"]  # the real cause is already listed
    for c in spec.get("containers", []):
        probes = [p for p in ("livenessProbe", "readinessProbe", "startupProbe") if c.get(p)]
        if probes:
            lines.append(f"  probes on {c['name']}: {', '.join(probes)}")
    return "\n".join(lines), list(dict.fromkeys(problems))


def hints_for(problems: list[str], events_text: str = "") -> str:
    keys = list(problems)
    if "FailedMount" in events_text:
        keys.append("FailedMount")
    seen, out = set(), []
    for p in keys:
        base = re.sub(r"^Init:|\(.*\)|=.*|>.*", "", p)
        if base in HINTS and base not in seen:
            seen.add(base)
            hint, rb = HINTS[base]
            out.append(f"- {base}: {hint} (runbook: {rb})")
    return "\n".join(out)


# --------------------------------------------------------------------------- events

def _event_time(e: dict) -> str:
    return (e.get("lastTimestamp") or (e.get("series") or {}).get("lastObservedTime")
            or e.get("eventTime") or e.get("metadata", {}).get("creationTimestamp") or "")


def events_report(events: dict, warnings_only: bool = True, limit: int = 40,
                  name_prefix: str | None = None) -> str:
    items = events.get("items", [])
    if warnings_only:
        items = [e for e in items if e.get("type") != "Normal"]
    if name_prefix:
        items = [e for e in items if e.get("involvedObject", {}).get("name", "").startswith(name_prefix)]
    items.sort(key=_event_time, reverse=True)
    if not items:
        return "No " + ("warning " if warnings_only else "") + "events found (events are kept ~1h by default)."
    out = []
    for e in items[:limit]:
        io = e.get("involvedObject", {})
        count = e.get("count") or (e.get("series") or {}).get("count") or 1
        out.append(f"- {age(_event_time(e))} ago {e.get('type')} {e.get('reason')} "
                   f"{io.get('kind')}/{io.get('name')}{f' (x{count})' if count and count > 1 else ''}: "
                   f"{(e.get('message') or '').strip()[:300]}")
    if len(items) > limit:
        out.append(f"... {len(items) - limit} older events not shown.")
    return "\n".join(out)


# --------------------------------------------------------------------------- workloads

def selector_string(obj: dict) -> str | None:
    sel = obj.get("spec", {}).get("selector")
    if not sel:
        return None
    if "matchLabels" not in sel and "matchExpressions" not in sel:  # DeploymentConfig: plain map
        return ",".join(f"{k}={v}" for k, v in sel.items()) or None
    parts = [f"{k}={v}" for k, v in (sel.get("matchLabels") or {}).items()]
    for ex in sel.get("matchExpressions") or []:
        op, key, vals = ex.get("operator"), ex.get("key"), ex.get("values") or []
        if op == "In":
            parts.append(f"{key} in ({','.join(vals)})")
        elif op == "NotIn":
            parts.append(f"{key} notin ({','.join(vals)})")
        elif op == "Exists":
            parts.append(key)
        elif op == "DoesNotExist":
            parts.append(f"!{key}")
    return ",".join(parts) or None


def workload_summary(obj: dict) -> tuple[str, bool]:
    """Returns (text, healthy)."""
    kind, meta = obj.get("kind", "?"), obj.get("metadata", {})
    spec, st = obj.get("spec", {}), obj.get("status", {})
    healthy = True
    if kind == "DaemonSet":
        desired, ready = st.get("desiredNumberScheduled", 0), st.get("numberReady", 0)
        line = f"{kind} {meta.get('name')}: desired={desired} ready={ready} unavailable={st.get('numberUnavailable', 0)}"
        healthy = ready >= desired
    else:
        desired = spec.get("replicas", 1)
        ready = st.get("readyReplicas", 0)
        line = (f"{kind} {meta.get('name')}: desired={desired} ready={ready} "
                f"available={st.get('availableReplicas', 0)} updated={st.get('updatedReplicas', 0)}")
        if kind == "StatefulSet" and st.get("currentRevision") != st.get("updateRevision"):
            line += f" (rolling: {st.get('currentRevision')} -> {st.get('updateRevision')})"
        if kind == "DeploymentConfig":
            line += f" latestVersion={st.get('latestVersion')}"
        healthy = ready >= desired
        if desired == 0:
            line += "  [scaled to 0]"
    lines = [line]
    for c in st.get("conditions", []):
        bad = (c.get("type") in ("Available", "Progressing") and c.get("status") == "False") or \
              (c.get("type") == "ReplicaFailure" and c.get("status") == "True") or \
              c.get("reason") == "ProgressDeadlineExceeded"
        if bad:
            healthy = False
            lines.append(f"  condition {c.get('type')}={c.get('status')} {c.get('reason', '')}: {c.get('message', '')[:300]}")
    tpl = spec.get("template", {}).get("spec", {})
    for c in tpl.get("containers", []):
        lines.append(f"  container {c.get('name')}: image={c.get('image')} resources={c.get('resources', {})}")
    return "\n".join(lines), healthy


# --------------------------------------------------------------------------- route -> svc -> endpoints

def route_chain(route: dict, svc: dict | None, endpoints: dict | None, pods: list[PodRow] | None) -> str:
    rs, rst = route.get("spec", {}), route.get("status", {})
    out = [f"Route {route.get('metadata', {}).get('name')}: host={rs.get('host')} path={rs.get('path', '/')} "
           f"tls={(rs.get('tls') or {}).get('termination', 'none')} -> service {rs.get('to', {}).get('name')} "
           f"targetPort={(rs.get('port') or {}).get('targetPort', '(any)')}"]
    problems = []
    for ing in rst.get("ingress", []) or []:
        for c in ing.get("conditions", []):
            if c.get("type") == "Admitted" and c.get("status") != "True":
                problems.append(f"Route NOT admitted by router {ing.get('routerName')}: {c.get('reason')} {c.get('message', '')}")
    if svc is None:
        problems.append("Target Service does not exist -> router returns 503.")
        return "\n".join(out + ["PROBLEMS:"] + [f"- {p}" for p in problems])
    ss = svc.get("spec", {})
    ports = ss.get("ports", [])
    out.append(f"Service {svc['metadata']['name']}: type={ss.get('type')} selector={ss.get('selector')} "
               f"ports={[(p.get('name'), p.get('port'), p.get('targetPort')) for p in ports]}")
    tp = (rs.get("port") or {}).get("targetPort")
    if tp is not None and not any(str(tp) in (str(p.get("name")), str(p.get("port")), str(p.get("targetPort")))
                                  for p in ports):
        problems.append(f"Route targetPort '{tp}' matches no Service port name/port/targetPort.")
    if not ss.get("selector"):
        problems.append("Service has no selector (manual Endpoints) - check them by hand.")
    ready = not_ready = 0
    for sub in (endpoints or {}).get("subsets", []) or []:
        ready += len(sub.get("addresses", []) or [])
        not_ready += len(sub.get("notReadyAddresses", []) or [])
    out.append(f"Endpoints: ready={ready} notReady={not_ready}")
    if pods is not None:
        out.append(f"Pods matching selector: {len(pods)} "
                   f"({sum(1 for p in pods if p.ready and all(p.ready))} ready)")
        if not pods and ss.get("selector"):
            problems.append("Service selector matches NO pods (label typo or workload scaled to 0).")
    if ready == 0 and (pods or not_ready):
        problems.append("Pods exist but none are Ready (crashing or readiness probe failing) -> router has no backend -> 503. "
                        "Run diagnose_pod on one of them.")
    out += (["PROBLEMS:"] + [f"- {p}" for p in problems]) if problems else \
        ["No break found in route -> service -> endpoints chain. If users still see errors, check app logs, "
         "TLS/cert, or network policies."]
    return "\n".join(out)


# --------------------------------------------------------------------------- cluster level

def cluster_operators_report(cos: dict) -> str:
    bad = []
    for co in cos.get("items", []):
        conds = {c["type"]: c for c in co.get("status", {}).get("conditions", [])}
        flags = []
        if conds.get("Available", {}).get("status") == "False":
            flags.append("NOT Available")
        if conds.get("Degraded", {}).get("status") == "True":
            flags.append("Degraded")
        if conds.get("Progressing", {}).get("status") == "True":
            flags.append("Progressing")
        if flags:
            msg = (conds.get("Degraded") or conds.get("Available") or {}).get("message", "")
            bad.append(f"- {co['metadata']['name']}: {', '.join(flags)} {msg[:250]}")
    total = len(cos.get("items", []))
    return (f"ClusterOperators: {total - len(bad)}/{total} healthy" + ("\n" + "\n".join(bad) if bad else ""))


def nodes_report(nodes: dict) -> str:
    items = nodes.get("items", [])
    bad = []
    for n in items:
        conds = {c["type"]: c.get("status") for c in n.get("status", {}).get("conditions", [])}
        flags = []
        if conds.get("Ready") != "True":
            flags.append("NotReady")
        flags += [t for t in ("MemoryPressure", "DiskPressure", "PIDPressure") if conds.get(t) == "True"]
        if n.get("spec", {}).get("unschedulable"):
            flags.append("SchedulingDisabled")
        if flags:
            roles = [k.split("/")[-1] for k in n["metadata"].get("labels", {}) if k.startswith("node-role.kubernetes.io/")]
            bad.append(f"- {n['metadata']['name']} ({','.join(roles) or '-'}): {', '.join(flags)}")
    return f"Nodes: {len(items) - len(bad)}/{len(items)} healthy" + ("\n" + "\n".join(bad) if bad else "")


def clusterversion_report(cv: dict) -> str:
    items = cv["items"] if "items" in cv else [cv]
    if not items:
        return "ClusterVersion: unknown"
    st = items[0].get("status", {})
    line = f"OpenShift version: {st.get('desired', {}).get('version', '?')}"
    for c in st.get("conditions", []):
        if (c["type"] == "Failing" and c.get("status") == "True") or (c["type"] == "Progressing" and c.get("status") == "True"):
            line += f"\n- {c['type']}: {c.get('message', '')[:300]}"
    return line


def pvc_report(pvcs: dict) -> str:
    bad = [f"- {p['metadata']['name']}: {p.get('status', {}).get('phase')} "
           f"(storageClass={p.get('spec', {}).get('storageClassName')})"
           for p in pvcs.get("items", []) if p.get("status", {}).get("phase") != "Bound"]
    total = len(pvcs.get("items", []))
    return f"PVCs: {total - len(bad)}/{total} Bound" + ("\n" + "\n".join(bad) if bad else "")


_UNITS = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "m": 1e-3}


def parse_quantity(q) -> float:
    s = str(q).strip()
    for u in sorted(_UNITS, key=len, reverse=True):
        if s.endswith(u):
            try:
                return float(s[: -len(u)]) * _UNITS[u]
            except ValueError:
                return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def quota_report(quotas: dict, threshold: float = 0.9) -> str:
    out = []
    for q in quotas.get("items", []):
        hard, used = q.get("status", {}).get("hard", {}), q.get("status", {}).get("used", {})
        for k, h in hard.items():
            hv, uv = parse_quantity(h), parse_quantity(used.get(k, 0))
            if hv and uv / hv >= threshold:
                out.append(f"- quota {q['metadata']['name']}: {k} used {used.get(k)} of {h} ({uv / hv:.0%})")
    if not quotas.get("items"):
        return "ResourceQuota: none"
    return "ResourceQuota: nothing above 90%" if not out else "ResourceQuota near/at limit (new pods may be rejected):\n" + "\n".join(out)
