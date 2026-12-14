#!/usr/bin/env python3
"""Log in to a cluster into the per-tier kubeconfig the MCP servers use.

  python scripts/ocp_login.py dev-qa            # username/password prompt from oc
  python scripts/ocp_login.py prod --web        # SSO in the browser (oc 4.15+)
  python scripts/ocp_login.py prod --token      # paste the token from "Copy login command" (hidden input)
  python scripts/ocp_login.py all               # every cluster, one after another
  python scripts/ocp_login.py --status          # who am I on each cluster?

Your normal ~/.kube/config is NOT touched. Tokens stay on your laptop:
  ~/.kube/ocp-mcp/nonprod.kubeconfig  (dev-qa)
  ~/.kube/ocp-mcp/prod.kubeconfig     (uat-preprod, prod, dr)
Contexts are renamed to the short cluster names (dev-qa, prod, ...), which is what the AI uses.
"""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ocp_troubleshooter.config import Cluster, load_config  # noqa: E402


def oc_bin() -> str:
    oc = os.environ.get("OCP_MCP_OC_BIN") or shutil.which("oc")
    if not oc:
        sys.exit("oc not found on PATH. Download it from the OpenShift console (? -> Command line tools).")
    return oc


def run(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run([oc_bin(), *args], text=True, **kw)


def whoami(c: Cluster) -> str:
    if not c.kubeconfig.exists():
        return "not logged in"
    p = run(["whoami", "--kubeconfig", str(c.kubeconfig), "--context", c.name, "--request-timeout=10s"],
            capture_output=True)
    return p.stdout.strip() if p.returncode == 0 else "not logged in / token expired"


def login(c: Cluster, web: bool, token: bool) -> bool:
    kc = c.kubeconfig
    kc.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(kc.parent, 0o700)
    cmd = ["login", f"--server={c.api}", f"--kubeconfig={kc}"]
    if c.ca_file:
        cmd.append(f"--certificate-authority={os.path.expanduser(c.ca_file)}")
    if token:
        tok = getpass.getpass(f"Token for {c.name} (console -> your name -> Copy login command): ").strip()
        cmd.append(f"--token={tok}")
    elif web or c.web_login:
        cmd.append("--web")
    print(f"\n==> {c.name} ({c.api})")
    if run(cmd).returncode != 0:
        print(f"login to {c.name} failed")
        return False
    ctx = run(["config", "current-context", f"--kubeconfig={kc}"], capture_output=True).stdout.strip()
    if ctx and ctx != c.name:
        run(["config", "delete-context", c.name, f"--kubeconfig={kc}"], capture_output=True)
        if run(["config", "rename-context", ctx, c.name, f"--kubeconfig={kc}"], capture_output=True).returncode != 0:
            print(f"could not rename context {ctx} -> {c.name}")
            return False
    if os.name != "nt":
        os.chmod(kc, 0o600)
    print(f"ok: {c.name} as {whoami(c)}  (kubeconfig {kc}, context {c.name})")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cluster", nargs="?", help="cluster name from config/clusters.yaml, or 'all'")
    ap.add_argument("--web", action="store_true", help="browser SSO login (oc login --web)")
    ap.add_argument("--token", action="store_true", help="paste an API token (hidden prompt)")
    ap.add_argument("--status", action="store_true", help="show login state for every cluster")
    a = ap.parse_args()
    cfg = load_config()

    if a.status or not a.cluster:
        for c in cfg.clusters.values():
            print(f"{c.name:<14} {c.tier:<8} {whoami(c)}")
        return 0
    targets = list(cfg.clusters.values()) if a.cluster == "all" else [cfg.get(a.cluster)]
    ok = all([login(c, a.web, a.token) for c in targets])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())