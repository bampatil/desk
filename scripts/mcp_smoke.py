"""Ch 8 evidence: start meridian-ops over stdio; list and use its tools, resources and prompt. No LLM involved.

    python scripts/mcp_smoke.py                              # stdio
    python scripts/mcp_smoke.py http://127.0.0.1:8000/mcp    # HTTP (start the server first with --http)
"""
import asyncio
import os
import sys
from pathlib import Path

import httpx2
from dotenv import load_dotenv
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent.parent


async def main():
    if len(sys.argv) > 1:               # a URL → Streamable HTTP: connect to a server that is already running
        load_dotenv(ROOT / ".env")      # HTTP needs a token (D-121); the read token is enough for this script
        auth = httpx2.AsyncClient(headers={"Authorization": f"Bearer {os.environ['MCP_READ_TOKEN']}"}, timeout=60)
        server = streamable_http_client(sys.argv[1], http_client=auth)
    else:                               # no URL → stdio: launch the server as a child and talk over its stdin/stdout
        server = StdioServerParameters(command=sys.executable, args=["-m", "desk.mcp_server"], cwd=str(ROOT))
    print("transport:", f"HTTP {sys.argv[1]} (read token)" if len(sys.argv) > 1 else "stdio (child process)")
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        print(f"{len(tools)} tools discovered:")
        for t in tools:
            print(f"  - {t.name}({', '.join(t.input_schema.get('properties', {}))})")
        result = await client.call_tool("get_orders", {"order_ids": ["MS-10422"]})
        print("\nget_orders(['MS-10422']) →", result.content[0].text[:300], "...")

        resources = (await client.list_resources()).resources               # things to READ
        print(f"\n{len(resources)} resources discovered:")
        for r in resources:
            print(f"  - {r.uri}  ({r.title}; {r.description.split(' Full')[0]})")
        doc = await client.read_resource("policy://shipping")
        print("\nread policy://shipping →", doc.contents[0].text[:120].replace("\n", " "), "...")

        prompts = (await client.list_prompts()).prompts                       # task templates
        print(f"\n{len(prompts)} prompt(s) discovered:")
        for p in prompts:
            print(f"  - {p.name}({', '.join(a.name for a in p.arguments or [])}): {p.description}")
        filled = await client.get_prompt("delay-apology", {"customer": "Apex Industries"})
        print("\ndelay-apology(customer='Apex Industries') →", filled.messages[0].content.text)


asyncio.run(main())
