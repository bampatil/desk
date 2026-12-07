"""Context engineering for the agent loop (Ch 9): decide what goes into each model call.

    meter()      what each step's input tokens were spent on (D-127)
    shrink()     big tool results go to a file; the model gets a preview + handle (D-128)
    compact()    past a threshold, older steps become one summary; the task is kept word for word (D-129)
    Scratchpad   the agent's own notes file, re-read after compaction (D-131)

Switch it all off with DESK_CONTEXT=off (the "before" side of the before/after table).
"""
import json
import os
import uuid
from datetime import datetime

from desk.tools import ROOT, _ask

ON = os.environ.get("DESK_CONTEXT", "on") != "off"
TOOLS_ON_DEMAND = ON and os.environ.get("DESK_TOOLS_ON_DEMAND", "on") != "off"   # separate switch, to measure it
BIG_RESULT_CHARS = 1_500        # D-128
PREVIEW_CHARS = 500
COMPACT_AT_TOKENS = int(os.environ.get("DESK_COMPACT_AT", "15000"))  # D-143 (was 5k, D-129): system prompt + AGENTS.md alone is ~1k
COMPACT_MIN_GAP = 10            # D-143: at least this many steps between compactions (stops thrash)
KEEP_LAST = 4                   # newest messages kept as they are
RESULTS_DIR = ROOT / "logs" / "results"
SCRATCH_DIR = ROOT / "logs" / "scratch"


# --- Budget meter ---------------------------------------------------------------------------------------------
def meter(system, schemas, history, input_tokens):
    """Split the provider's real input-token count by each part's share of the characters sent."""
    chars = {"system": len(system),
             "tools": len(json.dumps(schemas)),
             "results": sum(len(m["content"] or "") for m in history if m["role"] == "tool"),
             "history": sum(len(json.dumps(m, ensure_ascii=False)) for m in history if m["role"] != "tool")}
    total = sum(chars.values()) or 1
    return {part: round(input_tokens * n / total) for part, n in chars.items()}


# --- Tool-result hygiene --------------------------------------------------------------------------------------
def shrink(result, tool_name=""):
    """Small results go into the history as they are. Big ones are saved to a file; the history gets a preview.
    read_result's own output is never shrunk again (that made a loop: chunk → new file → new handle → ...)."""
    text = json.dumps(result, ensure_ascii=False, default=str)
    if not ON or len(text) <= BIG_RESULT_CHARS or tool_name == "read_result":
        return text
    handle = uuid.uuid4().hex[:8]
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{handle}.json").write_text(text, encoding="utf-8")
    return json.dumps({"preview": text[:PREVIEW_CHARS] + " …", "handle": handle, "total_chars": len(text),
                       "note": f"Result too big for the history. Call read_result(handle='{handle}', offset="
                               f"{PREVIEW_CHARS}) to read the rest, {BIG_RESULT_CHARS} characters at a time."},
                      ensure_ascii=False)


def read_result(arguments):
    args = json.loads(arguments or "{}")
    path = RESULTS_DIR / f"{str(args.get('handle', ''))[:8]}.json"
    if not path.exists():
        return {"error": f"No saved result with handle {args.get('handle')!r}."}
    text, offset = path.read_text(encoding="utf-8"), int(args.get("offset", 0))
    return {"text": text[offset:offset + BIG_RESULT_CHARS], "offset": offset,
            "next_offset": offset + BIG_RESULT_CHARS if offset + BIG_RESULT_CHARS < len(text) else None}


# --- Scratchpad -----------------------------------------------------------------------------------------------
class Scratchpad:
    """One notes file per run. The agent writes progress here; it survives compaction."""

    def __init__(self):
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        self.path = SCRATCH_DIR / f"{datetime.now():%Y%m%d-%H%M%S}.md"

    def write(self, arguments):
        self.path.write_text(json.loads(arguments or "{}").get("notes", ""), encoding="utf-8")
        return {"saved": True, "chars": self.path.stat().st_size}

    def read(self, arguments=None):
        return {"notes": self.path.read_text(encoding="utf-8") if self.path.exists() else ""}


def _schema(name, description, properties, required):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}}


SCHEMAS = [
    _schema("read_result", "Read more of a big tool result that was saved to a file (you got a handle instead).",
            {"handle": {"type": "string"}, "offset": {"type": "integer"}}, ["handle", "offset"]),
    _schema("write_notes", "Save your working notes (progress, decisions, items left). Replaces the previous "
            "notes. Keep them short. Update them every few steps on long tasks.",
            {"notes": {"type": "string"}}, ["notes"]),
    _schema("read_notes", "Read your working notes. Do this after the history was summarised.", {}, []),
]


# --- Tools on demand (D-130) ----------------------------------------------------------------------------------
class ToolShelf:
    """The model starts with only search_tools. Its description lists every tool NAME (cheap); the full
    definitions (descriptions + argument schemas, the expensive part) are loaded only when searched for."""

    def __init__(self, all_schemas):
        self.all = {s["function"]["name"]: s for s in all_schemas}
        self.loaded = []                                         # names, in the order they were loaded

    def search_schema(self):
        names = ", ".join(self.all)
        return _schema("search_tools", "Load tools before you use them. Give tool names and/or keywords "
                       f"describing what you need; matching tools become callable from your next step. "
                       f"Available tools: {names}.",
                       {"query": {"type": "string", "description": "Tool names or keywords, e.g. "
                                  "'find_orders delay_credits' or 'stock price'"}}, ["query"])

    def search(self, arguments):
        words = [w.lower() for w in json.loads(arguments or "{}").get("query", "").replace(",", " ").split()]
        scored = []
        for name, s in self.all.items():
            text = f"{name} {s['function'].get('description', '')}".lower()
            score = sum(10 if w == name.lower() else (1 if w in text else 0) for w in words)
            if score:
                scored.append((score, name))
        found = [name for _, name in sorted(scored, reverse=True)[:4]]          # best 4 matches
        for name in found:
            if name not in self.loaded:
                self.loaded.append(name)
        return {"loaded": found, "now_callable": self.loaded} if found else \
               {"error": f"No tool matches. Available tools: {', '.join(self.all)}."}

    def schemas(self):
        return [self.search_schema(), *(self.all[n] for n in self.loaded)]

    def load_if_known(self, name):
        """The model called a tool it never searched for (the provider rejected it). Load it if it exists."""
        if name in self.all and name not in self.loaded:
            self.loaded.append(name)
            return True
        return False


# --- Compaction -----------------------------------------------------------------------------------------------
SUMMARY_SYSTEM = ("You compress an AI agent's working history. Write a compact summary with these headings: "
                  "GOAL (restate it), DONE SO FAR (facts found, with every ID, SKU, amount exactly), DECISIONS, "
                  "OPEN ITEMS (what is still left, in order). No other text.")


def _as_text(m):
    if m["role"] == "tool":
        return f"TOOL RESULT: {(m['content'] or '')[:600]}"
    calls = "; ".join(f"{c['function']['name']}({c['function']['arguments']})" for c in m.get("tool_calls", []))
    return f"{m['role'].upper()}: {m.get('content') or ''} {('CALLS: ' + calls) if calls else ''}".strip()


def compact(history, notes, model_opts):
    """history[0] (the task) stays word for word. The old middle becomes one summary. The newest messages stay,
    starting at an assistant message so a tool result is never separated from the call that asked for it."""
    cut = len(history) - KEEP_LAST
    while cut > 1 and history[cut]["role"] == "tool":
        cut -= 1
    if cut <= 2:
        return None                                              # nothing worth summarising yet
    old = "\n".join(_as_text(m) for m in history[1:cut])
    r = _ask(SUMMARY_SYSTEM, f"TASK: {history[0]['content']}\n\nHISTORY TO COMPRESS:\n{old}", **model_opts)
    summary = {"role": "user", "content": f"[Summary of earlier steps — the original task above still applies "
                                          f"word for word]\n{r['text']}\n\n[Your scratchpad notes]\n{notes or '(none)'}"}
    return [history[0], summary, *history[cut:]], r["input_tokens"], r["output_tokens"]
