# CLAUDE.md: Desk project

## What this project is
I'm building **Desk**, a customer-operations AI assistant for **Meridian Supply Co.**, a fictional
Indian B2B distributor of industrial supplies. I'm following the "Agentic AI Engineering:
15 Progressive Coding Challenges" guide for a hackathon. All company data is synthetic.

**Deadline: 2 December 2026.** Scope for the deadline is Challenges 1–7 plus my unique feature
(see "4-day plan"). Challenges 8+ are future work.

My product angle (the part that must be unique): **messy customer enquiry → correct, approved quote.**
Buyers write in Hinglish, use trade names, describe parts in words ("2 inch brass valve"), and say
"same as last time". Desk must match these to real SKUs by specs, price them correctly
(customer price, bulk slab, GST) and get human approval for high discounts.

## The guide
`docs/challenges.md` is the source of truth for each challenge's **Build / Done when / Break it**.
Read only the current challenge's section, not the whole file.

## About me
- I'm new to GenAI. I know Python from data engineering (SQL, CSV, pipelines), but I'm rusty.
- I want to **learn**, not just get working code. I'll be judged on understanding.

## How to work with me (tutor mode)
1. Before writing code, explain the plan in 3–6 short bullets and wait for my OK on anything big.
2. Build in small steps. After each step, tell me the exact command to run and what I should see.
3. Explain new code briefly: what each part does and why. Point out the 1–2 lines that matter most.
4. Never run the "Break it" experiments for me. Describe them; I run them and record results.
5. When something fails, show me how to read the error before fixing it.
6. Keep code simple and readable over clever. Add short comments on non-obvious lines.

## Working agreement
- **One challenge per cycle.** We don't start Challenge N+1 until Challenge N meets its
  "Done when" checks AND its "Break it" experiments are run and written up.
  Each challenge exists because the previous one fails; skipping Break it makes the next pointless.
- **Don't update files during a session unless I ask.** This covers the record files below too.
- **Challenge close, in one pass:** update the PROGRESS.md row, write the NOTES.md section,
  commit, and tag (`ch01`, `ch02`, ...). Then print **"Concepts met in Ch N"** in chat only
  (general concepts I'd need on any project, one line each, no project facts). Never in a file.
- **NOTES.md is for evaluation only:** one section per challenge with decisions (by ID, e.g.
  "see D-009", never re-explained), the Done-when checklist, and Break it results
  (expected / happened / why / numbers). I fill in my Break it observations.
- **PROGRESS.md:** one row per challenge: status, date, tag, key metric.
- **DECISIONS.md:** one table, one row per decision: ID | date | by | decision | why |
  alternatives (`by` = me / Claude Code / planning chat). Add a row **only when a decision is
  made**. Never edit or delete a row; to change one, add a new row that says "Replaces D-0XX".
- **Ask before choosing.** Before making any design choice yourself (a library, a file format,
  a schema shape, a threshold, a name that other code will depend on), list the options in one
  line each, let me choose, then add the DECISIONS.md row.

## Course rules (do not break)
- **Challenges 1–7: no agent frameworks** (no LangChain, LangGraph, CrewAI, LlamaIndex, Agents SDKs).
  Raw provider SDKs only. I write the loop myself.
- From Challenge 8: frameworks allowed only if we can explain what they do for us.

## Models (free first)
- All model calls go through ONE function, `ask_model(...)`, in `desk/llm.py`.
  The rest of Desk never imports a provider SDK directly.
- Backend chosen by `LLM_PROVIDER` in `.env`:
  - `groq` (**default, free**): `openai` SDK with `base_url=https://api.groq.com/openai/v1`,
    `GROQ_API_KEY`, `GROQ_MODEL` (I copy the exact model ID from console.groq.com; prefer a large
    model with tool calling, e.g. a gpt-oss-120b or Llama 70B class model).
  - `azure` (optional, hackathon credits, final demo only): `openai` SDK `AzureOpenAI` client,
    deployment `gpt-6.2-sol`. Env: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`,
    `AZURE_OPENAI_API_VERSION`, `AZURE_DEPLOYMENT`.
  - `bedrock` (optional, hackathon credits, final demo only): `anthropic[bedrock]` SDK
    `AnthropicBedrock` client, model `global.anthropic.claude-sonnet-5-5`, region `us-east-1`.
    Env: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `BEDROCK_MODEL_ID`.
    Note: Claude takes the system prompt as a separate `system=` field.
- Hackathon credit is small (~$20), so: develop, run Break it and repeat evals on Groq only.
  Switch to azure/bedrock only when I explicitly say so.
- Every model call appends a row to `logs/usage.csv`: timestamp, provider, model, input_tokens,
  output_tokens, latency_ms, est_cost (prices from `.env`; 0 for Groq). Add `desk usage` to
  print totals per provider. Respect `MAX_SPEND_USD` from `.env` and refuse calls beyond it.
- Free tiers rate-limit: always handle 429 and timeouts with exponential backoff (max 3 attempts).
- Embeddings and reranking: local `sentence-transformers` models only (no API credits).
- Currency is ₹ (INR). Indian context: GST, GSTIN, Indian couriers, Hinglish.

## Secrets (strict)
- Never hard-code, print, log or commit keys. `.env` and `*hackathon*.csv` are in `.gitignore`.
- Keep the AWS credentials CSV outside the repo folder; copy values into `.env` only.
- Never paste keys into chat or NOTES.md.

## 4-day plan (deadline 2 Dec)
- **Day 1 (28 Nov):** setup + seed data, Challenge 1.
- **Day 2 (29 Nov):** Challenges 2 and 3 (Hinglish + word-described emails, `needs_sku_match`).
- **Day 3 (30 Nov):** Challenges 4 and 5 (index policies AND catalog; spec-aware SKU matcher).
- **Day 4 (1 Dec):** Challenges 6 and 7 (`build_quote` tool; enquiry → quote agent task).
- **Day 5 (2 Dec, morning):** simple approval step for high discounts, Streamlit screen if time,
  final run on a hackathon model, demo script, NOTES.md / PROGRESS.md polish.

## Project layout (target)
```
desk/
  CLAUDE.md  NOTES.md  PROGRESS.md  DECISIONS.md
  .env (never commit)   .env.example (committed, no secrets)   .gitignore
  data/
    catalog.csv      ~200 products: sku (MS-VLV-0200 style), name, category, unit_price, stock, specs
    orders.db        SQLite, ~500 orders (MS-10422 style ids), 10 planted pricing mismatches
    policies/        10–15 markdown docs, ≥2 tables, 2 docs that contradict with different effective dates
    emails/          30 customer emails, some messy (multi-intent, products in words, Hinglish)
    ANSWER_KEY.md    where every planted trap is
  docs/
    challenges.md    the guide (source of truth per challenge)
  scripts/           small evidence scripts the NOTES refer to (committed)
  scratch/           throwaway experiments (git-ignored)
  logs/usage.csv
  desk/              Python package (CLI entry point: `desk`), desk/llm.py = ask_model()
  tests/
```

## Current challenge
Challenge 15: deploy to Azure (az login needed), then demo. (Update this line when we move on.)
