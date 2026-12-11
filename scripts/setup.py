#!/usr/bin/env python3
"""One-time setup on a teammate's laptop (Linux, macOS or Windows).

  python scripts/setup.py                      # alerts mode: 3 tools only, lowest tokens (default)
  python scripts/setup.py --profile full       # all troubleshooting tools + the two upstream OpenShift servers
  python scripts/setup.py --scope user         # register the servers globally, usable from any project
  python scripts/setup.py --clients devin      # only Devin
  python scripts/setup.py --dry-run            # show what would be written

What it does:
  1. creates .venv and installs requirements.txt (skip with --skip-install)
  2. finds `oc` and the upstream kubernetes-mcp-server (binary on PATH / ./bin, else npx)
  3. writes MCP client configs with ABSOLUTE paths for this machine (these files are gitignored)
Existing config files are merged: only our three server entries are replaced, a .bak is kept.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

IS_WIN = platform.system() == "Windows"
SERVER_TROUBLESHOOTER = "ocp-troubleshooter"
SERVER_NONPROD = "openshift-nonprod"
SERVER_PROD = "openshift-prod-readonly"
OUR_SERVERS = (SERVER_TROUBLESHOOTER, SERVER_NONPROD, SERVER_PROD)


def say(msg: str) -> None:
    print(msg, flush=True)


def venv_python() -> Path:
    return ROOT / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")


def ensure_venv(skip: bool, dry: bool) -> Path:
    py = venv_python()
    if skip:
        if py.exists():
            return py
        say(f"  --skip-install: using current interpreter {sys.executable}")
        return Path(sys.executable)
    if dry:
        say(f"  would create {ROOT / '.venv'} and pip install -r requirements.txt")
        return py
    if not py.exists():
        say("  creating .venv ...")
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    say("  installing requirements (uses your pip config / internal mirror) ...")
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=False)
    subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], check=True)
    return py


def find_k8s_mcp(mode: str, version: str) -> list[str] | None:
    exe = "kubernetes-mcp-server" + (".exe" if IS_WIN else "")
    if mode in ("auto", "binary"):
        local = ROOT / "bin" / exe
        if local.exists():
            return [str(local)]
        on_path = shutil.which("kubernetes-mcp-server")
        if on_path:
            return [on_path]
        if mode == "binary":
            say(f"  ! kubernetes-mcp-server binary not found (put it in {ROOT / 'bin'} or on PATH)")
            return None
    if mode in ("auto", "npx"):
        npx = shutil.which("npx")
        if npx:
            return [npx, "-y", f"kubernetes-mcp-server@{version}"]
        say("  ! npx not found and no kubernetes-mcp-server binary: skipping the generic OpenShift servers")
    return None


def server_defs(py: Path, k8s_cmd: list[str] | None, tiers: set[str], profile: str = "full") -> dict[str, dict]:
    from ocp_troubleshooter.config import tier_kubeconfig

    defs: dict[str, dict] = {
        SERVER_TROUBLESHOOTER: {
            "command": str(py),
            "args": ["-m", "ocp_troubleshooter"],
            "env": {"PYTHONPATH": str(ROOT / "src"),
                    "OCP_MCP_CLUSTERS_FILE": str(ROOT / "config" / "clusters.yaml"),
                    "OCP_MCP_PROFILE": profile},
        }
    }
    if k8s_cmd and profile == "full":
        if "nonprod" in tiers:
            defs[SERVER_NONPROD] = {"command": k8s_cmd[0], "args": [
                *k8s_cmd[1:], "--config", str(ROOT / "config" / "k8s-mcp-nonprod.toml"),
                "--kubeconfig", str(tier_kubeconfig("nonprod"))]}
        if "prod" in tiers:
            defs[SERVER_PROD] = {"command": k8s_cmd[0], "args": [
                *k8s_cmd[1:], "--config", str(ROOT / "config" / "k8s-mcp-prod.toml"),
                "--read-only",  # explicit, in case the TOML is ever edited
                "--kubeconfig", str(tier_kubeconfig("prod"))]}
    return defs


def user_paths() -> dict[str, Path]:
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    if IS_WIN:
        vscode = appdata / "Code" / "User" / "mcp.json"
        devin = appdata / "devin" / "mcp_config.json"
    elif platform.system() == "Darwin":
        vscode = home / "Library" / "Application Support" / "Code" / "User" / "mcp.json"
        devin = home / ".config" / "devin" / "mcp_config.json"
    else:
        vscode = home / ".config" / "Code" / "User" / "mcp.json"
        devin = home / ".config" / "devin" / "mcp_config.json"
    copilot = Path(os.environ.get("COPILOT_HOME", home / ".copilot")) / "mcp-config.json"
    return {"vscode": vscode, "devin": devin, "copilot-cli": copilot}


def workspace_paths() -> dict[str, Path]:
    return {"vscode": ROOT / ".vscode" / "mcp.json",
            "devin": ROOT / ".devin" / "mcp_config.local.json",
            "copilot-cli": ROOT / ".mcp.json"}


def render(client: str, defs: dict[str, dict]) -> tuple[str, dict]:
    if client == "vscode":
        return "servers", {k: {"type": "stdio", **v} for k, v in defs.items()}
    return "mcpServers", defs  # Devin and the portable Copilot format


def merge_write(path: Path, top_key: str, servers: dict, dry: bool) -> None:
    data: dict = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            alt = path.with_name(path.stem + ".ocp-mcp.json")
            say(f"  ! {path} has comments or invalid JSON; not touching it. Wrote {alt} - copy the entries over.")
            path = alt
            data = {}
    section = data.setdefault(top_key, {})
    for name in OUR_SERVERS:
        section.pop(name, None)
    section.update(servers)
    text = json.dumps(data, indent=2) + "\n"
    if dry:
        say(f"\n--- {path} ---\n{text}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not path.with_suffix(path.suffix + ".bak").exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    path.write_text(text, encoding="utf-8")
    say(f"  wrote {path}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clients", default="vscode,devin",
                    help="comma list of: vscode (Copilot in VS Code), devin (Devin Desktop/CLI), copilot-cli")
    ap.add_argument("--scope", choices=["workspace", "user"], default="workspace",
                    help="workspace = only when this repo is open; user = available in every project")
    ap.add_argument("--profile", choices=["alerts", "full"], default="alerts",
                    help="alerts = 3 alert tools only (fewest tokens per request); full = everything")
    ap.add_argument("--k8s-mcp", choices=["auto", "binary", "npx", "none"], default="auto")
    ap.add_argument("--k8s-mcp-version", default=os.environ.get("K8S_MCP_VERSION", "latest"),
                    help="pin this once the team has tested a version, e.g. 0.0.60")
    ap.add_argument("--skip-install", action="store_true", help="don't create .venv / pip install")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if sys.version_info < (3, 10):
        say("Python 3.10+ is required.")
        return 1
    clients = [c.strip() for c in a.clients.split(",") if c.strip()]
    bad = set(clients) - {"vscode", "devin", "copilot-cli"}
    if bad:
        say(f"Unknown client(s): {', '.join(sorted(bad))}")
        return 1

    say("1/4 Python environment")
    py = ensure_venv(a.skip_install, a.dry_run)

    say("2/4 Tools")
    oc = shutil.which("oc")
    say(f"  oc: {oc or 'NOT FOUND - install it from the OpenShift console (? -> Command line tools)'}")
    k8s = None if a.k8s_mcp == "none" or a.profile == "alerts" else find_k8s_mcp(a.k8s_mcp, a.k8s_mcp_version)
    say(f"  profile: {a.profile}")
    say(f"  kubernetes-mcp-server: {' '.join(k8s) if k8s else 'not used' + (' (alerts profile)' if a.profile == 'alerts' else '')}")

    say("3/4 Clusters")
    from ocp_troubleshooter.config import load_config
    cfg = load_config()
    for c in cfg.clusters.values():
        say(f"  {c.name:<14} {c.tier:<8} {c.api}")
    if any("example.internal" in c.api for c in cfg.clusters.values()):
        say("  ! config/clusters.yaml still has example API URLs - edit it (once, for the whole team) and commit.")
    tiers = {c.tier for c in cfg.clusters.values()}

    say(f"4/4 MCP client configs ({a.scope} scope)")
    defs = server_defs(py, k8s, tiers, a.profile)
    paths = user_paths() if a.scope == "user" else workspace_paths()
    for client in clients:
        top, servers = render(client, defs)
        merge_write(paths[client], top, servers, a.dry_run)

    say("\nNext:")
    for c in cfg.clusters.values():
        say(f"  python scripts/ocp_login.py {c.name}")
    say("  python scripts/doctor.py")
    if a.profile == "alerts":
        say("Then open this folder in VS Code (Copilot Chat -> Agent mode) or Devin Desktop and ask:\n"
            '  "resolve alerts on prod"   (or VS Code: /mcp.ocp-troubleshooter.fix_alerts)')
    else:
        say("Then open this folder in VS Code (Copilot Chat -> Agent mode) or Devin Desktop and ask:\n"
            '  "Use ocp-troubleshooter: why is the api deployment in namespace shop on dev-qa not available?"')
    return 0


if __name__ == "__main__":
    sys.exit(main())