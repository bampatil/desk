"""The harness around the agent loop (Ch 10): rules enforced in code, whatever the model decides.

Hooks the loop calls:
    pre_tool(name, args)   → ("allow" | "deny", reason)   permission gate; "ask" rules ask a human here (D-135, D-137)
    post_tool(name, args, result)                         audit log, one JSON line per tool call (D-138)
    on_stop(answer)        → None | problem text          verify before finishing (D-138)
"""
import json
import os
import re
from datetime import datetime

from desk import guard
from desk.tools import ROOT, ToolError, get_order

POLICY_FILE = ROOT / "permissions.json"
AUDIT_LOG = ROOT / "logs" / "audit.jsonl"
MODES = ("read-only", "ask-on-write", "auto")
OPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "==": lambda a, b: a == b}


def _ask_terminal(question):
    """D-137: a y/N question in the terminal. The run is frozen until someone answers (Ch 10 Break it)."""
    if os.environ.get("DESK_NONINTERACTIVE"):          # web service: approvals go through /approvals, not a prompt
        return False
    try:
        return input(f"\n🔒 {question} Allow? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:                       # no terminal (e.g. run from a script): nobody can say yes
        return False


class Harness:
    def __init__(self, mode=None, ask=_ask_terminal, session=""):
        self.policy = json.loads(POLICY_FILE.read_text(encoding="utf-8"))
        self.mode = mode or self.policy["mode"]
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.writes = set(self.policy["write_tools"])
        self.ask, self.session = ask, session
        self.drafts = []                   # bodies of emails drafted in this run, for the verify hook

    # --- pre-tool: the permission gate ------------------------------------------------------------------------
    def decide(self, name, args):
        """allow / ask / deny for one call, and why. Pure: no human involved (easy to test)."""
        reason = guard.check_call(name, args)              # ⭐ D-147: guardrails first, in every mode
        if reason:
            return "deny", reason
        if name in self.writes and self.mode == "read-only":
            return "deny", "read-only mode: no write tools"
        rule_set = self.policy["tools"].get(name, {})
        for rule in rule_set.get("rules", []):
            value = args.get(rule["arg"])
            if value is not None and OPS[rule["op"]](value, rule["value"]):
                return rule["effect"], rule["why"]
        if "default" in rule_set:
            effect, why = rule_set["default"], rule_set.get("why", "")
            if effect == "ask" and self.mode == "auto":
                return "allow", "auto mode"
            return effect, why
        if name not in self.writes:
            return "allow", "read tool"
        return ("ask", "write tool, ask-on-write mode") if self.mode == "ask-on-write" else ("allow", "auto mode")

    def pre_tool(self, name, args):
        effect, why = self.decide(name, args)
        if effect == "ask":
            ok = self.ask(f"The agent wants to call {name}({json.dumps(args, ensure_ascii=False)}) [{why}].")
            effect, why = ("allow", "a human said yes") if ok else ("deny", "a human said no")
        return effect, why

    # --- post-tool: audit log ---------------------------------------------------------------------------------
    def post_tool(self, name, args, result, decision):
        if name == "draft_email" and decision == "allow":
            self.drafts.append(args.get("body", ""))
        AUDIT_LOG.parent.mkdir(exist_ok=True)
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(guard.redact(json.dumps({"time": datetime.now().isoformat(timespec="seconds"),   # D-147: no PII
                                "session": self.session, "mode": self.mode, "tool": name, "args": args,
                                "decision": decision, "ok": "error" not in result},
                                ensure_ascii=False, default=str)) + "\n")

    # --- on-stop: verify before finishing ---------------------------------------------------------------------
    def on_stop(self, answer):
        """Every order ID in a drafted email must be a real, non-test order. Returns a problem to fix, or None."""
        problems = []
        for body in self.drafts:
            for oid in sorted(set(re.findall(r"MS[-‑]?\d{5}", body))):
                try:
                    if get_order(oid)["is_test_order"]:
                        problems.append(f"{oid} is an internal test order")
                except ToolError:
                    problems.append(f"{oid} does not exist")
        return ("VERIFY FAILED: the drafted email mentions " + "; ".join(problems) +
                ". Draft a corrected email, then finish.") if problems else None
