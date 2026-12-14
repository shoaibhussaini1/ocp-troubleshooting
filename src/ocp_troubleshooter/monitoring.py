"""Read-only client for the cluster's alerting APIs (Thanos Querier + Alertmanager routes).

Auth is the user's own OpenShift token (`oc whoami -t`), fetched here and used only as an HTTP
header. It is never returned to the model, never logged, and only sent to the cluster's own routes.
Only HTTP GET on /api/... paths is possible from this module: no silences can be created.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import Cluster
from .oc import OcError, OcRunner

_ALLOWED_PATHS = ("/api/v1/rules", "/api/v1/alerts", "/api/v1/query", "/api/v1/query_range",
                  "/api/v2/alerts", "/api/v2/silences")
MAX_PROMQL_LEN = 2000


class MonitoringError(OcError):
    """Raised with a message already written for the human / model."""


class MonitoringClient:
    _tokens: dict[str, tuple[str, float]] = {}
    _lock = threading.Lock()

    def __init__(self, cluster: Cluster, runner: OcRunner, timeout: int = 30):
        self.c, self.runner, self.timeout = cluster, runner, timeout

    # ------------------------------------------------------------------ public API
    def alert_rules(self) -> list[dict]:
        """Alerting rules from Prometheus/Thanos Ruler with their active (pending/firing) alerts embedded."""
        data = self._get("thanos", "/api/v1/rules", {"type": "alert"})
        return data.get("data", {}).get("groups", [])

    def query(self, promql: str, timeout_s: int = 20) -> list[dict]:
        promql = promql.strip()
        if not promql or len(promql) > MAX_PROMQL_LEN:
            raise MonitoringError(f"PromQL must be 1..{MAX_PROMQL_LEN} characters")
        data = self._get("thanos", "/api/v1/query", {"query": promql, "timeout": f"{timeout_s}s"})
        return data.get("data", {}).get("result", [])

    def am_alerts(self) -> list[dict]:
        return self._get("alertmanager", "/api/v2/alerts",
                         {"active": "true", "silenced": "true", "inhibited": "true"})

    def am_silences(self) -> list[dict]:
        return self._get("alertmanager", "/api/v2/silences", {})

    # ------------------------------------------------------------------ internals
    def _token(self) -> str:
        with self._lock:
            tok, at = self._tokens.get(self.c.name, ("", 0.0))
            if tok and time.monotonic() - at < 300:
                return tok
        tok = self.runner.run(self.c, ["whoami", "-t"], timeout=10).strip()
        if not tok:
            raise MonitoringError(f"[{self.c.name}] no bearer token in your kubeconfig (certificate login?). "
                                  f"Log in with `python scripts/ocp_login.py {self.c.name}`.")
        with self._lock:
            self._tokens[self.c.name] = (tok, time.monotonic())
        return tok

    def _ssl(self) -> ssl.SSLContext:
        if self.c.monitoring_insecure_skip_tls_verify:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx
        return ssl.create_default_context(cafile=self.c.monitoring_ca_file or None)

    def _get(self, which: str, path: str, params: dict):
        if path not in _ALLOWED_PATHS:
            raise MonitoringError(f"Blocked monitoring path {path}")
        base = self.c.thanos if which == "thanos" else self.c.alertmanager
        if not base:
            raise MonitoringError(f"[{self.c.name}] set `console:` or `{which}_url:` for this cluster in config/clusters.yaml")
        url = base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        label = path + (f" query={params['query'][:300]}" if "query" in params else "")
        return self._fetch(which, url, label)

    def _fetch(self, which: str, url: str, path: str):  # separated so tests can replace the network
        req = urllib.request.Request(url, method="GET", headers={
            "Authorization": f"Bearer {self._token()}", "Accept": "application/json"})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl()) as resp:
                body = resp.read()
            self._audit(which, path, 200, started)
        except urllib.error.HTTPError as e:
            self._audit(which, path, e.code, started)
            raise MonitoringError(self._explain_http(which, e.code, e.read()[:300])) from None
        except urllib.error.URLError as e:
            self._audit(which, path, "neterr", started)
            reason = str(e.reason)
            if "CERTIFICATE_VERIFY_FAILED" in reason:
                raise MonitoringError(
                    f"[{self.c.name}] TLS: the {which} route certificate isn't trusted. Set "
                    f"`monitoring_ca_file:` for {self.c.name} in config/clusters.yaml (ingress CA).") from None
            raise MonitoringError(f"[{self.c.name}] cannot reach {which} ({url.split('?')[0]}): {reason}. "
                                  f"VPN? Proxy (add *.apps domain to NO_PROXY)? Or set `{which}_url:`.") from None
        except TimeoutError:
            raise MonitoringError(f"[{self.c.name}] {which} timed out; narrow the query.") from None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            raise MonitoringError(f"[{self.c.name}] {which} returned non-JSON (wrong URL? got a login page?)") from None

    def _explain_http(self, which: str, code: int, body: bytes) -> str:
        if code == 401:
            with self._lock:
                self._tokens.pop(self.c.name, None)
            return (f"[{self.c.name}] session expired. Ask the user to run: "
                    f"python scripts/ocp_login.py {self.c.name}")
        if code == 403:
            role = ("cluster role `cluster-monitoring-view`" if which == "thanos" else
                    "role `monitoring-alertmanager-view` in openshift-monitoring (OpenShift 4.16+)")
            return (f"[{self.c.name}] Forbidden on {which}: your user needs the {role}. "
                    f"Ask a cluster admin; meanwhile use the console's Observe -> Alerting page.")
        if code in (404, 503):
            return f"[{self.c.name}] {which} returned {code}: wrong route URL? Set `{which}_url:` in config/clusters.yaml."
        return f"[{self.c.name}] {which} HTTP {code}: {body.decode('utf-8', 'replace')}"

    def _audit(self, which: str, path: str, rc, started: float) -> None:
        # reuse the oc audit log format; never includes the token or query results
        self.runner._audit(self.c, [f"[http:{which}]", "GET", path], rc, started)