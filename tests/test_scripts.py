"""setup.py config generation and ocp_login.py context handling."""
import json
import sys

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import ocp_login  # noqa: E402
import setup  # noqa: E402


def test_server_defs_and_render(fake_env):
    defs = setup.server_defs(ROOT / ".venv/bin/python", ["/usr/bin/npx", "-y", "kubernetes-mcp-server@latest"],
                             {"nonprod", "prod"})
    assert set(defs) == {"ocp-troubleshooter", "openshift-nonprod", "openshift-prod-readonly"}
    prod = defs["openshift-prod-readonly"]["args"]
    assert "--read-only" in prod and prod[prod.index("--kubeconfig") + 1].endswith("prod.kubeconfig")
    nonprod = defs["openshift-nonprod"]["args"]
    assert nonprod[nonprod.index("--kubeconfig") + 1].endswith("nonprod.kubeconfig")
    assert "--read-only" not in nonprod
    top, servers = setup.render("vscode", defs)
    assert top == "servers" and servers["ocp-troubleshooter"]["type"] == "stdio"
    assert setup.render("devin", defs)[0] == "mcpServers"


def test_merge_keeps_other_servers(tmp_path):
    p = tmp_path / "mcp.json"
    p.write_text(json.dumps({"servers": {"github": {"url": "x"}, "ocp-troubleshooter": {"old": 1}}, "inputs": []}))
    setup.merge_write(p, "servers", {"ocp-troubleshooter": {"command": "py"}}, dry=False)
    data = json.loads(p.read_text())
    assert data["servers"]["github"] == {"url": "x"} and data["inputs"] == []
    assert data["servers"]["ocp-troubleshooter"] == {"command": "py"}
    assert (tmp_path / "mcp.json.bak").exists()


def test_merge_refuses_to_clobber_jsonc(tmp_path):
    p = tmp_path / "mcp.json"
    p.write_text('{ // my comment\n "servers": {} }')
    setup.merge_write(p, "servers", {"ocp-troubleshooter": {}}, dry=False)
    assert p.read_text().startswith("{ // my comment")
    assert (tmp_path / "mcp.ocp-mcp.json").exists()


def test_login_renames_context(fake_env, monkeypatch):
    rules = [
        {"match": ["login", "--server=https://api.dev-qa:6443"], "stdout": "Login successful.\n"},
        {"match": ["config current-context"], "stdout": "default/api-dev-qa:6443/shoaib\n"},
        {"match": ["config delete-context dev-qa"], "rc": 1},
        {"match": ["config rename-context default/api-dev-qa:6443/shoaib dev-qa"], "rc": 0},
        {"match": ["whoami", "--context dev-qa"], "stdout": "shoaib\n"},
    ]
    (fake_env["tmp"] / "rules.json").write_text(json.dumps(rules))
    cfg = ocp_login.load_config()
    assert ocp_login.login(cfg.get("dev-qa"), web=True, token=False)
    calls = fake_env["calls"]()
    assert "--web" in calls[0] and any(a.startswith("--kubeconfig=") and a.endswith("nonprod.kubeconfig") for a in calls[0])
    assert ["config", "rename-context", "default/api-dev-qa:6443/shoaib", "dev-qa"] == calls[3][:4]



def test_alerts_profile_setup_has_one_server(fake_env):
    defs = setup.server_defs(ROOT / ".venv/bin/python", ["/usr/bin/npx", "-y", "kubernetes-mcp-server@latest"],
                             {"nonprod", "prod"}, profile="alerts")
    assert set(defs) == {"ocp-troubleshooter"}
    assert defs["ocp-troubleshooter"]["env"]["OCP_MCP_PROFILE"] == "alerts"