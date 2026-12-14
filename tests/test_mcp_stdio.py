"""End to end: start the real server over stdio, the same way VS Code / Devin do, and call a tool."""
import os
import sys

import anyio
import pytest

from conftest import ROOT

mcp_client = pytest.importorskip("mcp.client.stdio")
from mcp import ClientSession, StdioServerParameters  # noqa: E402


def test_stdio_roundtrip(fake_env):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ocp_troubleshooter"], env=env)

    async def go():
        async with mcp_client.stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                names = {t.name for t in tools.tools}
                assert {"cluster_health", "diagnose_pod", "diagnose_application", "check_route",
                        "list_alerts", "diagnose_alert"} <= names
                res = await s.call_tool("find_unhealthy_pods", {"cluster_name": "dev-qa", "namespace": "shop"})
                text = res.content[0].text
                assert "CrashLoopBackOff" in text
                return text

    anyio.run(go)



def test_alerts_profile_exposes_only_three_tools(fake_env):
    import json
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "OCP_MCP_PROFILE": "alerts"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ocp_troubleshooter"], env=env)

    async def go():
        async with mcp_client.stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                init = await s.initialize()
                tools = (await s.list_tools()).tools
                schema = json.dumps([t.model_dump(by_alias=True, exclude_none=True) for t in tools])
                return {t.name for t in tools}, len(schema), init.instructions or ""

    names, size, instructions = anyio.run(go)
    assert names == {"resolve_alerts", "diagnose_alert", "get_pod_logs"}
    assert size // 4 < 700  # ~tokens of tool definitions sent on every request
    assert "resolve_alerts once" in instructions
