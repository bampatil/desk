"""meridian-ops: Desk's tools behind the Model Context Protocol (Ch 8, D-119, D-120).

Offers MCP's three kinds of content: tools (actions), resources (policy documents to read), one prompt (a task
template). No tool logic lives here. Every MCP tool is a thin door to the SAME function in desk/tools.py, called through
run_tool, so validation, structured errors and the tool log (D-108) work exactly as in Ch 6-7.

Run over stdio (a client starts this as a subprocess and talks over stdin/stdout):
    python -m desk.mcp_server
Run over Streamable HTTP (a separate program; clients connect to http://127.0.0.1:8000/mcp):
    python -m desk.mcp_server --http
"""
import inspect
import json
import os
import sys
from typing import Annotated

import uvicorn
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from desk.rag import policy_meta
from desk.tools import ROOT, TOOLS, run_tool

server = MCPServer("meridian-ops", instructions="Meridian Supply Co. operations: orders, stock, catalog, "
                   "policies, delay credits, quotes and email drafts. All money is computed by the tools.")


def _door(name, args_model):
    """Make one MCP tool function for a registry entry.

    The SDK builds the tool's input schema from the function's signature, so we give the function a signature
    copied from the pydantic argument model (same field names, types and descriptions the model saw in Ch 6).
    """
    def call(**kwargs):
        result = run_tool(name, json.dumps(kwargs))              # same validate → run → log path as the agent
        return json.dumps(result, ensure_ascii=False, default=str)

    call.__signature__ = inspect.Signature([                     # THE trick: signature = the argument model
        inspect.Parameter(field, inspect.Parameter.KEYWORD_ONLY,
                          annotation=Annotated[info.annotation, info],       # info carries the description
                          default=inspect.Parameter.empty if info.is_required() else info.default)
        for field, info in args_model.model_fields.items()])
    call.__name__ = name
    return call


PREFIX = os.environ.get("MCP_TOOL_PREFIX", "")      # Break it only: run several copies without name clashes
for name, (_, args_model, description) in TOOLS.items():
    server.add_tool(_door(name, args_model), name=PREFIX + name, description=description)


# --- Resources: things a client can READ (no action, no arguments). One per policy document. -----------------
POLICIES = ROOT / "data" / "policies"


def _reader(path):
    """A function that returns the file's text when a client reads the resource (read fresh every time)."""
    return lambda: path.read_text(encoding="utf-8")


for path in sorted(POLICIES.glob("*.md")):
    meta = policy_meta(path.read_text(encoding="utf-8"))        # same parser RAG uses: title, doc ID, version, date
    server.resource(f"policy://{path.stem}", name=path.stem, title=meta["title"],    # e.g. policy://shipping (D-125)
                    description=f"Doc {meta['doc_id']} v{meta['version']}, effective {meta['effective']}. Full text; "
                                f"two versions of one policy may both be listed, so compare effective dates.",
                    mime_type="text/markdown")(_reader(path))


# --- Prompt: a ready-made task template a user picks from a menu; the client fills in the argument. ------------
@server.prompt(name="delay-apology", title="Delay apology with credits",
               description="Find a customer's late orders, work out SHP-5.2 delay credits and draft one apology email.")
def delay_apology(customer: str) -> str:
    return (f"Find every {customer} order that was delivered or is still running more than 5 days late. "
            f"Get the delay credit for each with delay_credits (never compute credits yourself). "
            f"Then draft ONE apology email to {customer} listing each order and its credit, quoting policy SHP-5.2. "
            f"Leave out cancelled and test orders, and say the email is a draft for a human to send.")


# --- Auth for HTTP only (D-121). stdio needs none: only the parent process can talk to a child. -------------------
WRITE_TOOLS = set(json.loads((ROOT / "permissions.json").read_text())["write_tools"])   # need the write token (D-135)


def _reply(send, status, message):
    """Send a small JSON error response (401 = who are you? 403 = you may not)."""
    async def go():
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": json.dumps({"error": message}).encode()})
    return go()


def with_auth(app):
    """Wrap the MCP web app: check the bearer token on every request before MCP sees it."""
    tokens = {os.environ["MCP_READ_TOKEN"]: "read", os.environ["MCP_WRITE_TOKEN"]: "write"}

    async def guarded(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        header = dict(scope["headers"]).get(b"authorization", b"").decode()
        scope_name = tokens.get(header.removeprefix("Bearer ").strip())          # ⭐ token → "read" / "write" / None
        if scope_name is None:
            return await _reply(send, 401, "missing or unknown bearer token")

        body, more = b"", True                     # read the whole request body to see which tool is called
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
        try:
            request = json.loads(body or b"{}")
        except ValueError:
            request = {}
        tool = (request.get("params") or {}).get("name") if request.get("method") == "tools/call" else None
        if tool in WRITE_TOOLS and scope_name != "write":                         # ⭐ the scope check
            return await _reply(send, 403, f"'{tool}' needs the write token; this token is read-only")

        async def replay():                        # hand the already-read body on to the MCP app
            return {"type": "http.request", "body": body, "more_body": False}
        return await app(scope, replay, send)

    return guarded


if __name__ == "__main__":
    if "--http" in sys.argv:
        # Streamable HTTP: a separate long-running program at http://127.0.0.1:8000/mcp.
        # stateless_http: no session; every request is self-contained (spec 2026-07-28), so any copy can answer it.
        # json_response: reply with one plain JSON body instead of a stream, easy to read with curl.
        load_dotenv(ROOT / ".env")
        app = server.streamable_http_app(stateless_http=True, json_response=True, host="127.0.0.1")
        uvicorn.run(with_auth(app), host="127.0.0.1", port=int(os.environ.get("MCP_PORT", 8000)))
    else:
        server.run()                                             # default transport: stdio
