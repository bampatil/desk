# NOTES.md · Desk build log

Each decision below is one sentence with its reason. The ID links to [DECISIONS.md](DECISIONS.md), which also lists
the alternatives considered.

## Challenge 0: Setup + seed data

The guide has no Challenge 0. This covers its "Seed data (create once, before Challenge 1)" section.

### Decisions
- **Generated vs hand-written:** catalog and orders come from a Python script with a fixed random seed and no API
  calls, so the data is identical on every run and the planted traps are exact. Policies and emails are written by
  hand, because prose and deliberate traps are easier to control that way ([D-005](DECISIONS.md), [D-052](DECISIONS.md)).
- **Self-checking generator:** the script re-reads its own output and `assert`s exactly 10 pricing mismatches and the
  carrier rules, so bad data fails loudly instead of silently ([D-043](DECISIONS.md)).
- **Catalog built for spec matching:** 200 SKUs in 8 categories, with specs as `key=value` pairs including size in
  inches and mm (DN), material, pressure (PN) and thread (BSP/NPT). MS-VLV-0200 is the one true "2 inch brass valve",
  with 5 look-alikes that each differ by one spec ([D-006](DECISIONS.md)–[D-010](DECISIONS.md)).
- **Orders DB shape:** `customers`, `orders`, `order_items` and `staff` tables, with a made-up `customer_id` as key
  because company names are not stable or unique ([D-012](DECISIONS.md), [D-013](DECISIONS.md), [D-040](DECISIONS.md)).
- **One pricing rule everywhere:** 12% bulk discount when one SKU on one line has qty ≥ 50. A "mismatch" is any line
  charged differently, with a ₹0.01 tolerance so legitimate bulk lines are never false alarms
  ([D-016](DECISIONS.md), [D-017](DECISIONS.md), [D-034](DECISIONS.md)).
- **Delays measured against a fixed date:** days late = delivery date (or the fixed "today", 2026-11-28) minus the
  promised date. A fixed date means answers don't change from day to day. Apex orders were planted at exactly 4, 5,
  6 and 9 days to test the "more than 5" boundary from both sides ([D-019](DECISIONS.md), [D-035](DECISIONS.md), [D-036](DECISIONS.md)).
- **Realistic traps:** a test order on a real customer's account, a customer who always wants Blue Dart, hazmat that
  Blue Dart cannot carry, and two returns policies that contradict each other, with only the effective date telling
  them apart ([D-022](DECISIONS.md), [D-023](DECISIONS.md), [D-026](DECISIONS.md), [D-027](DECISIONS.md)).
- **Citable policies:** every policy clause has an ID like `SHP-5.2`, so later answers can be checked against an
  exact clause ([D-028](DECISIONS.md)).
- **No cheating:** the answer key is for grading only; Desk will never index or read it ([D-033](DECISIONS.md)).

### Done when
- [x] `.gitignore`, `.env.example` (no secrets), `.venv`, NOTES.md
- [x] `data/generate_seed.py`: fixed seed, no API calls; re-running gives identical files
- [x] `data/catalog.csv`: 200 products; SKUs `MS-<CAT>-<NNNN>`; specs with size, material, pressure, thread (BSP/NPT); a real 2-inch brass valve + near-identical variants
- [x] `data/orders.db`: 500 orders (MS-10001…MS-10500) incl. MS-10422; Apex orders > 5 days late; 5 test orders; **exactly 10** pricing mismatches (asserted by the script)
- [x] `data/policies/`: 12 docs (returns incl. opened items, warranty, shipping, hazardous goods, bulk pricing, credit terms, refunds ₹5,000 / ₹10,000 …); 10 tables; one contradiction with different effective dates
- [x] `data/emails/`: 30 emails using real customers, order IDs and SKUs; multi-intent, products in words, Hinglish, one fixed-courier customer
- [x] `data/ANSWER_KEY.md`: every trap and every email's correct answer
- [x] PROGRESS.md row 0, commit, tag `ch00`

### Break it
The guide defines no Break it for seed data. Optional checks I can run:

| Experiment | Expected | What happened | Why |
|---|---|---|---|
| Change `SEED = 42` to `43`, run the generator | Still "10 (must be 10)"; different order IDs | | |
| In `scripts/explore.py`, remove the `CASE WHEN qty >= 50` | Many more "mismatches" (legit bulk lines) | | |
| Plant an 11th mismatch by hand in the script | The `assert len(found) == 10` fails | | |
(Restore `SEED = 42` afterwards: ANSWER_KEY.md is written for seed 42.)

## Challenge 1: One call

### Decisions
- **A real command:** `desk ask "…"` is built with Python's built-in `argparse` and installed with
  `pip install -e .`, so it is typed exactly as the guide shows and needs no extra library
  ([D-063](DECISIONS.md), [D-064](DECISIONS.md)).
- **One function for every model call:** `ask_model()` in `desk/llm.py` is the only code that talks to a provider.
  The rest of Desk never knows which model ran ([D-048](DECISIONS.md)).
- **Three providers, one default:** Groq (free) is the default for development. Azure gpt-6.2-sol and Claude Sonnet
  5.5 on AWS Bedrock are available per call with `--provider`, for the final demo only, because hackathon credit is
  about $20 ([D-047](DECISIONS.md), [D-070](DECISIONS.md)–[D-072](DECISIONS.md)).
- **Retries written by us:** the SDK's hidden retries are switched off (`max_retries=0`), so our own loop (3 attempts,
  1 s then 2 s backoff) is visible and testable. Only temporary errors (429, timeout, no connection) are retried; a
  wrong key fails at once ([D-065](DECISIONS.md)).
- **Cost tracked on every call:** each call adds a row to `logs/usage.csv`, priced at list prices. APIs return only
  token counts, so cost = tokens × price. Calls are refused once the $10 cap is reached
  ([D-049](DECISIONS.md), [D-039](DECISIONS.md), [D-073](DECISIONS.md)).
- **Records:** one git branch per challenge, merged and tagged at close
  ([D-069](DECISIONS.md)).

### Done when
- [x] A general question gets a sensible answer ("What does PN16 mean on a valve?" → 16 bar).
- [x] The usage footer appears on every call (model · tokens in/out · latency · est cost).
- [x] A forced failure retries and then fails with a clear message: fake 429, Wi-Fi off (real connection error), and
      **a real 429 from Groq** (see below).

### Testing retries against a real 429, not just a fake one
A fake 429 (`--fake-429`) only proves that our retry loop runs: our own code raises the error before anything reaches
Groq. It does not prove that a **real** rate-limit response from the provider is recognised and retried.

So [scripts/burst_429.py](scripts/burst_429.py) fires 40 small requests **at the same time**, using a thread pool
(`ThreadPoolExecutor`: many threads, each waiting on its own network call), to go over Groq's free-tier
requests-per-minute limit on purpose:

| Outcome (40 parallel requests) | Count |
|---|---|
| Succeeded first try | 18 |
| Got a real 429, waited, retried, succeeded | 13 |
| Still rate-limited after 3 attempts, failed with a clear message | 9 |

Result: real 429s are caught and retried, and when retries run out the user gets one clear error, not a crash.
The 9 failures are expected: 1 s + 2 s of waiting is shorter than Groq's one-minute window.

We also turned Wi-Fi off for a real network failure (`APIConnectionError`): 3 attempts, then a clear error.

### Break it
| Experiment | Expected | What happened | Why |
|---|---|---|---|
| "My name is Bhuvan" → "What is my name?" | Forgets | "I'm not able to see your name" | Each API call is independent; nothing sends the earlier message (→ Ch 2) |
| Long question (800-word valve guide) | Long blank wait | ~10 s blank; footer 7,113 ms, 3,050 output tokens | We print only after the full answer arrives (no streaming); ~3 s Python/SDK startup |
| "What is Meridian's return window for opened items?" | Invents | Said opened items not returnable (right by luck) and "report defects within 7 calendar days" (invented); no 14-day window | Model has never seen our policies; fills gaps with plausible text (→ Ch 4 RAG) |

### Stretch
- Temperature 0, 5 runs: identical slogan every time. Temperature 1, 5 runs: 5 different slogans.
- Short answers still cost ~50 output tokens on gpt-oss: its hidden reasoning counts as output.

### Beyond the guide
- Three providers behind one function, switchable per call (`--provider groq|azure|bedrock`).
- `logs/usage.csv`, `desk usage` totals per provider, and a spend cap checked before every call.
- The real-429 thread-pool test above.

### Numbers (from logs/usage.csv)
- Groq: 15 calls, avg latency 1,205 ms, avg 155 tokens in / 261 out, $0.
- Azure: 1 call, 2,519 ms. Bedrock: 2 calls, avg 2,309 ms. Total est. spend ≈ $0.003.

## Challenge 2: Conversation

### Decisions
- **Structure planned for all 15 challenges, not just this one:** code is grouped by area that will keep growing:
  commands (`cli.py`), model access (`llm.py`), cost (`usage.py`), prompts (`prompts.py`), conversation (`chat.py`),
  with `rag.py`, `tools.py` and `agent.py` reserved for Ch 4–7. Each later challenge has an obvious home and nothing
  needs reshuffling ([D-083](DECISIONS.md)).
- **Readable over clever:** modular means clear sections and small functions, not many tiny files. `llm.py` keeps
  all three providers in one table with one shared calling path; test-only fault injection sits in its own marked
  section so it can't be mistaken for production logic ([D-083](DECISIONS.md), [D-065](DECISIONS.md)).
- **Efficient for chat:** one SDK client per provider is created once and reused across turns instead of per call
  ([D-083](DECISIONS.md)).
- **Streaming without double output:** answers stream token by token; if the connection drops after text is on
  screen, Desk stops with a clear message instead of retrying and printing the answer twice.
- **Window sized by real token counts:** the history limit (3,000 tokens) uses the exact input-token count the
  provider reports after each turn, plus a characters ÷ 4 estimate only for the newest text, so it works the same
  for Groq, Azure and Claude without a tokenizer library ([D-079](DECISIONS.md), [D-080](DECISIONS.md)).
- **Saved chats stay private:** sessions are JSON files in a git-ignored `sessions/` folder, because chats can hold
  customer details ([D-081](DECISIONS.md)). Session names allow only letters, digits, `_` and `-`, so `/save ../x`
  cannot write outside that folder.
- **Saved chats stay on their model:** a session records the provider and model that actually answered, not
  "default", so reloading it after `.env` changes does not silently switch models (found while testing `/save`).
- **Emails can be pasted whole:** a line `"""` starts and the next `"""` ends a multi-line message. A single `"` could
  not be the marker, because in this trade it means inches (`2" valve`) ([D-084](DECISIONS.md)).
- **The first turn is never dropped (stretch):** when the window slides, the first question and its answer stay,
  because turn 1 usually says who the customer is and which order it is about ([D-085](DECISIONS.md)).

### What was built
`desk chat`: memory by resending the history every turn, answers streamed as they arrive, a turn line with tokens
and running totals, `/reset`, `/save <name>`, `/load <name>`, `/quit`.

### Done when
- [x] Follow-ups work: "Name two valve types" → "and what about the second one?" → answered about the globe valve.
- [x] Output visibly streams (text starts within 2–3 s instead of after the whole answer).
- [x] A saved session can be reloaded and continued: `/save test1` → `/quit` → new `desk chat` → `/load test1` →
      "what was the first one?" → "ball valve".

### Break it
| Experiment | Expected | What happened | Why |
|---|---|---|---|
| 5 customer emails → "List the order lines (customer, product, qty) for each email", 5 runs, then load into Python | A neat table every time | Every run used a different format: one 5-column table, sections with bullets, a 6-column table (with an invented 6th email), a 4-column table. Quantities were right every time. `"MS-10463" in text` was **False in 4 of 4 runs** | The model writes for a human reader, not for code. It even used a special hyphen (U+2011) that looks like `-` but is not. Its answer can't be fed to a parser to get a standard format (→ Ch 3 structured outputs) |
| Chat 40 turns, then ask about turn 2 | Forgets after turn 8–9 | The window first dropped turns at turn 11. At the end only 3 turns were left; asked "What was my order number?", Desk said it doesn't have access to order details | As the token window slides, older turns are removed from the history, so Desk has no data about them (parked for Ch 9) |

Evidence: [evidence/ch02/](evidence/ch02/): `breakit1_pilot.txt`, `breakit1_run1..4.txt` (copied exactly from
saved sessions), `breakit2_40turns.txt`. Note: the 4 runs were in one chat without `/reset`, so each run could see its
earlier answers, and the format still drifted.

### Stretch
- First turn pinned when the window slides: the same test now answers "Your order number is MS‑10463" at turn 11,
  after the window had dropped turns.

### Observations
- **The model claims abilities it doesn't have.** With no data or tools, Desk said it could "pull specs, pricing and
  stock from our system" and repeated the claim after being corrected twice; it said "I can look up the
  information" in 4 separate places. The system prompt says "never invent". A prompt rule reduces invention but does
  not prevent it. Real data and tools (Ch 4–6) are the fix.
- **It invents policy that sounds right.** Given a late-delivery email, Desk drafted a reply on its own promising
  "5% for deliveries more than 7 days late". The real rule (SHP-5.2) is more than 5 days, 5% excluding GST, capped
  at ₹2,500. It also invented actions ("I have raised a priority inquiry") and a phone number.
- **Memory has a cost.** Input tokens grow every turn even when the questions stay short (175 → 258 → … → 2,593),
  because the whole history is sent again.
- **Long chats hit the free tier.** Groq allows 8,000 tokens per minute; at ~2,500 tokens per turn, a fast chat
  failed 28 of 41 turns with a real 429. Our 1 s + 2 s retry is too short for a per-minute limit. A failed turn did
  not break the chat: it printed an error and the history stayed clean.

### Numbers (from logs/usage.csv, all of Ch 1–2)
- Groq: 76 calls, 63,260 tokens in, 32,162 out, $0. Azure: 1 call. Bedrock: 2 calls. Total est. spend ≈ $0.003.
