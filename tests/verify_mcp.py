import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def go():
    params = StdioServerParameters(
        command=sys.executable,
        args=["covey.py", "mcp"],
        env={
            "ENGINE_KEY": os.environ["ENGINE_KEY"],
            "COVEY_URL": os.environ.get("COVEY_URL", "http://127.0.0.1:8787"),
        },
    )
    async with stdio_client(params) as (rx, tx), ClientSession(rx, tx) as client:
        await client.initialize()
        assert [t.name for t in (await client.list_tools()).tools] == [
            "read_workspace",
            "write_workspace",
            "schema",
            "query",
        ]
        assert "CREATE TABLE" in (await client.call_tool("schema", {})).content[0].text
        print(
            (
                await client.call_tool(
                    "query", {"sql": "select count(*) as n from spans"}
                )
            )
            .content[0]
            .text
        )
        assert (await client.call_tool("query", {"sql": "delete from traces"})).is_error


asyncio.run(go())
