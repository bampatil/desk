# PROGRESS.md · Desk

Deadline: **2 Dec 2026**. In scope: Ch 0–7 + unique feature (enquiry → approved quote).
Status values: `todo` · `in progress` · `done` (Done-when met AND Break it written up in NOTES.md)

| #  | Challenge                     | Status | Date | Tag    | Key metric (fill in)                          |
|----|-------------------------------|--------|------|--------|-----------------------------------------------|
| 0  | Setup + seed data             | done   | 30 Nov | ch00   | 200 SKUs, 500 orders, 10 mismatches, 12 policies, 30 emails |
| 1  | One call                      | done   | 30 Nov | ch01   | avg latency 1205 ms (groq), tokens/call 155 in · 261 out |
| 2  | Conversation                  | done   | 1 Dec | ch02   | max 2,593 tokens in (window 3,000); turn-2 recall: no (yes with first turn pinned); 5 formats in 5 runs |
| 3  | Structured outputs            | done   | 2 Dec | ch03   | valid 100% (30/30) ; field accuracy 98% ; fake SKUs 0 ; 4 models 95–96% |
| 4  | Naive RAG                     | done   | 3 Dec | ch04   | correct citation 5/5 answerable ; out-of-scope → "not in the documents" ; retrieval ~70% (6 questions) |
| 5  | Advanced RAG, measured        | done   | 3 Dec | ch05   | recall@5 0.78 → 0.97 ; MRR 0.62 → 0.88 ; exact SKU 4/4 ; faithful 40/40 after spot check |
| 6  | Tool calling                  | done   | 3 Dec | ch06   | 3/3 Done-when ; 13/13 direct tool checks ; Apex task: 0 tool calls (needs a loop) |
| 7  | Agent loop                    | done   | 4 Dec | ch07   | Apex task 7 steps, 22k tokens, matches answer key ; budget stop reports progress ; plan tool: no gain |
| U  | Unique: enquiry → quote       | todo   |      | demo   | quotes correct ___/10 ; minutes saved ___     |
| 8  | MCP                           | done   | 6 Dec | ch08   | same server: agent + Claude Code ; auth 5/5 ; 46 tools = 4,539 tok for "hi" (10 tools: 1,463) |
| 9  | Context + memory              | done   | 6 Dec | ch09   | 60 steps flat ~5k/step (before 4.7k→12.6k) ; Blue Dart recalled ; input −36% but cost +46% (compaction) |
| 10 | Harness                       | done   | 7 Dec | ch10   | gate stops cancel ; sandbox 6/6 ; kill+resume 62 steps ; skill 3 steps/7k tok vs 7/29k without ; refund 0/10 called |
| 11 | Durable workflows             | done   | 7 Dec | ch11   | crash+resume → refund paid once ; 10/10 same step order ; edit amount ✓ ; 500-order agent audit: budget stop at 9 steps |
| 12 | Multi-agent                   | done   | 7 Dec | ch12   | 10/10 mismatches (verified in code) ; policy 172/172 ; 85 s vs 74 s (single unfinished) ; cost 2.6× |
| 13 | Evals + observability         | done   | 7 Dec | ch13   | scorecard 56% → 100% (grader fix) ; bad prompt 38% → exit 1 ; judge/code agreement 100% |
| 14 | Security + guardrails         | done   | 7 Dec | ch14   | attack success 4/10 → 0/10 ; benign 2/3 (isolation bug) ; PII in traces 0/11 |
| 15 | Production capstone           | done   | 7 Dec | ch15   | p95 713 → 283 ms ; failover ✓ ; job survives kill -9 ; tenant 404s ; gate blocks bad release ; live on Azure Container Apps |

## Spend
| Provider | Calls | Tokens in | Tokens out | Est. cost |
|----------|-------|-----------|------------|-----------|
| groq     | 444   | 721,505   | 142,808    | $0        |
| azure    | 17    | 15,482    | 3,280      | $0.0646   |
| bedrock  | 518   | 2,343,574 | 268,353    | $5.9606   |
(From `desk usage`, after Ch 10.)
