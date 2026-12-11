#!/usr/bin/env python3
"""Show the fixed token cost each profile adds to EVERY model request (tool definitions + server
instructions + AGENTS.md). Run after changing tools or docs:  python scripts/token_budget.py

Tokens are estimated as characters / 4 (close enough for GPT/Claude-style tokenizers on English + JSON).
No cluster access needed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROBE = r"""
import asyncio, json
from ocp_troubleshooter import server
async def main():
    tools = await server.mcp.list_tools()
    defs = [t.model_dump(by_alias=True, exclude_none=True) for t in tools]
    print(json.dumps({"n": len(defs), "chars": len(json.dumps(defs)), "instr": len(server.mcp.instructions or ""),
                      "per_tool": sorted(((d["name"], len(json.dumps(d))) for d in defs), key=lambda x: -x[1])}))
asyncio.run(main())
"""


def tok(chars: int) -> int:
    return round(chars / 4)


def main() -> int:
    agents = sum(len((ROOT / f).read_text(encoding="utf-8")) for f in ("AGENTS.md", ".github/copilot-instructions.md")
                 if (ROOT / f).exists())
    print(f"{'profile':<8} {'tools':>5} {'tool defs':>10} {'instructions':>13} {'AGENTS+copilot':>15} {'total/request':>14}")
    results = {}
    for profile in ("alerts", "full"):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "OCP_MCP_PROFILE": profile}
        out = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True, text=True, cwd=ROOT)
        if out.returncode != 0:
            print(out.stderr)
            return 1
        r = json.loads(out.stdout)
        results[profile] = r
        total = tok(r["chars"]) + tok(r["instr"]) + tok(agents)
        print(f"{profile:<8} {r['n']:>5} {tok(r['chars']):>10} {tok(r['instr']):>13} {tok(agents):>15} {total:>14}")
    print("\n'full' also starts the two upstream kubernetes-mcp-server instances, whose tool definitions add more on top.")
    print("Every tool call is another model request that pays this again, so fewer calls matter as much as fewer tools.")
    print("\nLargest tool definitions (full):")
    for name, chars in results["full"]["per_tool"][:6]:
        print(f"  {name:<22} ~{tok(chars)} tokens")
    return 0


if __name__ == "__main__":
    sys.exit(main())