"""The agent's side of MCP (Ch 8): connect to every server in mcp_servers.json, discover their tools, call them.

The agent loop is plain (sync) Python, but the MCP SDK is async. So the connections live in a background thread
with its own event loop, and Toolbox.call() hands each call to that loop and waits for the answer.

    box = Toolbox.open()        # starts / connects every server, lists their tools
    box.schemas                 # tool menu in the format ask_model() expects
    box.call(name, arguments)   # → dict, like run_tool() in Ch 6
    box.close()
"""
import asyncio
import json
import os
import sys
import threading
from contextlib import AsyncExitStack

import httpx2
from dotenv import load_dotenv
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client

from desk.tools import ROOT

CONFIG = ROOT / "mcp_servers.json"


def _target(name, cfg):
    """Turn one config entry into what mcp.Client connects to: a child process (stdio) or a URL with a token (http)."""
    if cfg["transport"] == "stdio":
        command = sys.executable if cfg["command"] == "python" else cfg["command"]   # same venv as the agent
        return StdioServerParameters(command=command, args=cfg.get("args", []), cwd=str(ROOT),
                                     env={**os.environ, **cfg.get("env", {})})      # optional extra env vars
    if cfg["transport"] == "http":
        headers = {}
        if cfg.get("token_env"):
            headers["Authorization"] = f"Bearer {os.environ[cfg['token_env']]}"     # value from .env, never the JSON
        return streamable_http_client(cfg["url"], http_client=httpx2.AsyncClient(headers=headers, timeout=120))
    raise ValueError(f"{name}: unknown transport {cfg['transport']!r}")


class Toolbox:
    def __init__(self):
        self.schemas, self.owner, self.servers = [], {}, {}      # owner: tool name → server name
        self._loop = asyncio.new_event_loop()
        self._ready, self._stop = threading.Event(), None
        self._error = None

    @classmethod
    def open(cls, config=None):
        box = cls()
        load_dotenv(ROOT / ".env")
        config = config or ROOT / os.environ.get("DESK_MCP_CONFIG", CONFIG.name)    # Break it: another server list
        servers = {n: c for n, c in json.loads(config.read_text())["servers"].items() if c.get("enabled", True)}
        threading.Thread(target=box._loop.run_until_complete, args=(box._serve(servers),), daemon=True).start()
        box._ready.wait()
        if box._error:
            raise box._error
        return box

    async def _serve(self, servers):
        """Runs in the background thread: open every connection, discover tools, then wait until close()."""
        self._stop = asyncio.Event()
        try:
            async with AsyncExitStack() as stack:
                for name, cfg in servers.items():
                    client = await stack.enter_async_context(Client(_target(name, cfg)))
                    self.servers[name] = client
                    for tool in (await client.list_tools()).tools:        # ⭐ discovery: no tool is hard-coded
                        if tool.name in self.owner:
                            raise ValueError(f"tool {tool.name!r} offered by both {self.owner[tool.name]} and {name}")
                        self.owner[tool.name] = name
                        self.schemas.append({"type": "function", "function": {
                            "name": tool.name, "description": tool.description or "",
                            "parameters": tool.input_schema}})
                self._ready.set()
                await self._stop.wait()
        except Exception as err:                                          # surface start-up errors to open()
            self._error = err
            self._ready.set()

    def call(self, name, arguments):
        """Run one tool on whichever server offers it. Returns a dict; failures come back as {"error": ...}."""
        if name not in self.owner:
            return {"error": f"Unknown tool '{name}'."}
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError as err:
            return {"error": f"Arguments are not valid JSON: {err}"}
        client = self.servers[self.owner[name]]
        future = asyncio.run_coroutine_threadsafe(client.call_tool(name, args), self._loop)
        result = future.result(timeout=180)
        text = "\n".join(c.text for c in result.content if getattr(c, "text", None))
        if result.is_error:
            return {"error": text}
        try:
            return json.loads(text)                  # our server returns JSON text; keep it structured
        except json.JSONDecodeError:
            return {"result": text}                  # other servers (fetch) return plain text

    def close(self):
        if self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
