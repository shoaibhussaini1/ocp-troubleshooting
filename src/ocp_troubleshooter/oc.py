"""The only place that talks to a cluster.

Safety rules enforced here (not in prompts, so the model cannot talk its way past them):
  * only read verbs (get / describe / logs / adm top / whoami / version) can run
  * Secrets and OAuth token objects can never be read
  * every user-supplied name is validated, and oc is run without a shell
  * output is redacted (tokens, passwords, keys) and trimmed before it reaches the model
  * every command is appended to an audit log
"""

from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .config import Cluster, Settings

# --------------------------------------------------------------------------- validation

READ_VERBS = {"get", "describe", "logs", "adm", "whoami", "version"}
ADM_READ_SUBCOMMANDS = {"top"}

DENIED_KINDS = {
    "secret", "secrets",
    "oauthaccesstoken", "oauthaccesstokens",
    "oauthauthorizetoken", "oauthauthorizetokens",
    "useroauthaccesstoken", "useroauthaccesstokens",
    "serviceaccounttoken", "token", "tokenrequest", "tokenrequests",
}

_DNS_NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")
_NAMESPACE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_KIND = re.compile(r"^[A-Za-z][A-Za-z0-9.-]{0,120}$")
_SELECTOR = re.compile(r"^[!A-Za-z0-9][A-Za-z0-9./_=,!() -]{0,500}$")


class UnsafeRequest(ValueError):
    """Raised when a request would break the read-only / no-secrets rules."""


class OcError(RuntimeError):
    """oc ran but failed; message is already written for a human (and the model)."""


def valid_name(value: str, what: str = "name") -> str:
    if not value or not _DNS_NAME.match(value):
        raise UnsafeRequest(f"Invalid {what} '{value}': must be a lowercase DNS-1123 name")
    return value


def valid_namespace(value: str) -> str:
    if not value or not _NAMESPACE.match(value):
        raise UnsafeRequest(f"Invalid namespace '{value}'")
    return value


def valid_kind(value: str) -> str:
    if not value or not _KIND.match(value):
        raise UnsafeRequest(f"Invalid resource kind '{value}'")
    if _base_kind(value) in DENIED_KINDS:
        raise UnsafeRequest(f"Reading '{value}' is blocked: secrets and tokens are never sent to the AI")
    return value


def valid_selector(value: str) -> str:
    if not value or not _SELECTOR.match(value):
        raise UnsafeRequest(f"Invalid label selector '{value}'")
    return value


def _base_kind(token: str) -> str:
    # "secret", "secrets", "Secret.v1.", "secrets/foo", "secret.core" -> "secret(s)"
    return token.split("/")[0].split(".")[0].strip().lower()


def assert_read_only(args: list[str]) -> None:
    if not args or args[0] not in READ_VERBS:
        raise UnsafeRequest(f"Blocked: '{args[0] if args else ''}' is not a read-only oc verb")
    if args[0] == "adm" and (len(args) < 2 or args[1] not in ADM_READ_SUBCOMMANDS):
        raise UnsafeRequest("Blocked: only 'oc adm top' is allowed")
    for a in args[1:]:
        if a.startswith("-"):
            continue
        for part in a.split(","):
            if _base_kind(part) in DENIED_KINDS:
                raise UnsafeRequest("Blocked: secrets and tokens are never sent to the AI")


# --------------------------------------------------------------------------- redaction

_SENSITIVE_KEY = re.compile(
    r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|"
    r"client[_-]?secret|credential|auth)"
)
_SAFE_KEY_SUFFIX = re.compile(r"(?i)(name|names|ref|refs|keyref|path|file|mount|count|enabled|type|ttl|url)$")
_KV = re.compile(r"""(?P<key>[A-Za-z0-9_.\-]{2,80})(?P<kq>["']?)(?P<sep>\s*[:=]\s*)(?P<q>["']?)(?P<val>[^\s"',;}{]{3,})""")

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "[REDACTED PRIVATE KEY]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9\-._~+/]{8,}=*"), r"\1 [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED JWT]"),
    (re.compile(r"\bsha256~[A-Za-z0-9_-]{20,}"), "[REDACTED OPENSHIFT TOKEN]"),
    (re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED AWS KEY]"),
    (re.compile(r"(?i)\b(glpat|ghp|gho|github_pat)[-_][A-Za-z0-9_-]{16,}"), "[REDACTED GIT TOKEN]"),
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1[REDACTED]@"),
]


def _redact_kv(m: re.Match[str]) -> str:
    key, val = m.group("key"), m.group("val")
    if not _SENSITIVE_KEY.search(key) or _SAFE_KEY_SUFFIX.search(key):
        return m.group(0)
    if val.startswith("<") or val.startswith("$") or val.lower() in {"true", "false", "null", "none"}:
        return m.group(0)  # e.g. "<set to the key 'password' in secret 'db'>" is harmless and useful
    return f"{key}{m.group('kq')}{m.group('sep')}{m.group('q')}[REDACTED]"


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return _KV.sub(_redact_kv, text)


def trim(text: str, limit: int, keep: str = "head") -> str:
    if len(text) <= limit:
        return text
    note = f"\n... [trimmed {len(text) - limit} chars to save tokens; narrow the query for more] ...\n"
    return note + text[-limit:] if keep == "tail" else text[:limit] + note


# --------------------------------------------------------------------------- runner

_LOGIN_HINTS = ("unauthorized", "must be logged in", "token has expired", "provide credentials",
                "the server has asked for the client to provide credentials")
_NETWORK_HINTS = ("no such host", "connection refused", "i/o timeout", "tls handshake timeout",
                  "dial tcp", "network is unreachable", "context deadline exceeded")


def oc_binary() -> str:
    explicit = os.environ.get("OCP_MCP_OC_BIN")
    if explicit:
        return explicit
    found = shutil.which("oc") or shutil.which("oc.exe")
    if not found:
        raise OcError("The 'oc' CLI was not found on PATH. Install it from your cluster console "
                      "(? icon -> Command line tools) and restart your editor.")
    return found


class OcRunner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.audit_path = Path(os.path.expanduser(settings.audit_log)) if settings.audit_log else None

    def run(self, cluster: Cluster, args: list[str], timeout: int | None = None) -> str:
        assert_read_only(args)
        if not cluster.kubeconfig.exists():
            raise OcError(self._login_hint(cluster, "no kubeconfig yet"))
        cmd = [oc_binary(), "--kubeconfig", str(cluster.kubeconfig), "--context", cluster.name,
               f"--request-timeout={min(timeout or self.settings.oc_timeout_seconds, 120)}s", *args]
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=(timeout or self.settings.oc_timeout_seconds) + 10,
                                  stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            self._audit(cluster, args, "timeout", started)
            raise OcError(f"[{cluster.name}] oc timed out. Are you on VPN? Try a narrower query.")
        self._audit(cluster, args, proc.returncode, started)
        if proc.returncode != 0:
            raise OcError(self._explain(cluster, proc.stderr or proc.stdout))
        return proc.stdout

    def json(self, cluster: Cluster, args: list[str]) -> dict:
        out = self.run(cluster, [*args, "-o", "json"])
        try:
            return json.loads(out)
        except json.JSONDecodeError as e:
            raise OcError(f"[{cluster.name}] could not parse oc JSON output: {e}") from e

    # ----------------------------------------------------------------- helpers
    def _explain(self, cluster: Cluster, stderr: str) -> str:
        low = stderr.lower()
        if (any(h in low for h in _LOGIN_HINTS) or "context was not found" in low
                or ("does not exist" in low and "context" in low)):
            return self._login_hint(cluster, "session expired or not logged in")
        if "forbidden" in low:
            return (f"[{cluster.name}] Forbidden - your OpenShift user does not have RBAC for this. "
                    f"Details: {redact(stderr.strip())[:600]}")
        if any(h in low for h in _NETWORK_HINTS):
            return f"[{cluster.name}] cannot reach {cluster.api} - check VPN/proxy. Details: {stderr.strip()[:300]}"
        if "notfound" in low.replace(" ", "") or "not found" in low:
            return f"[{cluster.name}] not found: {redact(stderr.strip())[:600]}"
        return f"[{cluster.name}] oc failed: {redact(stderr.strip())[:1200]}"

    @staticmethod
    def _login_hint(cluster: Cluster, why: str) -> str:
        return (f"[{cluster.name}] {why}. Ask the user to run in a terminal from the repo folder:\n"
                f"    python scripts/ocp_login.py {cluster.name}\n"
                f"then retry. (Do not try to log in yourself.)")

    def _audit(self, cluster: Cluster, args: list[str], rc, started: float) -> None:
        if not self.audit_path:
            return
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "user": getpass.getuser(),
                   "cluster": cluster.name, "tier": cluster.tier, "cmd": "oc " + " ".join(args),
                   "rc": rc, "ms": int((time.monotonic() - started) * 1000)}
            with self.audit_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass  # auditing must never break troubleshooting
