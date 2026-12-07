"""Ch 11: a durable refund workflow (D-144). Code owns the order of steps; the LLM only judges inside a step.

    classify → fetch_order → [policy_check ‖ fraud_check] → route → (approval pause) → execute_refund → notify

Durable = every step's output is saved in data/workflows.db. Run it again with the same run_id and finished
steps are read back instead of redone, so a killed process just continues. Approval is a saved state, not input().
"""
import json
import os
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from desk import tools
from desk.llm import ask_model
from desk.tools import ROOT

DB = ROOT / "data" / "workflows.db"
AUTO_LIMIT, DENY_LIMIT = 5_000, 10_000           # REF-2 limits, incl. GST (refunds.md)
MAX_REVISIONS = 2                                # evaluator-optimiser rounds for the email
ORDER = ["classify", "fetch_order", "checks", "route", "approval", "execute_refund", "notify"]


# --- Storage: three tables ------------------------------------------------------------------------------------
def _db():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript("""
      CREATE TABLE IF NOT EXISTS runs   (run_id TEXT PRIMARY KEY, request TEXT, status TEXT, created TEXT);
      CREATE TABLE IF NOT EXISTS steps  (run_id TEXT, step TEXT, output TEXT, PRIMARY KEY (run_id, step));
      CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, run_id TEXT, at TEXT, step TEXT, status TEXT,
                                         detail TEXT);
      -- the mock payment ledger: the PRIMARY KEY is the idempotency key, so one refund per run, ever
      CREATE TABLE IF NOT EXISTS refunds_paid (idem_key TEXT PRIMARY KEY, run_id TEXT, order_id TEXT,
                                               amount REAL, paid_at TEXT);
    """)
    return con


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _event(run_id, step, status, detail=""):
    """Every state transition is one row: the timeline is just these rows in order."""
    with _db() as con:
        con.execute("INSERT INTO events (run_id, at, step, status, detail) VALUES (?, ?, ?, ?, ?)",
                    (run_id, _now(), step, status, str(detail)[:300]))


def _set_status(run_id, status):
    with _db() as con:
        con.execute("UPDATE runs SET status = ? WHERE run_id = ?", (status, run_id))


def _saved(run_id, step):
    with _db() as con:
        row = con.execute("SELECT output FROM steps WHERE run_id = ? AND step = ?", (run_id, step)).fetchone()
    return json.loads(row["output"]) if row else None


def _step(run_id, name, fn, attempts=3):
    """⭐ The heart of durability: done before → return the saved output; else run with retries, then save."""
    done = _saved(run_id, name)
    if done is not None:
        return done
    for attempt in range(1, attempts + 1):
        _event(run_id, name, "started", f"attempt {attempt}")
        try:
            out = fn()
            break
        except tools.ToolError as err:               # a business error: retrying will not help
            _event(run_id, name, "failed", err)
            raise
        except Exception as err:                     # network, 429, bad JSON: back off and retry
            _event(run_id, name, "retry", err)
            if attempt == attempts:
                raise
            time.sleep(2 ** attempt)
    with _db() as con:
        con.execute("INSERT INTO steps (run_id, step, output) VALUES (?, ?, ?)", (run_id, name, json.dumps(out)))
    _event(run_id, name, "done", json.dumps(out, ensure_ascii=False))
    if os.environ.get("DESK_WF_CRASH_AFTER") == name:   # Done-when test: die right after this step
        print(f"💥 simulated crash after {name}")
        os._exit(1)
    return out


def _json(system, user):
    text = ask_model(system, user, temperature=0)["text"]
    return json.loads(text[text.find("{"): text.rfind("}") + 1])   # bad JSON → exception → _step retries


# --- The steps ------------------------------------------------------------------------------------------------
def classify(request):
    """Prompt chaining, link 1: messy text → fields the next steps can use."""
    return _json("Extract refund request fields. Reply with JSON only: "
                 '{"is_refund": bool, "order_id": "MS-12345 or null", "amount": number or null, "reason": "short"}',
                 request)


def policy_check(c, order):
    """LLM judgement: is this reason refundable under REF-1? Limits are NOT left to the model (code, REF-2)."""
    clauses = tools.search_policies(f"refund {c['reason']}")
    j = _json("You check refund requests against policy. Reply with JSON only: "
              '{"eligible": bool, "clause": "e.g. REF-1.2", "why": "one sentence"}. '
              "Eligible only if a quoted clause covers this reason.",
              json.dumps({"reason": c["reason"], "order_status": order["status"], "days_late": order["days_late"],
                          "clauses": clauses}, ensure_ascii=False))
    return {**j, "sources": [x["citation"] for x in clauses]}


def fraud_check(run_id, c, order):
    """Plain code rules; no model needed."""
    flags = []
    if order["is_test_order"]:
        flags.append("internal test order (CAN-4)")
    if (c.get("amount") or 0) > order["total_incl_gst"]:
        flags.append(f"amount above order total ₹{order['total_incl_gst']:,.2f}")
    with _db() as con:
        earlier = con.execute("SELECT run_id FROM refunds_paid WHERE order_id = ? AND run_id != ?",
                              (order["order_id"], run_id)).fetchall()
    if earlier:
        flags.append(f"order already refunded in {len(earlier)} earlier run(s) (REF-2.1: no split refunds)")
    return {"flags": flags}


def route(c, checks):
    """Routing: code decides, from the checks."""
    amount = c.get("amount") or 0
    if amount <= 0:                                   # cross-check fix: missing/zero/negative → a person decides
        return {"route": "human", "why": "no valid refund amount in the request"}
    if checks["fraud"]["flags"]:
        return {"route": "reject", "why": "; ".join(checks["fraud"]["flags"])}
    if amount > DENY_LIMIT:
        return {"route": "reject", "why": f"above ₹{DENY_LIMIT:,} is not permitted (REF-2)"}
    if amount <= AUTO_LIMIT and checks["policy"]["eligible"]:
        return {"route": "auto", "why": f"eligible ({checks['policy']['clause']}) and up to ₹{AUTO_LIMIT:,} (REF-2)"}
    return {"route": "human", "why": ("not clearly eligible: " + checks["policy"]["why"])
            if not checks["policy"]["eligible"] else f"₹{AUTO_LIMIT:,}–{DENY_LIMIT:,} needs a manager (REF-2)"}


def execute_refund(run_id, order_id, amount):
    """⭐ Exactly once: the idempotency key is the PRIMARY KEY; a second try inserts nothing."""
    key = f"refund:{run_id}"
    with _db() as con:
        cur = con.execute("INSERT OR IGNORE INTO refunds_paid VALUES (?, ?, ?, ?, ?)",
                          (key, run_id, order_id, amount, _now()))
        paid = con.execute("SELECT * FROM refunds_paid WHERE idem_key = ?", (key,)).fetchone()
    return {"idem_key": key, "amount": paid["amount"], "paid_at": paid["paid_at"], "new_payment": cur.rowcount == 1}


def notify(order, outcome):
    """Evaluator-optimiser: write → critique → revise, at most MAX_REVISIONS times. Then a DRAFT (never sent)."""
    facts = json.dumps({"customer": order["customer"], "order_id": order["order_id"], **outcome}, ensure_ascii=False)
    body = ask_model("You write short, polite emails from Meridian Supply Co. customer operations. Use only the facts "
                     "given; amounts in ₹ exactly as given; cite the policy clause; no promises beyond the outcome.",
                     facts, temperature=0)["text"]
    rounds = []
    for _ in range(MAX_REVISIONS):
        review = _json("You review a customer email against the facts. Reply with JSON only: "
                       '{"ok": bool, "problems": ["..."]}. Problems: wrong/missing amount, wrong outcome, '
                       "a promise not in the facts, missing clause, rude tone.",
                       f"FACTS: {facts}\n\nEMAIL:\n{body}")
        rounds.append(review)
        if review.get("ok"):
            break
        body = ask_model("Revise the email to fix every problem listed. Reply with the email only.",
                         f"FACTS: {facts}\nPROBLEMS: {review.get('problems')}\n\nEMAIL:\n{body}",
                         temperature=0)["text"]
    saved = tools.draft_email(order["customer"], f"Your refund request for {order['order_id']}", body)
    return {"draft": saved["saved_as"], "reviews": rounds}


# --- The workflow: a fixed order of steps; safe to call again at any point --------------------------------------
def start(request):
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    with _db() as con:
        con.execute("INSERT INTO runs VALUES (?, ?, ?, ?)", (run_id, request, "running", _now()))
    _event(run_id, "run", "created", request)
    return advance(run_id)


def advance(run_id):
    """Run every step not done yet. Stops at the approval pause. Calling it twice never redoes a finished step."""
    with _db() as con:
        run = con.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if not run:
        raise tools.ToolError(f"No workflow run {run_id}.")
    _set_status(run_id, "running")

    c = _step(run_id, "classify", lambda: classify(run["request"]))
    if not c.get("is_refund") or not c.get("order_id"):
        _set_status(run_id, "not_a_refund")
        _event(run_id, "run", "finished", "not a refund request, or no order ID")
        return status(run_id)
    order = _step(run_id, "fetch_order", lambda: tools.get_order(c["order_id"]))

    def both_checks():                                    # parallelisation: two checks at the same time
        with ThreadPoolExecutor(max_workers=2) as pool:
            p = pool.submit(policy_check, c, order)
            f = pool.submit(fraud_check, run_id, c, order)
            return {"policy": p.result(), "fraud": f.result()}
    checks = _step(run_id, "checks", both_checks)
    r = _step(run_id, "route", lambda: route(c, checks))

    amount, decision = c.get("amount") or 0, r["route"]
    if decision == "human":
        approval = _saved(run_id, "approval")
        if approval is None:                              # ⭐ the pause: save state and leave; no input(), no waiting
            _set_status(run_id, "awaiting_approval")
            _event(run_id, "approval", "waiting", f"₹{amount:,.2f}: {r['why']}")
            return status(run_id)
        decision = "approved" if approval["approved"] else "rejected"
        amount = approval.get("amount") or amount        # the approver may edit the amount

    if decision in ("auto", "approved"):
        paid = _step(run_id, "execute_refund", lambda: execute_refund(run_id, order["order_id"], amount))
        outcome = {"outcome": "refund approved and paid", "amount": paid["amount"], "basis": r["why"]}
    else:
        outcome = {"outcome": "refund not approved", "why": r["why"]}
    _step(run_id, "notify", lambda: notify(order, outcome))
    _set_status(run_id, "finished")
    _event(run_id, "run", "finished", json.dumps(outcome, ensure_ascii=False))
    return status(run_id)


def decide(run_id, approved, amount=None, by="manager"):
    """The approver's answer, arriving minutes or hours later from any process."""
    with _db() as con:
        run = con.execute("SELECT status FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if not run or run["status"] != "awaiting_approval":
        raise tools.ToolError(f"Run {run_id} is not waiting for approval (status: {run and run['status']}).")
    if amount is not None and not 0 < amount <= DENY_LIMIT:
        raise tools.ToolError(f"Approved amount must be above ₹0 and at most ₹{DENY_LIMIT:,} (REF-2).")
    out = {"approved": approved, "amount": amount, "by": by}
    with _db() as con:
        con.execute("INSERT INTO steps VALUES (?, ?, ?)", (run_id, "approval", json.dumps(out)))
    _event(run_id, "approval", "approved" if approved else "rejected",
           f"by {by}" + (f", amount edited to ₹{amount:,.2f}" if amount else ""))
    return advance(run_id)


def status(run_id):
    with _db() as con:
        run = con.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        done = [r["step"] for r in con.execute("SELECT step FROM steps WHERE run_id = ?", (run_id,))]
    return {"run_id": run_id, "status": run["status"], "steps_done": [s for s in ORDER if s in done]}


def timeline(run_id):
    with _db() as con:
        return [dict(r) for r in con.execute("SELECT at, step, status, detail FROM events WHERE run_id = ? "
                                             "ORDER BY id", (run_id,))]


def runs():
    with _db() as con:
        return [dict(r) for r in con.execute("SELECT run_id, status, request FROM runs ORDER BY created DESC")]
