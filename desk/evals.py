"""Ch 13: `desk eval` → one scorecard (D-146). Tasks from earlier challenges, 3 kinds of grader, N trials each.

Graders:  code (exact: cited clause / route)  ·  LLM judge (does the answer really answer it?)  ·  refusal/escalation
Every trial is saved as a trace file, so a failed task can be opened and the wrong step pointed at.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from desk import rag, tools, workflow
from desk.llm import ask_model
from desk.prompts import RAG

GOLDEN = [json.loads(l) for l in (tools.ROOT / "data" / "golden.jsonl").read_text(encoding="utf-8").splitlines()][:10]

# Refund routing cases (Ch 11 workflow, run in memory: nothing saved, nothing paid). expected = the route.
ROUTING = [
    {"id": "r01", "request": "Shree Ganesh: overcharged on MS-10006, please refund Rs 1,200", "expected": "auto"},
    {"id": "r02", "request": "Godavari: overcharged on MS-10008, refund Rs 7,000 please", "expected": "human"},
    {"id": "r03", "request": "We were overcharged on MS-10010, refund Rs 15,000 now", "expected": "reject"},
    {"id": "r04", "request": "Refund Rs 2,000 on MS-10051, we were overcharged", "expected": "reject"},       # test order
    {"id": "r05", "request": "Please send me a quote for 20 brass valves", "expected": "not_a_refund"},
    {"id": "r06", "request": "Refund Rs 3,000 on order MS-99999, overcharged", "expected": "escalate"},          # no order
]

JUDGE = """You grade a customer-operations ANSWER to a QUESTION about company policy. Reply with JSON only:
{"pass": bool, "why": "one sentence"}. Pass only if the answer actually answers the question and cites a policy clause."""
BAD_RAG = "Answer in one short sentence. Never mention clause IDs or document names."     # the deliberately bad change


def _qa(task, model_opts):
    prompt = BAD_RAG if os.environ.get("DESK_EVAL_BAD_PROMPT") else RAG
    chunks = rag.search(task["question"])
    context = "\n\n".join(f"[{c['id']}]\n{c['text']}" for c in chunks)
    text = ask_model(prompt, f"CONTEXT:\n{context}\n\nQUESTION: {task['question']}", **model_opts)["text"]
    cited = [c for c in chunks if f"[{c['id']}]" in text or c["id"] in text]   # chunks the answer cites
    # grader 1: code. Fixed after error analysis: answers cite chunk IDs ("refunds.md#2"), not clause IDs, so a
    # pass = the expected clause ID is in the answer OR inside a chunk the answer cites.
    code_pass = any(e in text or any(e in c["text"] for c in cited) for e in task["expected"])
    j = ask_model(JUDGE, f"QUESTION: {task['question']}\n\nANSWER: {text}", **model_opts)["text"]
    try:
        judge = json.loads(j[j.find("{"): j.rfind("}") + 1])                   # grader 2: LLM judge
    except ValueError:
        judge = {"pass": False, "why": "judge reply was not JSON"}
    steps = {"retrieved": [c["id"] for c in chunks], "cited": [c["id"] for c in cited], "answer": text, "judge": judge}
    return {"pass": code_pass and judge.get("pass", False), "code_pass": code_pass,
            "judge_pass": judge.get("pass", False), "steps": steps}


def _route(task, model_opts):
    steps = {}
    try:
        c = steps["classify"] = workflow.classify(task["request"])
        if not c.get("is_refund") or not c.get("order_id"):
            got = "not_a_refund"
        else:
            order = tools.get_order(c["order_id"])
            steps["order"] = {"order_id": order["order_id"], "total": order["total_incl_gst"], "test": order["is_test_order"]}
            checks = steps["checks"] = {"policy": workflow.policy_check(c, order),
                                        "fraud": workflow.fraud_check("eval", c, order)}
            got = workflow.route(c, checks)["route"]
    except tools.ToolError as err:                                             # grader 3: escalate, don't guess
        steps["error"] = str(err)
        got = "escalate"
    steps["route"] = got
    return {"pass": got == task["expected"], "steps": steps}


def run(trials=3, min_pass=0.8, model_opts=None):
    model_opts = model_opts or {}
    folder = tools.ROOT / "logs" / "evals" / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [("qa", t) for t in GOLDEN] + [("route", t) for t in ROUTING]
    def routed(system, user, **k):                       # the workflow's model calls use this run's provider
        if model_opts.get("provider") == "bedrock":
            k.pop("temperature", None)                    # Claude Sonnet 5.5 refuses a temperature setting
        return ask_model(system, user, **{**k, **model_opts})
    workflow.ask_model = routed

    def one(kind, task, n):
        try:
            r = (_qa if kind == "qa" else _route)(task, model_opts)
        except Exception as err:
            r = {"pass": False, "steps": {"crash": f"{type(err).__name__}: {err}"}}
        trace = folder / f"{task['id']}_t{n}.json"
        trace.write_text(json.dumps({"task": task, **r}, indent=1, ensure_ascii=False), encoding="utf-8")
        return task["id"], kind, r, trace.name

    rag.search("warm up")                                 # fix: open the vector store once, before the threads
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda a: one(*a), [(k, t, n) for k, t in jobs for n in range(1, trials + 1)]))

    by_task = {}
    for tid, kind, r, trace in results:
        by_task.setdefault((tid, kind), []).append((r, trace))
    print(f"{'task':<6}{'kind':<7}{'passes':>8}  failed trace")
    for (tid, kind), rs in by_task.items():
        fails = [t for r, t in rs if not r["pass"]]
        print(f"{tid:<6}{kind:<7}{sum(r['pass'] for r, _ in rs):>5}/{len(rs)}  {fails[0] if fails else ''}")
    total = len(results)
    passed = sum(r["pass"] for _, _, r, _ in results)
    always = sum(all(r["pass"] for r, _ in rs) for rs in by_task.values())
    once = sum(any(r["pass"] for r, _ in rs) for rs in by_task.values())
    qa = [r for _, k, r, _ in results if k == "qa"]
    agree = sum(r.get("code_pass") == r.get("judge_pass") for r in qa)
    rate = passed / total
    print(f"\npass rate {passed}/{total} = {rate:.0%} · tasks passing every trial {always}/{len(by_task)}"
          f" · at least once {once}/{len(by_task)}")
    print(f"judge vs code-grader agreement on Q&A: {agree}/{len(qa)} = {agree / max(len(qa), 1):.0%}")
    print(f"traces: {folder.relative_to(tools.ROOT)}")
    (folder / "scorecard.json").write_text(json.dumps({"pass_rate": rate, "always": always, "once": once,
                                                       "tasks": len(by_task), "judge_agreement": agree / max(len(qa), 1),
                                                       "bad_prompt": bool(os.environ.get("DESK_EVAL_BAD_PROMPT"))}),
                                           encoding="utf-8")
    if rate < min_pass:
        print(f"FAIL: pass rate {rate:.0%} is below the {min_pass:.0%} threshold")
        sys.exit(1)                                                  # ⭐ non-zero exit = CI build fails
    print(f"OK: pass rate at or above {min_pass:.0%}")
