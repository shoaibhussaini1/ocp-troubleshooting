"""Loads config/clusters.yaml and works out per-user paths."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
VALID_TIERS = ("nonprod", "prod")


def clusters_file() -> Path:
    return Path(os.environ.get("OCP_MCP_CLUSTERS_FILE", REPO_ROOT / "config" / "clusters.yaml"))


def kubeconfig_dir() -> Path:
    return Path(os.environ.get("OCP_MCP_KUBECONFIG_DIR", Path.home() / ".kube" / "ocp-mcp")).expanduser()


def tier_kubeconfig(tier: str) -> Path:
    return kubeconfig_dir() / f"{tier}.kubeconfig"


@dataclass(frozen=True)
class Cluster:
    name: str
    api: str
    tier: str
    description: str = ""
    console: str = ""
    ca_file: str = ""
    web_login: bool = False
    thanos_url: str = ""          # monitoring API overrides; derived from the console URL when empty
    alertmanager_url: str = ""
    monitoring_ca_file: str = ""  # CA for the *.apps ingress certificate, if not in the system trust store
    monitoring_insecure_skip_tls_verify: bool = False

    @property
    def apps_domain(self) -> str:
        """console-openshift-console.apps.X -> apps.X (also works from the api.X URL)."""
        from urllib.parse import urlparse
        if self.console:
            host = urlparse(self.console).hostname or ""
            if ".apps." in host or host.startswith("console-openshift-console."):
                return host.split(".", 1)[1]
        host = urlparse(self.api).hostname or ""
        return "apps." + host.split(".", 1)[1] if host.startswith("api.") else ""

    @property
    def thanos(self) -> str:
        return (self.thanos_url or (f"https://thanos-querier-openshift-monitoring.{self.apps_domain}"
                                    if self.apps_domain else "")).rstrip("/")

    @property
    def alertmanager(self) -> str:
        return (self.alertmanager_url or (f"https://alertmanager-main-openshift-monitoring.{self.apps_domain}"
                                          if self.apps_domain else "")).rstrip("/")

    @property
    def kubeconfig(self) -> Path:
        return tier_kubeconfig(self.tier)

    @property
    def access(self) -> str:
        return "admin (writes via openshift-nonprod)" if self.tier == "nonprod" else "read-only"


@dataclass
class Settings:
    max_output_chars: int = 12000
    default_log_tail: int = 150
    oc_timeout_seconds: int = 45
    audit_log: str = "~/.ocp-mcp/audit.log"
    # Alert severities the tools concentrate on; everything else is counted as "ignored", not shown.
    # OpenShift built-in alerts commonly use warning; keep them visible by default.
    alert_severities: list = field(default_factory=lambda: ["critical", "high", "warning"])


@dataclass
class Config:
    clusters: dict[str, Cluster] = field(default_factory=dict)
    settings: Settings = field(default_factory=Settings)

    def get(self, name: str) -> Cluster:
        if name not in self.clusters:
            known = ", ".join(sorted(self.clusters)) or "(none configured)"
            raise ValueError(f"Unknown cluster '{name}'. Known clusters: {known}")
        return self.clusters[name]


def load_config(path: Path | None = None) -> Config:
    path = path or clusters_file()
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    clusters: dict[str, Cluster] = {}
    for name, c in (raw.get("clusters") or {}).items():
        tier = str(c.get("tier", "prod"))
        if tier not in VALID_TIERS:
            raise ValueError(f"cluster '{name}': tier must be one of {VALID_TIERS}, got '{tier}'")
        if not c.get("api"):
            raise ValueError(f"cluster '{name}': 'api' is required")
        clusters[name] = Cluster(
            name=name,
            api=str(c["api"]),
            tier=tier,
            description=str(c.get("description", "")),
            console=str(c.get("console", "")),
            ca_file=str(c.get("ca_file", "")),
            web_login=bool(c.get("web_login", False)),
            thanos_url=str(c.get("thanos_url", "")),
            alertmanager_url=str(c.get("alertmanager_url", "")),
            monitoring_ca_file=str(c.get("monitoring_ca_file", "")),
            monitoring_insecure_skip_tls_verify=bool(c.get("monitoring_insecure_skip_tls_verify", False)),
        )
    s = raw.get("settings") or {}
    settings = Settings(**{k: v for k, v in s.items() if k in Settings.__dataclass_fields__})
    return Config(clusters=clusters, settings=settings)
