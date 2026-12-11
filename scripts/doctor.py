#!/usr/bin/env python3
"""Check that everything a teammate needs is in place. Run after setup and whenever something is odd."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

OK, WARN, FAIL = "  [ok]  ", "  [warn]", "  [FAIL]"
problems = 0


def check(cond: bool, good: str, bad: str, fatal: bool = True) -> None:
    global problems
    if cond:
        if good:
            print(OK, good)
    else:
        print(FAIL if fatal else WARN, bad)
        problems += fatal


def main() -> int:
    from setup import venv_python, workspace_paths, user_paths  # type: ignore

    print("Python / MCP SDK")
    py = venv_python()
    check(py.exists(), f"venv python: {py}", "no .venv - run: python scripts/setup.py")
    if py.exists():
        p = subprocess.run([str(py), "-c", "import mcp, importlib.metadata as m; print(m.version('mcp'))"],
                           capture_output=True, text=True)
        check(p.returncode == 0, f"mcp SDK {p.stdout.strip()}", f"mcp not importable in .venv: {p.stderr.strip()[-200:]}")

    print("CLI tools")
    oc = shutil.which("oc")
    check(bool(oc), f"oc: {oc}", "oc not on PATH")
    if oc:
        v = subprocess.run([oc, "version", "--client"], capture_output=True, text=True).stdout.splitlines()
        print("        ", v[0] if v else "")
    k8s = shutil.which("kubernetes-mcp-server") or (ROOT / "bin" / "kubernetes-mcp-server").exists() or shutil.which("npx")
    check(bool(k8s), "kubernetes-mcp-server binary or npx available",
          "neither kubernetes-mcp-server nor npx found (generic OpenShift tools disabled)", fatal=False)

    print("Clusters and logins")
    from ocp_troubleshooter.config import load_config
    from ocp_login import whoami  # type: ignore
    cfg = load_config()
    check(bool(cfg.clusters), f"{len(cfg.clusters)} clusters in config/clusters.yaml", "no clusters configured")
    logged_in = []
    for c in cfg.clusters.values():
        who = whoami(c) if oc else "oc missing"
        ok = "not logged in" not in who and who != "oc missing"
        check(ok, f"{c.name}: logged in as {who}",
              f"{c.name}: {who} -> python scripts/ocp_login.py {c.name}", fatal=False)
        if ok:
            logged_in.append(c)

    print("Alerting APIs (Thanos Querier / Alertmanager)")
    from ocp_troubleshooter.monitoring import MonitoringClient, MonitoringError
    from ocp_troubleshooter.oc import OcRunner
    runner = OcRunner(cfg.settings)
    for c in logged_in:
        m = MonitoringClient(c, runner, timeout=15)
        for label, call in (("alerts/rules", m.alert_rules), ("silences", m.am_silences)):
            try:
                call()
                print(OK, f"{c.name}: {label} readable")
            except MonitoringError as e:
                print(WARN, f"{c.name}: {label}: {e}")

    print("Client configs")
    found = False
    for scope, paths in (("workspace", workspace_paths()), ("user", user_paths())):
        for client, path in paths.items():
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                section = data.get("servers") or data.get("mcpServers") or {}
                if "ocp-troubleshooter" in section:
                    found = True
                    print(OK, f"{client} ({scope}): {path}  -> {', '.join(k for k in section if 'ocp' in k or 'openshift' in k)}")
    check(found, "", "no client config contains ocp-troubleshooter - run: python scripts/setup.py")

    print("\nAll good." if not problems else f"\n{problems} problem(s) to fix.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())