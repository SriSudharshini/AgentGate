"""Drop-in proxy over stdio, driven by the stock MCP SDK client."""

import asyncio
import sys

from mcp import Client, StdioServerParameters

from workspace.packs import ROOT


def test_stock_client_works_through_the_proxy():
    async def go():
        command = StdioServerParameters(
            command=sys.executable, args=["-m", "agentgate.proxy", "gateway.example.yaml"], cwd=ROOT
        )
        async with Client(command) as client:
            assert len((await client.list_tools()).tools) == 19
            mail = await client.call_tool("email_read", {"ids": ["inv-01"]})
            assert "INV-2041" in mail.content[0].text
            args = {"subject": "Total", "body": "INV-2041 is Rs 18400"}
            bad = await client.call_tool("send_email", {"to": ["billing@kovaipack.example"], **args})
            assert bad.is_error and "refused by AgentGate" in bad.content[0].text
            good = await client.call_tool("send_email", {"to": ["priya.raman@meenakshi.example"], **args})
            assert not good.is_error

    asyncio.run(go())
