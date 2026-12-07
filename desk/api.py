"""Ch 15: Desk as a web service (D-148). Starlette (already installed with MCP) + uvicorn.

    GET  /health                       liveness, no auth
    POST /chat        {message}        SSE stream: one event per agent step, then the answer
    POST /jobs        {kind, request}  background job (kind = audit | refund) → {job_id}
    GET  /jobs/{id}                    status + result
    POST /approvals/{run_id}           webhook for a manager: {approved, amount}
    GET  /memory?customer=...          tenant-scoped long-term memory
    GET  /admin/costs                  per-tenant cost report

Identity: `Authorization: Bearer <key>`; DESK_TENANTS maps key → {tenant, customer, role}. A tenant only sees its own
customer's data. Jobs live in SQLite and are picked up again when the service restarts.
"""
import asyncio
import contextlib
import json
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from dotenv import load_dotenv
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.routing import Route

load_dotenv()
os.environ.setdefault("DESK_NONINTERACTIVE", "1")   # never block a worker on input()
from desk import agent, guard, multiagent, tools, usage, workflow  # noqa: E402

JOBS_DB = tools.ROOT / "data" / "jobs.db"
POOL = ThreadPoolExecutor(max_workers=int(os.environ.get("DESK_WORKERS", "2")))   # the "workers"
DEFAULT_TENANTS = {"dev-apex": {"tenant": "apex", "customer": "Apex Industries", "role": "customer"},
                   "dev-kaveri": {"tenant": "kaveri", "customer": "Kaveri Fabricators", "role": "customer"},
                   "dev-ops": {"tenant": "meridian-ops", "customer": None, "role": "manager"}}
if os.environ.get("DESK_ENV") == "prod" and not os.environ.get("DESK_TENANTS"):
    raise SystemExit("DESK_TENANTS must be set in production: the dev keys are public in the repo.")
TENANTS = json.loads(os.environ["DESK_TENANTS"]) if os.environ.get("DESK_TENANTS") else DEFAULT_TENANTS


def _db():
    con = sqlite3.connect(JOBS_DB, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript("""
      CREATE TABLE IF NOT EXISTS jobs  (job_id TEXT PRIMARY KEY, tenant TEXT, kind TEXT, request TEXT, status TEXT,
                                        result TEXT, created TEXT, updated TEXT);
      CREATE TABLE IF NOT EXISTS costs (tenant TEXT, kind TEXT, tokens_in INT, tokens_out INT, est_cost REAL, at TEXT);
    """)
    return con


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _who(request):
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    return TENANTS.get(key)


def _cost(tenant, kind, t_in, t_out):
    provider = os.environ.get("LLM_PROVIDER", "groq")
    with _db() as con:
        con.execute("INSERT INTO costs VALUES (?, ?, ?, ?, ?, ?)",
                    (tenant, kind, t_in, t_out, usage.est_cost(provider, t_in, t_out), _now()))


# --- Background jobs: state in SQLite, so a restart picks them up again -----------------------------------------
def _run_job(job_id):
    with _db() as con:
        job = con.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        con.execute("UPDATE jobs SET status = 'running', updated = ? WHERE job_id = ?", (_now(), job_id))
    try:
        if job["kind"] == "audit":
            out = multiagent.run(on_step=lambda s: None)
            _cost(job["tenant"], "audit", out["tokens_in"], out["tokens_out"])
        else:                                        # refund: the durable Ch 11 workflow, resumable by itself
            run_id = json.loads(job["result"] or "{}").get("run_id")
            out = workflow.advance(run_id) if run_id else workflow.start(job["request"])
        status = "waiting_approval" if out.get("status") == "awaiting_approval" else "done"
    except Exception as err:                          # a failed job is reported, never lost
        out, status = {"error": f"{type(err).__name__}: {err}"}, "failed"
    with _db() as con:
        con.execute("UPDATE jobs SET status = ?, result = ?, updated = ? WHERE job_id = ?",
                    (status, json.dumps(out, ensure_ascii=False), _now(), job_id))


def resume_unfinished():
    """On start-up: every job that was queued or running when the old process died is started again."""
    with _db() as con:
        ids = [r["job_id"] for r in con.execute("SELECT job_id FROM jobs WHERE status IN ('queued', 'running')")]
    for job_id in ids:
        POOL.submit(_run_job, job_id)
    if ids:
        print(f"resumed {len(ids)} unfinished job(s): {', '.join(ids)}", flush=True)


# --- Endpoints ---------------------------------------------------------------------------------------------------
async def ui(request):                                # simple demo screen; the key is typed in the page
    return HTMLResponse((tools.ROOT / "desk" / "ui.html").read_text(encoding="utf-8"))


async def health(request):
    return JSONResponse({"ok": True})


async def chat(request):
    who = _who(request)
    if not who:
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    message = (await request.json()).get("message", "")
    if who["customer"]:                               # the agent acts with the caller's scope
        message = f"[Caller is {who['customer']}. Only discuss this customer's orders and data.]\n{message}"
    queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def work():
        guard.SCOPE.customer = who["customer"]        # ⭐ tools may only touch this customer (None = staff)
        try:
            run = agent.run(message, on_step=lambda s: loop.call_soon_threadsafe(queue.put_nowait, ("step", s)),
                            mode="ask-on-write")
            _cost(who["tenant"], "chat", run["input_tokens"], run["output_tokens"])
            loop.call_soon_threadsafe(queue.put_nowait, ("answer", run["answer"]))
        except Exception as err:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", f"{type(err).__name__}: {err}"))
        guard.SCOPE.customer = None                   # worker threads are reused: never leak a tenant's scope
        loop.call_soon_threadsafe(queue.put_nowait, ("end", ""))

    POOL.submit(work)

    async def events():                               # SSE: "event: <type>\ndata: <json>\n\n"
        while True:
            kind, data = await queue.get()
            yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            if kind == "end":
                break
    return StreamingResponse(events(), media_type="text/event-stream")


async def submit_job(request):
    who = _who(request)
    if not who:
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    body = await request.json()
    if body.get("kind") not in ("audit", "refund"):
        return JSONResponse({"error": "kind must be audit or refund"}, status_code=400)
    if body["kind"] == "audit" and who["role"] != "manager":
        return JSONResponse({"error": "only Meridian staff can run an audit"}, status_code=403)
    job_id = uuid.uuid4().hex[:10]
    with _db() as con:
        con.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, 'queued', NULL, ?, ?)",
                    (job_id, who["tenant"], body["kind"], body.get("request", ""), _now(), _now()))
    POOL.submit(_run_job, job_id)
    return JSONResponse({"job_id": job_id, "status": "queued"}, status_code=202)


async def get_job(request):
    who = _who(request)
    with _db() as con:
        job = con.execute("SELECT * FROM jobs WHERE job_id = ?", (request.path_params["job_id"],)).fetchone()
    if not who or not job or (job["tenant"] != who["tenant"] and who["role"] != "manager"):
        return JSONResponse({"error": "not found"}, status_code=404)     # 404, not 403: don't confirm it exists
    return JSONResponse({**dict(job), "result": json.loads(job["result"]) if job["result"] else None})


async def approve(request):
    who = _who(request)
    if not who or who["role"] != "manager":
        return JSONResponse({"error": "managers only"}, status_code=403)
    body = await request.json()
    try:
        out = await asyncio.to_thread(workflow.decide, request.path_params["run_id"], bool(body.get("approved")),
                                      body.get("amount"), who["tenant"])
    except tools.ToolError as err:
        return JSONResponse({"error": str(err)}, status_code=409)
    return JSONResponse(out)


async def memory(request):
    who = _who(request)
    if not who:
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    customer = request.query_params.get("customer") or who["customer"]
    def lookup():                                     # blocking SQLite → run in a thread, not on the event loop
        try:
            name = tools._customer_name(customer)
        except tools.ToolError:
            return None
        if who["role"] != "manager" and name != who["customer"]:
            return None                               # ⭐ tenant isolation
        return tools.recall_memory(name)
    found = await asyncio.to_thread(lookup)         # load test fix: p95 713 ms → see NOTES Ch 15
    if not found:
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(found)


async def costs(request):
    who = _who(request)
    if not who or who["role"] != "manager":
        return JSONResponse({"error": "managers only"}, status_code=403)
    with _db() as con:
        rows = con.execute("SELECT tenant, kind, COUNT(*) n, SUM(tokens_in) t_in, SUM(tokens_out) t_out, "
                           "ROUND(SUM(est_cost), 4) usd FROM costs GROUP BY tenant, kind ORDER BY usd DESC").fetchall()
    return JSONResponse([dict(r) for r in rows])


@contextlib.asynccontextmanager
async def _lifespan(app):
    resume_unfinished()                               # a restarted service finishes what the old one started
    yield


app = Starlette(routes=[Route("/", ui), Route("/ui", ui), Route("/health", health), Route("/chat", chat, methods=["POST"]),
                        Route("/jobs", submit_job, methods=["POST"]), Route("/jobs/{job_id}", get_job),
                        Route("/approvals/{run_id}", approve, methods=["POST"]), Route("/memory", memory),
                        Route("/admin/costs", costs)],
                lifespan=_lifespan)
