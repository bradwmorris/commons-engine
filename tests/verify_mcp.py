import asyncio
import json
import uuid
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
            "analyse",
        ]
        assert "CREATE TABLE" in (await client.call_tool("schema", {})).content[0].text

        async def analyse(**data):
            response = await client.call_tool("analyse", data)
            assert not response.is_error, response.content
            return json.loads(response.content[0].text)

        # Never submit. This smoke test only previews and closes local selections.
        preview = await analyse(
            action="preview",
            key=str(uuid.uuid4()),
            question="Did a test fail?",
            project="Unassigned",
            role="user",
        )
        assert preview["state"] in ("complete", "preview")
        if preview["state"] == "preview":
            assert preview["sample"][0]["link"].startswith("/#")
            assert (await analyse(action="status", id=preview["id"]))[
                "state"
            ] == "preview"
            assert (await analyse(action="cancel", id=preview["id"]))[
                "state"
            ] == "cancelled"
        print("Analysis preview rows", preview["preview"]["rows"])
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
