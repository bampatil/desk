"""Ch 12: multi-agent audit of all orders (D-145). Orchestrator = code; workers = LLM subagents with fresh contexts.

    orchestrator ─► split 500 orders into batches ─► blackboard (files in logs/audit/<run>/)
        ├─ pricing auditor × N batches ┐  parallel, max CONCURRENCY at once,
        ├─ policy auditor  × N batches ┘  each: own prompt, only its batch, 1 call, retry once, then "partial"
        ├─ verifier: re-checks a sample of findings in plain code (independent of the model)
        └─ summariser: per-customer summary from the compact reports only (never transcripts)
"""
import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime

from desk import tools
from desk.llm import ask_model

BATCH = 50                  # orders per subagent
CONCURRENCY = 4             # subagents at the same time
MAX_OUT = 2_000             # output-token budget per subagent call (asked for in the prompt; checked after)

PRICING = """You are a pricing auditor for Meridian Supply Co. For EVERY order line below, compute the expected unit
price: catalog_price, or catalog_price × 0.88 (rounded to the paisa) when qty >= 50 on that line (BLK-1.1, BLK-1.2).
Report ONLY lines where charged_price differs from expected by more than ₹0.01. Reply with JSON only:
{"findings": [{"order_id": "...", "sku": "...", "qty": n, "charged": x, "expected": y, "issue": "short"}]}"""

POLICY = """You are a policy auditor for Meridian Supply Co. Check each order against these rules only:
- SHP-1.2: dispatch (ship_date) more than 1 day after order_date → violation.
- SHP-3.2: an order with hazmat=yes must ship by Gati or Safexpress → otherwise violation.
- SHP-5.2: delivered more than 5 days after promised_date → customer is owed a delay credit (flag it).
- CAN-2.1: status cancelled but ship_date is set → cancelled after shipping, violation.
Skip orders with is_test = 1 (CAN-4). Reply with JSON only:
{"findings": [{"order_id": "...", "customer": "...", "rule": "SHP-1.2", "detail": "short"}]}"""

SUMMARY = """You summarise audit findings by customer for the operations manager. Use only the findings given. For each
customer with findings: number of pricing issues, number of policy issues, the most serious one. Then a 3-line
overall summary. Plain text, short."""


def _orders():
    """The orchestrator's view of the data: compact rows, never the whole database in one prompt."""
    cat = tools._catalog()
    with tools._db() as con:
        names = {r["customer_id"]: r["name"] for r in con.execute("SELECT customer_id, name FROM customers")}
        orders = [dict(r) for r in con.execute("SELECT * FROM orders ORDER BY order_id")]
        items = {}
        for i in con.execute("SELECT order_id, sku, qty, unit_price FROM order_items"):
            items.setdefault(i["order_id"], []).append(dict(i))
    for o in orders:
        o["customer"] = names.get(o["customer_id"], o["customer_id"])
        o["lines"] = [{"sku": i["sku"], "qty": i["qty"], "charged_price": i["unit_price"],
                       "catalog_price": float(cat[i["sku"]]["unit_price"])} for i in items.get(o["order_id"], [])]
        o["hazmat"] = "yes" if any("hazmat=yes" in cat[i["sku"]]["specs"] for i in items.get(o["order_id"], [])) else "no"
    return orders


def _ask_json(system, payload, model_opts):
    r = ask_model(system, payload, **model_opts)
    text = r["text"]
    out = json.loads(text[text.find("{"): text.rfind("}") + 1])
    return out, r.get("input_tokens", 0), r.get("output_tokens", 0)


def _worker(kind, batch_no, orders, folder, model_opts):
    """One subagent: fresh context (only its batch), own prompt, one call, one retry, writes its report to a file."""
    if kind == "pricing":
        rows = [{"order_id": o["order_id"], **l} for o in orders if not o["is_test"] for l in o["lines"]]
        system = PRICING
    else:
        rows = [{k: o[k] for k in ("order_id", "customer", "status", "order_date", "ship_date", "promised_date",
                                   "delivery_date", "carrier", "hazmat", "is_test")} for o in orders]
        system = POLICY
    report = {"agent": kind, "batch": batch_no, "orders": len(orders), "status": "ok", "findings": [],
              "tokens_in": 0, "tokens_out": 0}
    for attempt in (1, 2):
        try:
            out, t_in, t_out = _ask_json(system, json.dumps(rows, ensure_ascii=False), model_opts)
            report["tokens_in"] += t_in
            report["tokens_out"] += t_out
            report["findings"] = out.get("findings", [])
            if t_out > MAX_OUT:
                report["status"] = f"ok, over budget ({t_out} output tokens)"
            break
        except Exception as err:                       # crash / bad JSON / timeout → retry once, then partial
            report["status"] = f"partial: {type(err).__name__}: {str(err)[:120]}"
    (folder / f"{kind}_{batch_no:02d}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False),
                                                         encoding="utf-8")
    return report


def _verify(findings, orders, sample=10):
    """Verifier: re-check pricing findings in plain code. Independent of any model."""
    by_id = {o["order_id"]: o for o in orders}
    checked = []
    for f in findings[:sample]:
        o = by_id.get(f.get("order_id"))
        line = next((l for l in (o or {}).get("lines", []) if l["sku"] == f.get("sku")), None)
        if not line:
            checked.append({**f, "verified": False, "why": "no such order line"})
            continue
        expected = round(line["catalog_price"] * (0.88 if line["qty"] >= 50 else 1), 2)
        real = abs(line["charged_price"] - expected) > 0.01
        checked.append({**f, "verified": real, "why": f"code: charged {line['charged_price']} vs {expected}"})
    return checked


def run(model_opts=None, on_step=print):
    model_opts = model_opts or {}
    start = time.time()
    folder = tools.ROOT / "logs" / "audit" / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    orders = _orders()
    batches = [orders[i:i + BATCH] for i in range(0, len(orders), BATCH)]
    on_step(f"orchestrator: {len(orders)} orders → {len(batches)} batches × 2 auditors, {CONCURRENCY} at a time")

    reports = []
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:          # ⭐ parallel, with a concurrency limit
        jobs = [pool.submit(_worker, kind, n, b, folder, model_opts)
                for n, b in enumerate(batches, 1) for kind in ("pricing", "policy")]
        for job in as_completed(jobs):
            r = job.result()
            reports.append(r)
            on_step(f"  {r['agent']:<8} batch {r['batch']:>2}: {len(r['findings']):>3} findings · "
                    f"{r['tokens_in']:,} in / {r['tokens_out']:,} out · {r['status']}")

    pricing = [f for r in reports if r["agent"] == "pricing" for f in r["findings"]]
    policy = [f for r in reports if r["agent"] == "policy" for f in r["findings"]]
    checked = _verify(pricing, orders, sample=len(pricing))
    on_step(f"verifier: {sum(c['verified'] for c in checked)}/{len(checked)} pricing findings confirmed by code")

    names = {o["order_id"]: o["customer"] for o in orders}
    compact = {"pricing": [{**c, "customer": names.get(c.get("order_id"))} for c in checked if c["verified"]],
               "policy": policy}
    (folder / "blackboard.json").write_text(json.dumps(compact, indent=1, ensure_ascii=False), encoding="utf-8")
    s = ask_model(SUMMARY, json.dumps(compact, ensure_ascii=False), **model_opts)

    t_in = sum(r["tokens_in"] for r in reports) + s.get("input_tokens", 0)
    t_out = sum(r["tokens_out"] for r in reports) + s.get("output_tokens", 0)
    result = {"seconds": round(time.time() - start, 1), "tokens_in": t_in, "tokens_out": t_out,
              "subagents": len(reports), "partial": [f"{r['agent']} {r['batch']}" for r in reports
                                                     if r["status"].startswith("partial")],
              "pricing_confirmed": [c["order_id"] for c in checked if c["verified"]],
              "pricing_rejected_by_verifier": [c["order_id"] for c in checked if not c["verified"]],
              "policy_findings": len(policy), "folder": str(folder.relative_to(tools.ROOT)), "summary": s["text"]}
    (folder / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result
