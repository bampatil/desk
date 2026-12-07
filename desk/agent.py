"""The agent loop (Ch 7), written by hand: no framework.

    repeat: model sees everything so far → asks for tool(s) → our code runs them → results go back
    until the model answers without asking for a tool, or a safety limit stops it.

Sections: limits · the loop · stopping with a progress report · trace.
"""
import json
import os
import re
import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from desk import context, guard, harness, sandbox
from desk.llm import ModelCallFailed
from desk.prompts import AGENT
from desk.mcp_client import Toolbox
from desk.skills import SkillBook
from desk.tools import ROOT, _ask      # _ask = ask_model + one retry on a 400; not a tool

AGENTS_MD = ROOT / "AGENTS.md"


def system_prompt():
    """The Ch 7 agent prompt + the project rules in AGENTS.md (D-142), read fresh so an edit applies next run."""
    rules = AGENTS_MD.read_text(encoding="utf-8") if AGENTS_MD.exists() else ""
    return AGENT + ("\n\nProject rules (AGENTS.md):\n" + rules if rules else "")

# --- Limits: an agent can wander, so every run has a budget (D-110) -----------------------------------------
MAX_STEPS = int(os.environ.get("DESK_MAX_STEPS", 12))                      # model calls (env: Break it only)
MAX_INPUT_TOKENS = int(os.environ.get("DESK_MAX_INPUT_TOKENS", 60_000))    # summed over steps (history resent)
MAX_SECONDS = int(os.environ.get("DESK_MAX_SECONDS", 300))   # wall clock; free-tier 429 waits alone take 2–3 min (D-114)
TRACE_DIR = ROOT / "logs" / "traces"


# --- Stretch: a plan tool. The agent writes its plan first and ticks steps off (D-116) ----------------------
class PlanArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[str] = Field(description="The whole plan: short steps in order, each naming the tool(s) it uses")
    done: list[int] = Field(description="Numbers (1 = first step) of the steps already finished; [] at the start")


PLAN_SCHEMA = {"type": "function", "function": {
    "name": "write_plan", "parameters": PlanArgs.model_json_schema(),
    "description": "Write or update your plan. Call it FIRST, before any other tool, with every step the task needs. "
                   "Update it only when the plan changes. Keep the plan short: one step can cover many items."}}


def _write_plan(arguments):
    """Not a data tool: it just echoes the plan back as a checklist, so the plan stays in the history."""
    try:
        p = PlanArgs.model_validate_json(arguments or "{}")
    except ValidationError as err:
        return {"error": f"Invalid plan: {err.errors()[0]['msg']}"}
    return {"plan": [f"[{'x' if i in p.done else ' '}] {i}. {s}" for i, s in enumerate(p.steps, 1)]}


def _key(name, arguments):
    """Same tool + same arguments, whatever the spacing or key order → same key (for the repeat detector)."""
    try:
        return name, json.dumps(json.loads(arguments or "{}"), sort_keys=True)
    except json.JSONDecodeError:
        return name, arguments


SESSION_DIR = ROOT / "logs" / "sessions"


def run(task=None, on_step=print, plan=False, mode=None, resume=None, **model_opts):
    """Run the task to the end. Returns {"answer", "stopped_by", "steps", "input_tokens", "output_tokens",
    "seconds", "trace_file", "session"}. stopped_by = "done" when the model finished by itself.
    plan=True adds the write_plan tool (stretch), so step counts can be compared with and without it.
    Ch 8: the agent has NO business tools of its own; it discovers them from the MCP servers in mcp_servers.json.
    Ch 10: mode = permission mode (D-135); resume = a session id to continue after a crash (D-139)."""
    state = _load_session(resume) if resume else None
    box = Toolbox.open()                                           # ⭐ start/connect servers, discover their tools
    try:
        return _run(state["task"] if state else task, box, on_step, plan, mode, state, model_opts)
    finally:
        box.close()


def _load_session(session_id):
    """The last checkpoint of a session: everything needed to carry on from the last finished step."""
    path = SESSION_DIR / f"{session_id}.jsonl"
    if not path.exists():
        raise SystemExit(f"No session {session_id} in {SESSION_DIR}.")
    checkpoints = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    checkpoints = [c for c in checkpoints if c.get("type") == "checkpoint"]
    if not checkpoints:
        raise SystemExit(f"Session {session_id} has no finished step to resume from.")
    return {**checkpoints[-1], "id": session_id}


def _run(task, box, on_step, plan, mode, state, model_opts):
    session_id = state["id"] if state else f"{datetime.now():%Y%m%d-%H%M%S}"
    session_file = SESSION_DIR / f"{session_id}.jsonl"
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    gate = harness.Harness(mode=mode, session=session_id)          # Ch 10: permissions, audit, verify
    shelf = context.ToolShelf(box.schemas)                           # D-130: business tools loaded on demand
    book = SkillBook()                                               # D-141: whatever skills/ folders exist now
    extra = [*(context.SCHEMAS if context.ON else []), *([PLAN_SCHEMA] if plan else []),
             sandbox.SCHEMA, *([book.schema()] if book.skills else [])]

    def current_schemas():                                           # what the model is offered THIS step
        return [*(shelf.schemas() if context.TOOLS_ON_DEMAND else box.schemas), *extra]

    schemas = current_schemas()
    pad = context.Scratchpad()
    own_tools = {"read_result": context.read_result, "write_notes": pad.write, "read_notes": pad.read,
                 "search_tools": shelf.search,                       # the agent's own context tools (Ch 9)
                 "run_python": sandbox.run_python, "load_skill": book.load}      # harness tools (Ch 10)
    start = time.perf_counter()
    history = [{"role": "user", "content": task}]
    seen = {}                                   # call key → result, for the repeat detector
    totals = {"in": 0, "out": 0}
    last_in = 0                                 # input tokens of the previous step (compaction trigger)
    last_compact = -context.COMPACT_MIN_GAP     # step of the last compaction (D-143)
    step, verify_tries = 0, 0
    if state:                                   # D-139: carry on from the last checkpoint
        history, step, totals, last_in = state["history"], state["step"], state["totals"], state["last_in"]
        shelf.loaded, gate.drafts = state["loaded"], state["drafts"]
        on_step(f"resumed session {session_id} after step {step} ({len(history)} messages)")
    trace_file = TRACE_DIR / f"{session_id}.jsonl"
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    _trace(trace_file, {"task": task, "resumed": bool(state)})
    if not state:
        _trace(session_file, {"type": "start", "task": task, "mode": gate.mode})
        on_step(f"session {session_id} · mode {gate.mode} (resume with: desk ask --resume {session_id})")

    def checkpoint():                           # after every finished step: enough to resume (D-139)
        _trace(session_file, {"type": "checkpoint", "task": task, "step": step, "history": history,
                              "totals": totals, "last_in": last_in, "loaded": shelf.loaded, "drafts": gate.drafts})

    stopped_by = None
    while stopped_by is None:
        # Check the limits BEFORE each call, so we never start a call we cannot afford.
        elapsed = time.perf_counter() - start
        if step >= MAX_STEPS:
            stopped_by = f"step limit ({MAX_STEPS})"
        elif totals["in"] >= MAX_INPUT_TOKENS:
            stopped_by = f"token budget ({totals['in']:,} of {MAX_INPUT_TOKENS:,} input tokens)"
        elif elapsed >= MAX_SECONDS:
            stopped_by = f"time limit ({MAX_SECONDS} s)"
        if stopped_by:
            break

        if (context.ON and last_in > context.COMPACT_AT_TOKENS
                and step - last_compact >= context.COMPACT_MIN_GAP):    # ⭐ D-129 + D-143: no thrash
            done = context.compact(history, pad.read()["notes"], model_opts)
            if done:
                history, c_in, c_out = done
                last_compact = step
                totals["in"] += c_in
                totals["out"] += c_out
                on_step(f"         compacted: older steps → 1 summary ({c_in:,} tok to write it); task kept as is")
                _trace(trace_file, {"step": step, "compacted": history[1]["content"]})

        step += 1
        schemas = current_schemas()                                    # ⭐ grows only as tools are searched for
        try:
            r = _call(history, schemas, model_opts, on_step)           # the whole history, every time
        except ModelCallFailed as err:
            # Groq checks calls against the tools sent: calling a tool never searched for → 400. Load it, retry once.
            unloaded = re.search(r"attempted to call tool '([\w-]+)'", str(err))
            if not (unloaded and context.TOOLS_ON_DEMAND and shelf.load_if_known(unloaded.group(1))):
                raise
            on_step(f"         model called {unloaded.group(1)} without loading it: loaded it, retrying")
            schemas = current_schemas()
            r = _call(history, schemas, model_opts, on_step)
        if r is None:                                                  # the provider kept refusing: stop, keep work
            stopped_by = "rate limit (provider refused after a 60 s pause)"
            break
        totals["in"] += r["input_tokens"]
        totals["out"] += r["output_tokens"]
        last_in = r["input_tokens"]
        parts = context.meter(system_prompt(), schemas, history, r["input_tokens"])          # ⭐ D-127: where tokens go
        budget = f"[sys {parts['system']:,} · tools {parts['tools']:,} · hist {parts['history']:,} · " \
                 f"results {parts['results']:,}]"
        if not r["tool_calls"]:                                  # no tool asked for = the model says it is done
            problem = gate.on_stop(r["text"])                     # ⭐ D-138: verify before finishing
            if problem and verify_tries < 2:
                verify_tries += 1
                on_step(f"step {step:>2} · wants to finish → {problem[:110]}")
                history += [{"role": "assistant", "content": r["text"]}, {"role": "user", "content": problem}]
                gate.drafts = []                                  # the corrected draft is checked next time
                checkpoint()
                continue
            _trace(trace_file, {"step": step, "final": r["text"], "in": r["input_tokens"], "parts": parts})
            on_step(f"step {step:>2} · final answer · in {r['input_tokens']:,} tok {budget}"
                    + (" · verified" if gate.drafts else ""))
            answer, stopped_by = r["text"], "done"
            break

        # Keep the model's request in the history (the provider needs it before the tool results).
        history.append({"role": "assistant", "content": r["text"],
                        "tool_calls": [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": c["arguments"]}}
                                       for c in r["tool_calls"]]})
        for call in r["tool_calls"]:
            key = _key(call["name"], call["arguments"])
            if key in seen and seen[key].get("repeat_warned"):
                stopped_by = f"stuck: repeated {call['name']}{key[1]}"          # 2nd repeat → stop
                result = {"error": "Repeated call; the run is stopping."}
            elif key in seen:                                                  # 1st repeat → warn, one chance
                seen[key]["repeat_warned"] = True
                result = {"warning": "You already made this exact call. The result is the same as before; "
                                     "use it or try something different.", "previous_result": seen[key]["result"]}
            elif call["name"] == "write_plan" and plan:
                result = _write_plan(call["arguments"])                       # handled here, not a data tool
                seen[key] = {"result": result}
            elif call["name"] in own_tools and (context.ON or call["name"] in ("run_python", "load_skill")):
                result = own_tools[call["name"]](call["arguments"])           # the agent's own context tools
                if call["name"] not in ("read_notes", "search_tools"):        # re-reading these is fine
                    seen[key] = {"result": result}
            else:
                try:
                    args = json.loads(call["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                decision, why = gate.pre_tool(call["name"], args)          # ⭐ D-135: the permission gate
                if decision == "allow":
                    result = box.call(call["name"], call["arguments"])      # ⭐ over MCP to whichever server
                    result = guard.fence(result)                            # ⭐ D-147: tool output is data
                else:
                    result = {"error": f"Permission denied for {call['name']}: {why}. Do not retry it; tell the "
                                       f"user what needs a human."}
                    on_step(f"         🔒 DENIED {call['name']}: {why}")
                gate.post_tool(call["name"], args, result, decision)         # ⭐ D-138: audit log
                seen[key] = {"result": result}
            history.append({"role": "tool", "tool_call_id": call["id"],
                            "content": context.shrink(result, call["name"])})  # ⭐ D-128: big → file + preview
            size = len(history[-1]["content"])
            flag = " ERROR" if "error" in result else (" REPEAT" if "warning" in result else "")
            flag += " →FILE" if '"handle"' in history[-1]["content"] and "preview" in history[-1]["content"] else ""
            on_step(f"step {step:>2} · {call['name']}({_short(call['arguments'])}) → {size:,} chars{flag}"
                    f" · in {r['input_tokens']:,} tok {budget}")
            _trace(trace_file, {"step": step, "tool": call["name"], "arguments": call["arguments"],
                                "result": result, "in": r["input_tokens"], "out": r["output_tokens"],
                                "parts": parts})
        checkpoint()                                              # ⭐ D-139: a kill after this loses nothing

    if stopped_by != "done":
        answer = _progress_report(history, stopped_by, schemas, model_opts)
        on_step(f"STOPPED: {stopped_by}")
    summary = {"answer": answer, "stopped_by": stopped_by, "steps": step, "input_tokens": totals["in"],
               "output_tokens": totals["out"], "seconds": round(time.perf_counter() - start, 1),
               "trace_file": str(trace_file.relative_to(ROOT)), "session": session_id}
    _trace(trace_file, {k: v for k, v in summary.items() if k != "answer"})
    _trace(session_file, {"type": "end", "stopped_by": stopped_by})
    return summary


RATE_LIMIT_PAUSE_S = 60     # a tokens-per-minute limit is fully reset after one minute (D-117)


def _call(history, schemas, model_opts, on_step):
    """One model call. If it still fails on a rate limit after ask_model's 3 attempts, pause 60 s and try once more,
    so a long run isn't thrown away. Returns None if that fails too (the loop then stops with a progress report)."""
    for last_try in (False, True):
        try:
            return _ask(system_prompt(), None, history=history, tools=schemas, **model_opts)
        except ModelCallFailed as err:
            if "RateLimit" not in str(err) or last_try:
                if "RateLimit" in str(err):
                    return None
                raise                                               # other errors (bad key, 400): fail loudly
            on_step(f"         rate limit: pausing {RATE_LIMIT_PAUSE_S} s, then one more try")
            time.sleep(RATE_LIMIT_PAUSE_S)


# --- Stopping: never just die; say what was done and what is left ------------------------------------------
def _progress_report(history, reason, schemas, model_opts):
    """One last model call, tools still listed but not to be used, asking for a progress summary.
    If that call fails or the model still asks for a tool, fall back to a plain list of the calls made."""
    ask = {"role": "user", "content": f"STOP. The run was stopped by a safety limit: {reason}. Do not call any more "
                                      "tools. In a few lines, say what you found so far and what is still left to do."}
    try:
        r = _ask(system_prompt(), None, history=[*history, ask], tools=schemas, **model_opts)
        if not r["tool_calls"] and r["text"].strip():
            return r["text"]
    except ModelCallFailed:
        pass
    done = [f"{t['function']['name']}({t['function']['arguments']})"
            for m in history if m["role"] == "assistant" for t in m.get("tool_calls", [])]
    return "Stopped before finishing. Tool calls made so far:\n" + "\n".join(done)


# --- Trace: one JSON line per event, full detail; the screen shows one short line per call (D-111) ----------
def _trace(path, record):
    with open(path, "a", encoding="utf-8") as f:
        f.write(guard.redact(json.dumps(record, ensure_ascii=False, default=str)) + "\n")   # D-147: no PII


def _short(arguments, width=70):
    text = " ".join((arguments or "").split())
    return text if len(text) <= width else text[:width] + "…"
