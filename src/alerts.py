"""Pure functions for alert troubleshooting: Prometheus/Alertmanager JSON in, short text out."""

from __future__ import annotations

import math
import re
from pathlib import Path

import yaml

from .analyzers import age
from .config import REPO_ROOT

PLAYBOOK_FILE = REPO_ROOT / "runbooks" / "alert-playbooks.yaml"
# OpenShift's built-in rules use critical / warning / info; app teams often use high / medium / low.
SEVERITY_ORDER = {"critical": 0, "high": 1, "warning": 2, "medium": 3, "low": 4, "info": 5, "none": 6}
DEFAULT_FOCUS = ("critical", "high")
ALWAYS_ON = {"Watchdog", "InfoInhibitor"}  # fire by design; not problems
# labels that differ between Prometheus/Thanos and Alertmanager copies of the same alert
_NOISE_LABELS = {"prometheus", "prometheus_replica", "replica", "alertstate", "tenant_id", "thanos_ruler_replica"}
# labels that identify *what* is alerting, in the order we show them
ID_LABELS = ("namespace", "pod", "container", "deployment", "statefulset", "daemonset", "job_name",
             "horizontalpodautoscaler", "persistentvolumeclaim", "node", "instance", "service", "name",
             "condition", "reason", "endpoint", "job")


# --------------------------------------------------------------------------- flattening

def flatten_alerts(groups: list[dict]) -> list[dict]:
    out = []
    for g in groups:
        for r in g.get("rules", []):
            if r.get("type", "alerting") != "alerting":
                continue
            for a in r.get("alerts", []) or []:
                labels = a.get("labels", {})
                out.append({
                    "alertname": labels.get("alertname", r.get("name")),
                    "state": a.get("state", "firing"),
                    "severity": str(labels.get("severity") or "none").lower(),
                    "labels": labels,
                    "annotations": {**r.get("annotations", {}), **a.get("annotations", {})},
                    "activeAt": a.get("activeAt"),
                    "value": a.get("value"),
                    "rule": r,
                    "group": g.get("name", ""),
                    "file": g.get("file", ""),
                })
    return out


def find_rules(groups: list[dict], alertname: str) -> list[tuple[dict, dict]]:
    return [(g, r) for g in groups for r in g.get("rules", [])
            if r.get("type", "alerting") == "alerting" and r.get("name") == alertname]


def label_key(labels: dict) -> tuple:
    return tuple(sorted((k, v) for k, v in labels.items() if k not in _NOISE_LABELS))


def am_index(am_alerts: list[dict]) -> dict[tuple, dict]:
    idx = {}
    for a in am_alerts or []:
        st = a.get("status", {})
        idx[label_key(a.get("labels", {}))] = {
            "state": st.get("state", "active"),
            "silencedBy": st.get("silencedBy") or [],
            "inhibitedBy": st.get("inhibitedBy") or [],
            "receivers": [r.get("name") for r in a.get("receivers", [])],
        }
    return idx


def suppression(alert: dict, idx: dict | None) -> str:
    if not idx:
        return ""
    st = idx.get(label_key(alert["labels"]))
    if not st:
        return ""
    if st["silencedBy"]:
        return "silenced"
    if st["inhibitedBy"]:
        return "inhibited"
    return ""


# --------------------------------------------------------------------------- formatting helpers

def fmt_value(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if math.isnan(f) or math.isinf(f):
        return str(f)
    if f == int(f) and abs(f) < 1e12:
        return str(int(f))
    if abs(f) >= 1e9:
        return f"{f / 1e9:.2f}G"
    if abs(f) >= 1e6:
        return f"{f / 1e6:.2f}M"
    if abs(f) < 0.01:
        return f"{f:.2e}"
    return f"{f:.3g}" if abs(f) < 1 else f"{f:.2f}"


def ident(labels: dict) -> str:
    parts = [f"{k}={labels[k]}" for k in ID_LABELS if labels.get(k) and k != "namespace"]
    ns = labels.get("namespace")
    if ns and not parts:
        return f"namespace {ns}"
    return (f"{ns}: " if ns else "") + (", ".join(parts[:4]) or "(cluster-wide)")


_TPL_LABEL = re.compile(r"\{\{\s*\$labels\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_TPL_VALUE = re.compile(r"\{\{\s*(?:printf\s+\"[^\"]*\"\s+)?\$value[^}]*\}\}")


def render(text: str, labels: dict, value=None) -> str:
    """Best-effort fill of {{ $labels.x }} / {{ $value }} when a rule template wasn't rendered."""
    text = _TPL_LABEL.sub(lambda m: str(labels.get(m.group(1), "?")), text or "")
    return _TPL_VALUE.sub(fmt_value(value) if value is not None else "?", text)


def summary_of(alert: dict) -> str:
    ann = alert["annotations"]
    text = ann.get("summary") or ann.get("description") or ann.get("message") or ""
    return re.sub(r"\s+", " ", render(text, alert["labels"], alert.get("value"))).strip()


def rule_source(file: str) -> str:
    """'/etc/prometheus/rules/prometheus-k8s-rulefiles-0/openshift-monitoring-kube-state-metrics-rules-<uid>.yaml'
    -> 'openshift-monitoring-kube-state-metrics-rules' (PrometheusRule namespace + name)."""
    base = Path(file).name
    base = re.sub(r"\.ya?ml$", "", base)
    return re.sub(r"-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", "", base) or file


def duration_s(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------- reports

def _sev_counts(items: list[dict]) -> str:
    c: dict[str, int] = {}
    for a in items:
        c[a["severity"]] = c.get(a["severity"], 0) + 1
    return ", ".join(f"{k}={v}" for k, v in sorted(c.items(), key=lambda kv: SEVERITY_ORDER.get(kv[0], 6)))


def alerts_report(alerts: list[dict], idx: dict | None, *, severities: set[str] | None = None, namespace: str = "",
                  state: str = "firing", include_suppressed: bool = False, limit: int = 30) -> str:
    """severities: only these are reported (None = all); the rest are counted as ignored."""
    total_raw = len(alerts)
    watchdog = any(a["alertname"] == "Watchdog" and a["state"] == "firing" for a in alerts)
    sel = [a for a in alerts if a["alertname"] not in ALWAYS_ON]
    if state != "all":
        sel = [a for a in sel if a["state"] == state]
    if namespace:
        sel = [a for a in sel if a["labels"].get("namespace") == namespace]
    ignored: list[dict] = []
    if severities is not None:
        ignored = [a for a in sel if a["severity"] not in severities and not suppression(a, idx)]
        sel = [a for a in sel if a["severity"] in severities]
    suppressed = 0
    if not include_suppressed:
        kept = [a for a in sel if not suppression(a, idx)]
        suppressed = len(sel) - len(kept)
        sel = kept

    header = []
    if severities is not None:
        header.append(f"Focus: {', '.join(sorted(severities, key=lambda x: SEVERITY_ORDER.get(x, 6)))} only"
                      + (f" | ignored lower-severity: {_sev_counts(ignored)} (severity='all' to see them)" if ignored else ""))
    if idx is None:
        header.append("(silence status unknown: Alertmanager not readable, see note at the end)")
    if not sel:
        msg = f"No {state if state != 'all' else ''} alerts match".replace("  ", " ")
        msg += f" (namespace={namespace})" if namespace else ""
        msg += f"; {suppressed} silenced/inhibited hidden." if suppressed else "."
        if watchdog:
            msg += " Watchdog is firing, so the alerting pipeline itself is working."
        return "\n".join(header + [msg])

    groups: dict[str, list[dict]] = {}
    for a in sel:
        groups.setdefault(a["alertname"], []).append(a)
    ordered = sorted(groups.items(), key=lambda kv: (min(SEVERITY_ORDER.get(a["severity"], 6) for a in kv[1]),
                                                     -len(kv[1]), kv[0]))
    by_sev: dict[str, int] = {}
    for a in sel:
        by_sev[a["severity"]] = by_sev.get(a["severity"], 0) + 1
    out = header + [f"{len(sel)} alert instance(s) in {len(groups)} alert name(s): "
                    + ", ".join(f"{k}={v}" for k, v in sorted(by_sev.items(), key=lambda kv: SEVERITY_ORDER.get(kv[0], 6)))
                    + (f"  | {suppressed} silenced/inhibited hidden" if suppressed else "")]
    for name, items in ordered[:limit]:
        items.sort(key=lambda a: a.get("activeAt") or "")
        sev = sorted({a["severity"] for a in items}, key=lambda s: SEVERITY_ORDER.get(s, 6))
        states = {a["state"] for a in items}
        nss = sorted({a["labels"].get("namespace", "") for a in items} - {""})
        out.append(f"\n[{'/'.join(sev)}] {name}  x{len(items)}  since {age(items[0].get('activeAt'))}"
                   f"{'  (' + '/'.join(sorted(states)) + ')' if states != {'firing'} else ''}"
                   + (f"  namespaces: {', '.join(nss[:5])}{' +' + str(len(nss) - 5) if len(nss) > 5 else ''}" if nss else ""))
        if summary_of(items[0]):
            out.append(f"  {summary_of(items[0])[:220]}")
        for a in items[:3]:
            tag = suppression(a, idx)
            out.append(f"  - {ident(a['labels'])}{' value=' + fmt_value(a['value']) if a.get('value') else ''}"
                       f"{' [' + tag + ']' if tag else ''}")
        if len(items) > 3:
            out.append(f"  ... {len(items) - 3} more")
    if len(ordered) > limit:
        out.append(f"\n... {len(ordered) - limit} more alert names not shown (filter by severity or namespace).")
    if not watchdog and total_raw:
        out.append("\nNOTE: Watchdog is not firing - the alerting pipeline itself may be broken.")
    out.append("\nNext: diagnose_alert(cluster_name, alertname[, namespace]) for cause + fix.")
    return "\n".join(out)


def query_result_report(result: list[dict], limit: int = 15) -> str:
    if not result:
        return "(no series - the condition is not true right now)"
    rows = []
    for s in result:
        val = s.get("value", [None, None])[1] if "value" in s else (s.get("values") or [[None, None]])[-1][1]
        rows.append((s.get("metric", {}), val))
    rows.sort(key=lambda mv: -(float(mv[1]) if _isnum(mv[1]) else 0))
    out = [f"- {ident(m) if any(k in m for k in ID_LABELS) else _labels_str(m)} => {fmt_value(v)}" for m, v in rows[:limit]]
    if len(rows) > limit:
        out.append(f"... {len(rows) - limit} more series")
    return "\n".join(out)


def _isnum(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _labels_str(m: dict) -> str:
    return "{" + ", ".join(f"{k}={v}" for k, v in m.items() if k != "__name__")[:200] + "}" if m else "{}"


def silences_report(silences: list[dict], active_only: bool = True, limit: int = 40) -> str:
    items = [s for s in silences if not active_only or s.get("status", {}).get("state") == "active"]
    if not items:
        return "No active silences." if active_only else "No silences."
    items.sort(key=lambda s: s.get("endsAt", ""))
    out = [f"{len(items)} {'active ' if active_only else ''}silence(s):"]
    for s in items[:limit]:
        m = ", ".join(f"{x['name']}{'=' if x.get('isEqual', True) else '!='}{'~' if x.get('isRegex') else ''}{x['value']}"
                      for x in s.get("matchers", []))
        out.append(f"- [{s.get('status', {}).get('state')}] {m}\n    by {s.get('createdBy', '?')}, "
                   f"ends {s.get('endsAt', '?')[:16].replace('T', ' ')} UTC: {(s.get('comment') or '').strip()[:150]}")
    return "\n".join(out)


def targets_from_labels(labels: dict) -> list[tuple[str, str, str]]:
    """(kind, namespace, name) Kubernetes objects an alert points at, most specific first."""
    ns = labels.get("namespace", "")
    t = []
    if labels.get("pod") and ns:
        t.append(("pod", ns, labels["pod"]))
    for k in ("deployment", "statefulset", "daemonset"):
        if labels.get(k) and ns:
            t.append((k, ns, labels[k]))
    if labels.get("job_name") and ns:
        t.append(("job", ns, labels["job_name"]))
    if labels.get("horizontalpodautoscaler") and ns:
        t.append(("hpa", ns, labels["horizontalpodautoscaler"]))
    if labels.get("persistentvolumeclaim") and ns:
        t.append(("pvc", ns, labels["persistentvolumeclaim"]))
    node = labels.get("node") or (labels.get("instance") if labels.get("job") == "node-exporter" else "")
    if node:
        t.append(("node", "", node.split(":")[0]))
    if labels.get("alertname", "").startswith("ClusterOperator") and labels.get("name"):
        t.append(("clusteroperator", "", labels["name"]))
    return t


def noise_report(minutes: list[dict], refires: list[dict], hours: int, limit: int = 20,
                 severities: set[str] | None = None) -> str:
    window = hours * 60
    refire = {r["metric"].get("alertname"): float(r["value"][1]) for r in refires if _isnum(r["value"][1])}
    rows = []
    for r in minutes:
        m = r["metric"]
        if m.get("alertname") in ALWAYS_ON:
            continue
        if severities is not None and str(m.get("severity", "none")).lower() not in severities:
            continue
        rows.append((m.get("alertname"), m.get("severity", "none"), float(r["value"][1]) if _isnum(r["value"][1]) else 0.0))
    if not rows:
        scope = f"{'/'.join(sorted(severities, key=lambda x: SEVERITY_ORDER.get(x, 6)))} " if severities else ""
        return f"No {scope}alerts fired in the last {hours}h."
    rows.sort(key=lambda x: -x[2])
    out = [f"Alerts by total firing time, last {hours}h (minutes summed over all instances):"]
    for name, sev, mins in rows[:limit]:
        rf = refire.get(name, 0)
        tag = []
        if mins >= window * 0.9:
            tag.append("ALWAYS FIRING - fix it, tune it, or silence with an owner")
        if rf >= 5:
            tag.append(f"FLAPPING ~{int(rf)} re-fires - raise `for:` or add hysteresis")
        out.append(f"- [{sev}] {name}: {int(mins)} min, ~{int(rf)} (re)activations{'  <- ' + '; '.join(tag) if tag else ''}")
    out.append("Alerts that fire constantly without anyone acting are alert fatigue: they hide the ones that matter.")
    return "\n".join(out)


# --------------------------------------------------------------------------- playbooks

def load_playbooks(path: Path = PLAYBOOK_FILE) -> dict[str, dict]:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return {}


def playbook_text(alertname: str, books: dict[str, dict]) -> str:
    pb = books.get(alertname)
    if not pb:
        return ""
    out = []
    if pb.get("meaning"):
        out.append(f"Meaning: {pb['meaning'].strip()}")
    if pb.get("causes"):
        out.append("Common causes:\n" + "\n".join(f"  - {c}" for c in pb["causes"]))
    if pb.get("check"):
        out.append("Check:\n" + "\n".join(f"  - {c}" for c in pb["check"]))
    if pb.get("fix"):
        out.append("Fix:\n" + "\n".join(f"  - {c}" for c in pb["fix"]))
    if pb.get("runbook"):
        out.append(f"Team runbook: {pb['runbook']} (get_runbook)")
    return "\n".join(out)


def firing_summary(alerts: list[dict], idx: dict | None = None, top: int = 6,
                   severities: set[str] | None = None) -> str:
    firing = [a for a in alerts if a["state"] == "firing" and a["alertname"] not in ALWAYS_ON
              and not suppression(a, idx)]
    watchdog = any(a["alertname"] == "Watchdog" for a in alerts)
    ignored = [a for a in firing if severities is not None and a["severity"] not in severities]
    if severities is not None:
        firing = [a for a in firing if a["severity"] in severities]
    ign = f" | ignored lower-severity: {_sev_counts(ignored)}" if ignored else ""
    if not firing:
        return (f"Alerts: no {'/'.join(sorted(severities, key=lambda x: SEVERITY_ORDER.get(x, 6))) + ' ' if severities else ''}"
                f"alerts firing{ign}"
                + ("" if watchdog else " (but Watchdog is missing - alerting pipeline may be broken)"))
    by_sev: dict[str, dict[str, int]] = {}
    for a in firing:
        by_sev.setdefault(a["severity"], {}).setdefault(a["alertname"], 0)
        by_sev[a["severity"]][a["alertname"]] += 1
    out = ["Alerts firing: " + ", ".join(f"{s}={sum(v.values())}" for s, v in
                                         sorted(by_sev.items(), key=lambda kv: SEVERITY_ORDER.get(kv[0], 6))) + ign]
    for sev in sorted(by_sev, key=lambda x: SEVERITY_ORDER.get(x, 6))[:2]:
        names = sorted(by_sev.get(sev, {}).items(), key=lambda kv: -kv[1])[:top]
        if names:
            out.append(f"  {sev}: " + ", ".join(f"{n}(x{c})" for n, c in names))
    return "\n".join(out)


# --------------------------------------------------------------------------- one-call resolution helpers

_ERR = re.compile(r"(?i)(error|exception|fatal|panic|caused by|oomkill|killed|refused|timed? ?out|denied|"
                  r"failed|cannot|unable|no such|not found|unauthori[sz]ed|forbidden|out of memory)")
_NOISE_IN_LINE = re.compile(r"0x[0-9a-f]+|\d+")


def error_lines(text: str, n: int = 4, width: int = 180) -> list[str]:
    """Last n distinct error-looking log lines (timestamps/numbers ignored when de-duplicating)."""
    seen, picked = set(), []
    for line in reversed((text or "").splitlines()):
        if not _ERR.search(line):
            continue
        key = _NOISE_IN_LINE.sub("#", line.strip())[:120]
        if key in seen:
            continue
        seen.add(key)
        picked.append(line.strip()[:width])
        if len(picked) >= n:
            break
    return list(reversed(picked))


_RS_POD = re.compile(r"^(?P<w>.+)-[a-z0-9]{6,10}-[a-z0-9]{5}$")   # deployment pod: name-<rs hash>-<pod hash>
_STS_POD = re.compile(r"^(?P<w>.+)-\d+$")                          # statefulset pod: name-0
_DS_POD = re.compile(r"^(?P<w>.+)-[a-z0-9]{5}$")                   # daemonset/job pod: name-<hash>


def workload_of_pod(pod: str) -> str:
    for rx in (_RS_POD, _STS_POD, _DS_POD):
        m = rx.match(pod)
        if m:
            return m.group("w")
    return pod


def issue_key(alert: dict) -> tuple:
    lb = alert["labels"]
    ns = lb.get("namespace", "")
    node = lb.get("node") or (lb.get("instance", "").split(":")[0] if lb.get("job") == "node-exporter" else "")
    if node and not lb.get("pod"):
        return ("node", "", node)
    if alert["alertname"].startswith("ClusterOperator") and lb.get("name"):
        return ("clusteroperator", "", lb["name"])
    if lb.get("pod") and ns:
        return ("workload", ns, workload_of_pod(lb["pod"]))
    for k in ("deployment", "statefulset", "daemonset", "job_name"):
        if lb.get(k) and ns:
            return ("workload", ns, lb[k])
    if lb.get("persistentvolumeclaim") and ns:
        return ("pvc", ns, lb["persistentvolumeclaim"])
    if lb.get("service") and ns:
        return ("service", ns, lb["service"])
    return ("alert", ns, alert["alertname"])


def bigger_quantity(q: str, factor: float = 1.5) -> str:
    """'512Mi' -> '768Mi', '2Gi' -> '3Gi', '10Gi' PVC -> '15Gi'."""
    from .analyzers import parse_quantity
    b = parse_quantity(q) * factor
    if not b:
        return "?"
    for unit, size in (("Gi", 2**30), ("Mi", 2**20)):
        if b >= size:
            v = b / size
            return f"{math.ceil(v)}{unit}"
    return str(int(b))


def playbook_fix(alertname: str, books: dict[str, dict], n: int = 2) -> list[str]:
    pb = books.get(alertname) or {}
    return (pb.get("fix") or [])[:n] or [f"check: {c}" for c in (pb.get("check") or [])[:n]]