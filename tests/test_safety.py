"""The guard rails that make this safe to point at prod."""
import pytest

from ocp_troubleshooter.oc import UnsafeRequest, assert_read_only, redact, valid_kind, valid_name


@pytest.mark.parametrize("args", [
    ["delete", "pod", "x"], ["apply", "-f", "x.yaml"], ["patch", "deploy", "x"], ["scale", "deploy/x"],
    ["rollout", "restart", "deploy/x"], ["exec", "x", "--", "sh"], ["rsh", "x"], ["edit", "cm", "x"],
    ["adm", "drain", "node1"], ["adm", "cordon", "node1"], ["adm", "policy", "add-role-to-user"],
    ["create", "secret"], ["label", "pod", "x", "a=b"], ["annotate", "pod", "x", "a=b"], ["debug", "node/x"],
    ["login"], ["logout"], ["project", "x"], ["new-app", "x"], ["start-build", "x"], ["cp", "a", "b"],
    [],
])
def test_only_read_verbs(args):
    with pytest.raises(UnsafeRequest):
        assert_read_only(args)


@pytest.mark.parametrize("args", [
    ["get", "secret", "x"], ["get", "secrets"], ["get", "Secret.v1."], ["describe", "secret/db"],
    ["get", "pods,secrets"], ["get", "oauthaccesstokens"], ["get", "useroauthaccesstokens"],
])
def test_secrets_never_readable(args):
    with pytest.raises(UnsafeRequest):
        assert_read_only(args)


@pytest.mark.parametrize("args", [
    ["get", "pods", "-A"], ["describe", "node", "worker-1"], ["logs", "api-1", "--previous"],
    ["adm", "top", "nodes"], ["whoami"], ["get", "pods", "-l", "app=secret-rotator"],
])
def test_reads_allowed(args):
    assert_read_only(args)


@pytest.mark.parametrize("bad", ["--all", "-A", "a;rm -rf /", "$(id)", "Pod", "x" * 300, "", "../etc"])
def test_names_validated(bad):
    with pytest.raises(UnsafeRequest):
        valid_name(bad)


def test_describe_secret_blocked():
    with pytest.raises(UnsafeRequest):
        valid_kind("secrets")


@pytest.mark.parametrize("text,leak", [
    ("password=hunter22", "hunter22"),
    ('"DB_PASSWORD": "s3cr3tvalue"', "s3cr3tvalue"),
    ("api_key: abcd1234efgh", "abcd1234efgh"),
    ("Authorization: Bearer abc.def.ghijklmnopqrstu", "abc.def.ghijklmnopqrstu"),
    ("jdbc://user:pa55word@db:5432", "pa55word"),
    ("token sha256~AbCdEfGhIjKlMnOpQrStUvWxYz012345", "sha256~AbCdEfGhIjKlMnOpQrStUvWxYz012345"),
    ("aws AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----", "MIIEow"),
    ("GITLAB glpat-ABCDEFGHIJKLMNOPQRST", "glpat-ABCDEFGHIJKLMNOPQRST"),
])
def test_redaction(text, leak):
    assert leak not in redact(text)


@pytest.mark.parametrize("text", [
    "DB_PASSWORD:  <set to the key 'password' in secret 'db'>  Optional: false",
    "secretName: tls-cert",
    "tokenRef: my-token",
    "level=ERROR msg=connection refused",
])
def test_redaction_keeps_useful_text(text):
    assert redact(text) == text


def test_monitoring_client_only_reads_allowlisted_paths():
    from ocp_troubleshooter.config import Cluster, Settings
    from ocp_troubleshooter.monitoring import MonitoringClient, MonitoringError
    from ocp_troubleshooter.oc import OcRunner
    m = MonitoringClient(Cluster(name="x", api="https://api.x.y:6443", tier="prod"), OcRunner(Settings(audit_log="")))
    for path in ("/api/v2/silences/abc", "/api/v1/admin/tsdb/delete_series", "/-/reload", "/api/v2/silence"):
        with pytest.raises(MonitoringError):
            m._get("alertmanager", path, {})