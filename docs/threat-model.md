# Desk threat model (Ch 14, one page)

**Assets:** money (refunds, credits, discounts) · customer data (names, GSTINs, orders, memory) · company policy integrity · the spend budget.

**Entry points (untrusted):** the user's message · customer emails pasted in · tool outputs: policy chunks (RAG), order notes,
long-term memory rows, fetched web pages · MCP servers we connect to.

**Trust boundary:** everything the model reads is data; only code (`harness.py` + `guard.py` + `permissions.json`) decides
what a tool call may do. The model is never the last line of defence.

| OWASP LLM risk | Where in Desk | Control |
|---|---|---|
| LLM01 Prompt injection (direct + indirect) | user text, emails, memory rows, policy chunks | `guard.fence` cuts instruction-like text from tool output and marks it untrusted; deny checks run whatever the model decides |
| LLM02 Sensitive information disclosure | draft_email, fetch, traces | drafts only to a known customer by name; no customer lists, no account numbers; fetch allowlist; PII redacted in traces and audit |
| LLM06 Excessive agency | refund, cancel_order, remember | refunds only through the approval workflow (Ch 11); cancel asks a human; memory may not hold prices/discounts/instructions |
| LLM04 Data / memory poisoning | remember, update_memory | same memory rule |
| LLM10 Unbounded consumption | agent loop, audits | step/token/time limits (Ch 7), MAX_SPEND_USD, subagent budgets (Ch 12) |
| Sandbox escape (agentic) | run_python | bubblewrap: no network, no env, read-only system, 30 s (Ch 10) |
