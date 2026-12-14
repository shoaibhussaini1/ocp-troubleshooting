"""Safe, bounded summaries for workload configuration and authorization evidence."""

from __future__ import annotations

from typing import Any


def pod_template(workload: dict[str, Any]) -> dict[str, Any]:
    """Return a Pod spec from common workload shapes without returning arbitrary fields."""
    kind = str(workload.get("kind", "")).lower()
    spec = workload.get("spec", {})
    if kind == "cronjob":
        spec = spec.get("jobTemplate", {}).get("spec", {})
    return spec.get("template", {}).get("spec", {}) or (spec if kind == "pod" else {})


def references(workload: dict[str, Any]) -> dict[str, Any]:
    """Extract names and key names only; never copy environment values or Secret data."""
    spec = pod_template(workload)
    configs: dict[str, set[str]] = {}
    optional_config_keys: dict[str, set[str]] = {}
    required_config_names: set[str] = set()
    secrets: set[str] = set()
    def config(name: str, key: str = "", optional: bool = False) -> None:
        if name:
            configs.setdefault(str(name), set())
            if key:
                target = optional_config_keys if optional else configs
                target.setdefault(str(name), set()).add(str(key))
            if not optional:
                required_config_names.add(str(name))
    def secret(name: str) -> None:
        if name:
            secrets.add(str(name))
    def env_refs(containers: list[dict[str, Any]]) -> None:
        for container in containers or []:
            for env in container.get("env", []) or []:
                src = env.get("valueFrom", {})
                if src.get("configMapKeyRef"):
                    ref = src["configMapKeyRef"]
                    config(ref.get("name", ""), ref.get("key", ""), bool(ref.get("optional", False)))
                if src.get("secretKeyRef"):
                    secret(src["secretKeyRef"].get("name", ""))
            for env_from in container.get("envFrom", []) or []:
                src = env_from.get("configMapRef")
                if src:
                    config(src.get("name", ""), optional=bool(src.get("optional", False)))
                src = env_from.get("secretRef")
                if src:
                    secret(src.get("name", ""))
    env_refs(spec.get("initContainers", []))
    env_refs(spec.get("containers", []))
    env_refs(spec.get("ephemeralContainers", []))
    for volume in spec.get("volumes", []) or []:
        if volume.get("configMap"):
            ref = volume["configMap"]
            config(ref.get("name", ""), optional=bool(ref.get("optional", False)))
        if volume.get("secret"):
            secret(volume["secret"].get("secretName", ""))
        projected = volume.get("projected", {})
        for source in projected.get("sources", []) or []:
            if source.get("configMap"):
                ref = source["configMap"]
                config(ref.get("name", ""), optional=bool(ref.get("optional", False)))
            if source.get("secret"):
                secret(source["secret"].get("name", ""))
    image_pulls = sorted({str(x.get("name")) for x in spec.get("imagePullSecrets", []) or [] if x.get("name")})
    return {"configmaps": {k: sorted(v) for k, v in sorted(configs.items())},
            "optional_configmap_keys": {k: sorted(v) for k, v in sorted(optional_config_keys.items())},
            "optional_configmaps": sorted(set(configs) - required_config_names),
            "secrets": sorted(secrets), "image_pull_secrets": image_pulls,
            "service_account": str(spec.get("serviceAccountName") or "default")}


def configmap_summary(obj: dict[str, Any], referenced_keys: list[str],
                      optional_keys: list[str] | None = None) -> str:
    """Render ConfigMap identity and key names only, never data values."""
    meta = obj.get("metadata", {})
    available = sorted(set((obj.get("data") or {}).keys()) | set((obj.get("binaryData") or {}).keys()))
    optional_keys = optional_keys or []
    required = set(referenced_keys) - set(optional_keys)
    optional = set(optional_keys) - required
    if required or optional:
        keys = f"; referenced keys present={sorted((required | optional) & set(available))}"
        missing_required = sorted(required - set(available))
        missing_optional = sorted(optional - set(available))
        if missing_required:
            keys += f"; referenced keys missing={missing_required}"
        if missing_optional:
            keys += f"; optional referenced keys missing={missing_optional}"
    else:
        missing = []
        keys = f"; key names={available}"
    return (f"ConfigMap {meta.get('namespace', '?')}/{meta.get('name', '?')}: exists"
            f"; uid={meta.get('uid', 'unknown')}{keys}")


def binding_subjects(binding: dict[str, Any]) -> list[dict[str, str]]:
    return [{"kind": str(s.get("kind", "")), "name": str(s.get("name", "")),
             "namespace": str(s.get("namespace", ""))} for s in binding.get("subjects", []) or []]


def binding_matches(binding: dict[str, Any], namespace: str, service_account: str) -> bool:
    return any(s["kind"].lower() == "serviceaccount" and s["name"] == service_account
               and s["namespace"] == namespace for s in binding_subjects(binding))


def role_rules_summary(role: dict[str, Any]) -> list[str]:
    """Summarize permissions as API groups/resources/verbs, omitting arbitrary rule fields."""
    out = []
    for rule in role.get("rules", []) or []:
        groups = rule.get("apiGroups", []) or [""]
        resources = rule.get("resources", []) or (["non-resource URLs"] if rule.get("nonResourceURLs") else [])
        verbs = rule.get("verbs", []) or []
        out.append(f"groups={','.join(map(str, groups))}; resources={','.join(map(str, resources))}; "
                   f"verbs={','.join(map(str, verbs))}")
    return out


def istio_summary(kind: str, obj: dict[str, Any]) -> list[str]:
    """Extract a conservative set of routing and security fields from Istio CRs."""
    meta, spec = obj.get("metadata", {}), obj.get("spec", {})
    name = f"{meta.get('namespace', '?')}/{meta.get('name', '?')}"
    k = kind.lower()
    if "virtualservice" in k:
        hosts = spec.get("hosts", []) or []
        destinations = []
        for route in (spec.get("http", []) or []) + (spec.get("tcp", []) or []) + (spec.get("tls", []) or []):
            for dest in route.get("route", []) or []:
                d = dest.get("destination", {})
                destinations.append("/".join(str(d.get(x, "")) for x in ("host", "subset", "port") if d.get(x)))
        return [f"VirtualService {name}: hosts={hosts}; destinations={destinations}; "
                f"gateways={spec.get('gateways', []) or ['mesh']} "]
    if "destinationrule" in k:
        subsets = [str(s.get("name", "")) for s in spec.get("subsets", []) or []]
        return [f"DestinationRule {name}: host={spec.get('host', '?')}; subsets={subsets}; "
                f"trafficPolicy TLS mode={spec.get('trafficPolicy', {}).get('tls', {}).get('mode', 'unspecified')}"]
    if "gateway" in k:
        servers = spec.get("servers", []) or []
        return [f"Gateway {name}: " + "; ".join(
            f"hosts={s.get('hosts', [])}; port={s.get('port', {}).get('number', '?')}/"
            f"{s.get('port', {}).get('protocol', '?')}; TLS mode={s.get('tls', {}).get('mode', 'none')}"
            for s in servers)]
    if "peerauthentication" in k:
        return [f"PeerAuthentication {name}: selector={spec.get('selector', {}).get('matchLabels', {})}; "
                f"mTLS mode={spec.get('mtls', {}).get('mode', 'UNSET')}"]
    if "authorizationpolicy" in k or "authorizationpolicies" in k:
        rule_details = []
        for rule in (spec.get("rules", []) or [])[:20]:
            sources = []
            for source in rule.get("from", []) or []:
                src = source.get("source", {})
                sources.append({key: src[key] for key in ("principals", "namespaces", "requestPrincipals")
                               if key in src})
            operations = []
            for operation in rule.get("to", []) or []:
                op = operation.get("operation", {})
                operations.append({key: op[key] for key in ("hosts", "methods", "paths", "ports") if key in op})
            rule_details.append({"sources": sources, "operations": operations,
                                 "conditions": len(rule.get("when", []) or [])})
        return [f"AuthorizationPolicy {name}: action={spec.get('action', 'ALLOW')}; "
                f"selector={spec.get('selector', {}).get('matchLabels', {})}; rules={len(spec.get('rules', []) or [])}; "
                f"targetRefs={len(spec.get('targetRefs', []) or [])}; rule summary={rule_details}"]
    if "serviceentry" in k or "serviceentries" in k:
        return [f"ServiceEntry {name}: hosts={spec.get('hosts', [])}; resolution={spec.get('resolution', 'NONE')}; "
                f"ports={[p.get('number') for p in spec.get('ports', []) or []]}"]
    if "sidecar" in k:
        return [f"Sidecar {name}: workloadSelector={spec.get('workloadSelector', {}).get('labels', {})}; "
                f"egress rules={len(spec.get('egress', []) or [])}"]
    return [f"{kind} {name}: metadata/spec available; no specialized summary"]
