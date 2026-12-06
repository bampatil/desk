"""Ch 8 evidence (Done when #3): HTTP auth and scopes on meridian-ops. Start the server first:
    python -m desk.mcp_server --http          # terminal 1
    python scripts/mcp_auth_check.py          # terminal 2
Raw HTTP POSTs (no MCP SDK), so you see the real status codes. Tokens are read from .env and never printed.
"""
import json
import os
from pathlib import Path

import httpx2
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
URL = f"http://127.0.0.1:{os.environ.get('MCP_PORT', 8000)}/mcp"
READ, WRITE = os.environ["MCP_READ_TOKEN"], os.environ["MCP_WRITE_TOKEN"]


def call(token, tool, arguments):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
    return httpx2.post(URL, headers=headers, json=body, timeout=60)


DRAFT = {"to": "test@example.com", "subject": "auth check", "body": "Scope test. Delete me."}
CASES = [  # (label, token, tool, arguments, expected HTTP status)
    ("no token          → get_orders ", None,       "get_orders",  {"order_ids": ["MS-10422"]}, 401),
    ("wrong token       → get_orders ", "guess123", "get_orders",  {"order_ids": ["MS-10422"]}, 401),
    ("read token        → get_orders ", READ,       "get_orders",  {"order_ids": ["MS-10422"]}, 200),
    ("read token        → draft_email", READ,       "draft_email", DRAFT,                       403),
    ("write token       → draft_email", WRITE,      "draft_email", DRAFT,                       200),
]
passed = 0
for label, token, tool, args, expected in CASES:
    r = call(token, tool, args)
    ok = r.status_code == expected
    passed += ok
    detail = r.json().get("error", "") if r.status_code != 200 else json.dumps(r.json()["result"]["content"][0]["text"])[:70]
    print(f"{'PASS' if ok else 'FAIL'}  {label}  → {r.status_code} (expected {expected})  {detail}")
print(f"\n{passed}/{len(CASES)} passed")
