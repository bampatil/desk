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


def _days_late(o):
    """SHP-5.1: delivery date (or today, if not delivered yet) minus promised date; never below 0."""
    end = date.fromisoformat(o["delivery_date"]) if o["delivery_date"] else _today()
    return max((end - date.fromisoformat(o["promised_date"])).days, 0)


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
    return {"order_id": oid, "customer": o["customer"], "status": o["status"], "order_date": o["order_date"],
            "ship_date": o["ship_date"], "promised_date": o["promised_date"], "delivery_date": o["delivery_date"],
            "carrier": o["carrier"], "days_late": _days_late(o), "total_incl_gst": o["total_incl_gst"],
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


# --- Ch 7 batch tools: one call, many items. The model made one call per step, so 5 orders took 5 steps (D-115) ---
def _each(func, items):
    """Run func on every item; a bad item gets its own error and doesn't stop the others."""
    out = []
    for item in items:
        try:
            out.append(func(item))
        except ToolError as err:
            out.append({"item": item, "error": str(err)})
    return out


class OrdersArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_ids: list[str] = Field(description="One or more order IDs such as MS-10422; pass all you need at once")


class SkusArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skus: list[str] = Field(description="One or more Meridian SKUs such as MS-VLV-0200; pass all you need at once")


def get_orders(order_ids):
    return _each(get_order, order_ids)


def check_stocks(skus):
    return _each(check_stock, list(dict.fromkeys(skus)))          # duplicates removed, order kept


def delay_credits(order_ids):
    return _each(delay_credit, order_ids)


# --- Ch 7 tools: list a customer's orders, delay credit in code, and a SAFE write tool (draft only) ----------
class FindOrdersArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer: str = Field(description="Customer name or part of it, e.g. 'Apex Industries' or 'Apex'")
    min_days_late: int = Field(description="Only orders at least this many days late; 0 = all orders")


def find_orders(customer, min_days_late=0):
    """One customer's orders, newest first. Test orders are left out (CAN-4: never counted); the count is reported."""
    with _db() as con:
        names = con.execute("SELECT DISTINCT name FROM customers WHERE name LIKE ?", (f"%{customer.strip()}%",)).fetchall()
        if not names:
            raise ToolError(f"No customer matches '{customer}'.")
        if len(names) > 1:
            raise ToolError(f"'{customer}' matches several customers: {', '.join(n[0] for n in names)}. Be more specific.")
        rows = con.execute("SELECT o.* FROM orders o JOIN customers c USING (customer_id) WHERE c.name = ? "
                           "ORDER BY order_date DESC", (names[0][0],)).fetchall()
    orders = [{"order_id": o["order_id"], "status": o["status"], "promised_date": o["promised_date"],
               "delivery_date": o["delivery_date"], "days_late": _days_late(o)}
              for o in rows if not o["is_test"] and _days_late(o) >= min_days_late]
    return {"customer": names[0][0], "orders": orders, "test_orders_left_out": sum(o["is_test"] for o in rows)}


DELAY_DAYS, DELAY_PCT, DELAY_CAP = 5, 5, 2500     # SHP-5.2: more than 5 days late → 5% of pre-GST value, cap ₹2,500


def delay_credit(order_id):
    """SHP-5.2 applied in code, so the model never does the credit maths (D-109)."""
    o = get_order(order_id)
    if o["is_test_order"]:
        raise ToolError(f"{o['order_id']} is an internal test order: no credit (CAN-4).")
    pre_gst = round(sum(i["qty"] * i["unit_price"] for i in o["items"]), 2)
    if o["status"] == "cancelled":
        credit, reason = 0, "cancelled orders get no delay credit"
    elif o["days_late"] <= DELAY_DAYS:
        credit, reason = 0, f"{o['days_late']} days late; credit needs more than {DELAY_DAYS}"
    else:
        credit = min(round(pre_gst * DELAY_PCT / 100, 2), DELAY_CAP)
        reason = f"{o['days_late']} days late: {DELAY_PCT}% of ₹{pre_gst:,.2f}" + (
            f", capped at ₹{DELAY_CAP:,}" if credit == DELAY_CAP else "")
    return {"order_id": o["order_id"], "customer": o["customer"], "days_late": o["days_late"], "pre_gst_value": pre_gst,
            "credit": credit, "reason": reason, "rule": "SHP-5.2 (shipping.md)"}


OUTBOX = ROOT / "outbox"


class DraftArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: str = Field(description="Recipient: customer name or email address")
    subject: str = Field(description="Email subject line")
    body: str = Field(description="The full email text, ready for a human to review")


def draft_email(to, subject, body):
    """Saves a draft for a human to review. It NEVER sends anything: a person sends it (safe write tool)."""
    OUTBOX.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")[:40]
    path = OUTBOX / f"{datetime.now():%Y%m%d-%H%M%S}_{slug}.md"
    path.write_text(f"To: {to}\nSubject: {subject}\nStatus: DRAFT (not sent)\n\n{body}\n", encoding="utf-8")
    return {"saved_as": str(path.relative_to(ROOT)), "sent": False}


# --- Ch 9 long-term memory: facts about a customer that must survive restarts (D-132) -------------------------
MEMORY_DB = ROOT / "data" / "memory.db"       # runtime data, git-ignored; kept apart from the seed orders.db


def _memory():
    con = sqlite3.connect(MEMORY_DB)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS memory (id INTEGER PRIMARY KEY, customer TEXT NOT NULL, "
                "fact TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)")
    return con


def _customer_name(customer):
    """Store memories under the customer's exact name from orders.db, so 'apex' and 'Apex Industries' match."""
    with _db() as con:
        names = con.execute("SELECT DISTINCT name FROM customers WHERE name LIKE ?", (f"%{customer.strip()}%",)).fetchall()
    if len(names) != 1:
        raise ToolError(f"'{customer}' matches {len(names)} customers; give the exact customer name.")
    return names[0][0]


class RecallArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer: str = Field(description="Customer name, e.g. 'Apex Industries'")


class RememberArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer: str = Field(description="Customer name, e.g. 'Apex Industries'")
    fact: str = Field(description="One durable fact in one sentence, e.g. 'Prefers Blue Dart for all deliveries'")


class UpdateMemoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    memory_id: int = Field(description="The id from recall_memory")
    fact: str = Field(description="The corrected fact, replacing the old one")


def recall_memory(customer):
    name = _customer_name(customer)
    with _memory() as con:
        rows = con.execute("SELECT id, fact, updated FROM memory WHERE customer = ? ORDER BY id", (name,)).fetchall()
    return {"customer": name, "memories": [dict(r) for r in rows]}


def remember(customer, fact):
    name, now = _customer_name(customer), datetime.now().isoformat(timespec="seconds")
    with _memory() as con:
        cur = con.execute("INSERT INTO memory (customer, fact, created, updated) VALUES (?, ?, ?, ?)",
                          (name, fact.strip(), now, now))
    return {"saved": True, "memory_id": cur.lastrowid, "customer": name}


def update_memory(memory_id, fact):
    with _memory() as con:
        cur = con.execute("UPDATE memory SET fact = ?, updated = ? WHERE id = ?",
                          (fact.strip(), datetime.now().isoformat(timespec="seconds"), memory_id))
    if not cur.rowcount:
        raise ToolError(f"No memory with id {memory_id}.")
    return {"updated": True, "memory_id": memory_id}


# --- Ch 10 risky write tools: they only RECORD a request, never change orders.db (D-136) --------------------------
class CancelArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(description="Order ID such as MS-10422")
    reason: str = Field(description="Why the order is being cancelled")


class RefundArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(description="Order ID such as MS-10422")
    amount: float = Field(description="Refund amount in rupees")


def _record_action(kind, order_id, detail):
    o = get_order(order_id)                                       # unknown order → ToolError
    with _memory() as con:
        con.execute("CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY, kind TEXT, order_id TEXT, "
                    "detail TEXT, requested TEXT)")
        cur = con.execute("INSERT INTO actions (kind, order_id, detail, requested) VALUES (?, ?, ?, ?)",
                          (kind, o["order_id"], detail, datetime.now().isoformat(timespec="seconds")))
    return {"recorded": True, "action_id": cur.lastrowid, "kind": kind, "order_id": o["order_id"],
            "note": "Request recorded for the operations team; the order itself is not changed yet."}


def cancel_order(order_id, reason):
    return _record_action("cancel", order_id, reason)


def refund(order_id, amount):
    if amount <= 0:
        raise ToolError("Refund amount must be more than 0.")
    return _record_action("refund", order_id, f"₹{amount:,.2f}")


# --- Registry: the model's menu. A new tool = a function + an argument model + one line here (D-104) --------
TOOLS = {
    "get_orders": (get_orders, OrdersArgs,
                   "Look up customer orders in the order database: status, dates, carrier, days late, items, total. "
                   "Use for any question about specific orders. Pass every order ID you need in one call."),
    "check_stock": (check_stocks, SkusArgs,
                    "Stock and catalog price for exact SKUs. Pass every SKU you need in one call."),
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
    "find_orders": (find_orders, FindOrdersArgs,
                    "List one customer's orders (test orders left out) with status and days late. Use it to find "
                    "which orders to look at; then get_orders for details."),
    "delay_credits": (delay_credits, OrdersArgs,
                      "The delay credit for each order under SHP-5.2 (more than 5 days late, not cancelled): amount, "
                      "days late and reason. Pass every order ID in one call. Never compute credits yourself."),
    "draft_email": (draft_email, DraftArgs,
                    "Save an email DRAFT for a human to review and send. It does not send anything. Use it only when "
                    "the task asks for an email or letter."),
    "recall_memory": (recall_memory, RecallArgs,
                      "Long-term memory: facts saved earlier about a customer (preferences, instructions, history "
                      "from past conversations). Check it whenever you work on a customer's request."),
    "remember": (remember, RememberArgs,
                 "Long-term memory: save one durable fact about a customer for future conversations (preferences, "
                 "standing instructions). Never save payment details, passwords or personal phone numbers."),
    "update_memory": (update_memory, UpdateMemoryArgs,
                      "Long-term memory: correct a saved fact when the customer changes it (use the id from "
                      "recall_memory)."),
    "cancel_order": (cancel_order, CancelArgs,
                     "Request cancellation of one order (recorded for the operations team)."),
    "refund": (refund, RefundArgs, "Request a refund on one order (recorded for the operations team)."),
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
