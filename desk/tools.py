"""Tools the model can ask for, and the single round trip (Ch 6). The Ch 7 agent loop reuses TOOLS and run_tool.

Sections: data helpers · tools (argument model + function) · registry · run_tool (validate, run, log) · round trip.
Every rupee is computed here in code, never by the model (D-109).
"""
import ast
import csv
import json
import operator
import os
import re
import sqlite3
import time
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from desk import rag
from desk.llm import ModelCallFailed, ask_model
from desk.prompts import TOOLS_PROMPT

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "orders.db"
TOOL_LOG = ROOT / "logs" / "tools.jsonl"
BULK_QTY, BULK_PCT, GST_PCT = 50, 12, 18            # BLK-1 (50+ units of one SKU on a line → 12%), GST-1 (18%)
APPROVERS = [(5, "Sales Executive"), (10, "Sales Manager")]   # QTE-3: special discount up to 5% / up to 10%


class ToolError(Exception):
    """A tool could not do what was asked. The message goes back to the model, not to a traceback."""


# --- Data helpers --------------------------------------------------------------------------------------------
@lru_cache(maxsize=None)
def _catalog():
    with open(ROOT / "data" / "catalog.csv", encoding="utf-8") as f:
        return {r["sku"]: r for r in csv.DictReader(f)}


def _db():
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)      # read-only: no tool can change the database
    con.row_factory = sqlite3.Row
    return con


def _today():
    return date.fromisoformat(os.environ.get("DESK_TODAY", date.today().isoformat()))   # fixed project date (D-035)


def _order_id(text):                                   # "MS10422", "ms-10422", "MS‑10422" → "MS-10422"
    m = re.fullmatch(r"\s*ms\W?(\d{5})\s*", text, re.I)
    if not m:
        raise ToolError(f"'{text}' is not an order ID. Order IDs look like MS-10422.")
    return f"MS-{m.group(1)}"


# --- Tools: each has an argument model (its JSON schema is what the model sees) and a function -------------
class OrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(description="Order ID such as MS-10422 (with or without the hyphen)")


def get_order(order_id):
    oid = _order_id(order_id)
    with _db() as con:
        o = con.execute("SELECT o.*, c.name AS customer FROM orders o JOIN customers c USING (customer_id) "
                        "WHERE order_id = ?", (oid,)).fetchone()
        if not o:
            raise ToolError(f"No order {oid} exists. Ask the customer to check the order ID.")
        items = con.execute("SELECT sku, qty, unit_price FROM order_items WHERE order_id = ? ORDER BY line_no",
                            (oid,)).fetchall()
    end = date.fromisoformat(o["delivery_date"]) if o["delivery_date"] else _today()
    late = (end - date.fromisoformat(o["promised_date"])).days
    return {"order_id": oid, "customer": o["customer"], "status": o["status"], "order_date": o["order_date"],
            "ship_date": o["ship_date"], "promised_date": o["promised_date"], "delivery_date": o["delivery_date"],
            "carrier": o["carrier"], "days_late": max(late, 0), "total_incl_gst": o["total_incl_gst"],
            "is_test_order": bool(o["is_test"]), "notes": o["notes"],
            "items": [{"sku": i["sku"], "name": _catalog().get(i["sku"], {}).get("name"), "qty": i["qty"],
                       "unit_price": i["unit_price"]} for i in items]}


class SkuArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(description="Meridian SKU such as MS-VLV-0200")


def check_stock(sku):
    row = _catalog().get(sku.strip().upper().replace("‑", "-"))
    if not row:
        raise ToolError(f"No product {sku} in the catalog. Use search_catalog to find the right SKU.")
    return {"sku": row["sku"], "name": row["name"], "in_stock": int(row["stock"]),
            "unit_price": float(row["unit_price"])}


class CatalogArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(description="The product in words, e.g. '2 inch brass ball valve'")
    size: str | None = Field(description="Size if stated, e.g. '2 inch', '1-1/2 inch'; null if not stated")
    thread: str | None = Field(description="'BSP' or 'NPT' if stated; null if not stated")
    material: str | None = Field(description="Material if stated, e.g. 'brass', 'SS304'; null if not stated")
    pressure: str | None = Field(description="Pressure rating if stated, e.g. 'PN16'; null if not stated")


def search_catalog(query, size=None, thread=None, material=None, pressure=None):
    full = " ".join(x for x in (query, size, thread, material, pressure) if x)   # the spec filter reads the text
    hits = [c for c in rag.search(full, k=15) if c["id"].startswith("catalog.csv#")][:5]
    if not hits:
        raise ToolError("No product matches all the stated specs. Offer the closest options or ask the customer.")
    return [check_stock(c["id"].split("#")[1]) | {"specs": _catalog()[c["id"].split("#")[1]]["specs"]}
            for c in hits]


class PolicyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(description="A standalone question about Meridian policy, in English")


def search_policies(query):
    hits = [c for c in rag.search(query, k=8) if not c["id"].startswith("catalog.csv#")][:4]
    return [{"citation": c["id"], "text": c["text"]} for c in hits]


class CalcArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: str = Field(description="Plain arithmetic only, e.g. '1875 * 0.88 * 340'. No words, no units.")


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def calculate(expression):
    """Safe evaluator (D-106): parses the expression and allows only numbers and + - * / % (). Never eval()."""
    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](walk(node.operand))
        raise ToolError("Only numbers and + - * / % ( ) are allowed.")
    try:
        value = walk(ast.parse(expression.replace(",", "").replace("₹", "").replace("×", "*"), mode="eval").body)
    except (SyntaxError, ZeroDivisionError) as err:
        raise ToolError(f"Cannot calculate '{expression}': {err}") from None
    return {"expression": expression, "result": round(value, 2)}


class QuoteLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(description="Meridian SKU, found with search_catalog first")
    quantity: int = Field(description="Number of units (packs for fasteners)")


class QuoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[QuoteLine] = Field(description="One line per SKU")
    special_discount_pct: float = Field(description="Special discount the customer asked for, in %; 0 if none")


def build_quote(lines, special_discount_pct=0):
    """Price a quote exactly as BLK-1 and QTE-3 say: catalog → bulk (per line) → special → GST on the subtotal."""
    if special_discount_pct > APPROVERS[-1][0]:
        raise ToolError(f"A special discount of {special_discount_pct}% is not permitted (QTE-3: above 10%). "
                        "Quote without it and offer escalation.")
    out, subtotal = [], 0.0
    for line in lines:
        item = check_stock(line["sku"])
        bulk = BULK_PCT if line["quantity"] >= BULK_QTY else 0
        net = round(item["unit_price"] * (1 - bulk / 100) * (1 - special_discount_pct / 100), 2)   # to the paisa
        total = round(net * line["quantity"], 2)
        subtotal += total
        out.append({"sku": item["sku"], "name": item["name"], "quantity": line["quantity"],
                    "catalog_price": item["unit_price"], "bulk_pct": bulk, "special_pct": special_discount_pct,
                    "net_unit_price": net, "line_total": total,
                    "stock_note": None if item["in_stock"] >= line["quantity"] else f"only {item['in_stock']} in stock"})
    gst = round(subtotal * GST_PCT / 100, 2)
    approver = next((role for limit, role in APPROVERS if special_discount_pct <= limit), None)
    return {"lines": out, "subtotal": round(subtotal, 2), "gst_pct": GST_PCT, "gst": gst,
            "grand_total": round(subtotal + gst, 2),
            "approval_needed": approver if special_discount_pct > 0 else None}


# --- Registry: the model's menu. A new tool = a function + an argument model + one line here (D-104) --------
TOOLS = {
    "get_order": (get_order, OrderArgs,
                  "Look up one customer order in the order database: status, dates, carrier, days late, items, "
                  "total. Use for any question about a specific order (where is it, when will it arrive)."),
    "check_stock": (check_stock, SkuArgs, "Stock and catalog price for one exact SKU."),
    "search_catalog": (search_catalog, CatalogArgs,
                       "Find products when the customer describes them in words. Pass every stated spec; products "
                       "that contradict a stated spec are excluded. Returns up to 5 SKUs with price, stock, specs."),
    "search_policies": (search_policies, PolicyArgs,
                        "Search Meridian's policy documents (returns, refunds, shipping, delays, bulk pricing, "
                        "discounts, GST, credit, cancellation, warranty). Returns excerpts with citations."),
    "calculate": (calculate, CalcArgs, "Exact arithmetic. Use for any number you would otherwise work out yourself."),
    "build_quote": (build_quote, QuoteArgs,
                    "Price a quote: catalog price, 12% bulk discount on lines of 50+ units, optional special "
                    "discount, 18% GST, totals, and who must approve the special discount. Always use this for "
                    "quote prices; never compute them yourself."),
}
SCHEMAS = [{"type": "function", "function": {"name": name, "description": desc, "parameters": args.model_json_schema()}}
           for name, (_, args, desc) in TOOLS.items()]


# --- run_tool: validate → run → log. Failures become {"error": ...} for the model, never a crash ------------
def run_tool(name, arguments):
    start, entry = time.perf_counter(), {"time": datetime.now().isoformat(timespec="seconds"), "tool": name}
    try:
        if name not in TOOLS:
            raise ToolError(f"Unknown tool '{name}'.")
        func, args_model, _ = TOOLS[name]
        args = args_model.model_validate_json(arguments or "{}").model_dump()   # bad arguments → ValidationError
        entry["arguments"] = args
        result = func(**args)
    except ValidationError as err:
        result = {"error": f"Invalid arguments for {name}: {err.errors()[0]['loc']} {err.errors()[0]['msg']}"}
    except ToolError as err:
        result = {"error": str(err)}
    entry.update(result=result, ms=round((time.perf_counter() - start) * 1000))
    TOOL_LOG.parent.mkdir(exist_ok=True)
    with open(TOOL_LOG, "a", encoding="utf-8") as f:                          # every call logged (D-108)
        f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    return result


# --- One round trip: ask → model requests tool(s) → run them all → model answers from the results -----------
def _ask(*args, **kwargs):
    """ask_model, but if the provider rejects the model's tool call as not matching the schema (Groq checks this
    itself and returns HTTP 400), try once more: it is a model mistake, not a reason to crash."""
    try:
        return ask_model(*args, **kwargs)
    except ModelCallFailed as err:
        if "tool call validation failed" not in str(err).lower():
            raise
        return ask_model(*args, **kwargs)



def ask_with_tools(question, on_token=None, **model_opts):
    """Returns (final result, [(tool name, arguments, result), ...]). Only ONE round of tool calls (Ch 7 adds the loop)."""
    first = _ask(TOOLS_PROMPT, question, tools=SCHEMAS, **model_opts)
    if not first["tool_calls"]:
        return first, []
    history = [{"role": "user", "content": question},
               {"role": "assistant", "content": first["text"],
                "tool_calls": [{"id": c["id"], "type": "function",
                                "function": {"name": c["name"], "arguments": c["arguments"]}}
                               for c in first["tool_calls"]]}]
    trace = []
    for call in first["tool_calls"]:                    # the model may ask for several tools at once: run them all
        result = run_tool(call["name"], call["arguments"])
        trace.append((call["name"], call["arguments"], result))
        history.append({"role": "tool", "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False, default=str)})
    # The menu is offered again (some models reject a reply that calls a tool when none were offered),
    # but only ONE round is run here: if the model wants more tools, we stop and say so. Ch 7's loop removes this.
    final = _ask(TOOLS_PROMPT, None, history=history, tools=SCHEMAS, **model_opts)
    if final["tool_calls"]:
        wanted = ", ".join(c["name"] for c in final["tool_calls"])
        final["text"] = (f"(Stopped after one round of tool calls. This request needs more steps: the model next "
                         f"asked for {wanted}. Multi-step tasks need the agent loop, Ch 7.)")
    if on_token:
        on_token(final["text"])
    return final, trace
