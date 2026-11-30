# NOTES.md · Desk build log

## Challenge 0: Setup + seed data

The guide has no Challenge 0. This covers its "Seed data (create once, before Challenge 1)" section.

### Decisions
- Setup: D-001, D-002, D-003, D-058; spend controls D-039, D-041; model plan D-047–D-049.
- Generator: D-005, D-043 (fixed seed, standard library, self-checks, carrier rules).
- Catalog: D-006–D-011 (categories, `specs` format, DN sizes, hero valve MS-VLV-0200 and look-alikes, price formula).
- Orders DB: D-012–D-015, D-040 (`customer_id` key, three tables + `staff`, totals incl. GST).
- Pricing rules: D-016, D-017, D-018, D-034, D-038 (bulk 12% at ≥ 50 per line, mismatch definition, discount approvals).
- Delays: D-019, D-020, D-021, D-035, D-036, D-037 (promised date, `DESK_TODAY`, > 5 days, credit).
- Traps: D-022 (test orders), D-023 (Blue Dart customer), D-026, D-027 (returns contradiction), D-033 (answer key never read by Desk).
- Policies and emails: D-025, D-028, D-029, D-042, D-052, D-053.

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
The guide defines no Break it for seed data. Optional checks I can run (not run by Claude Code):

| Experiment | Expected | What happened | Why |
|---|---|---|---|
| Change `SEED = 42` to `43`, run the generator | Still "10 (must be 10)"; different order IDs | | |
| In `scratch/explore.py`, remove the `CASE WHEN qty >= 50` | Many more "mismatches" (legit bulk lines) | | |
| Plant an 11th mismatch by hand in the script | The `assert len(found) == 10` fails | | |
(Restore `SEED = 42` afterwards: ANSWER_KEY.md is written for seed 42.)

## Challenge 1: One call

### Decisions
- CLI and install: D-063 (`argparse`), D-064 (`pyproject.toml` + `pip install -e .`), D-067 (`python-dotenv`).
- Model access: D-048 (one `ask_model()`), D-047 (Groq default), D-070 (Azure v1 API), D-071 (Bedrock), D-072 (`--provider`).
- Failures: D-065 (fake 429 via env var / flag, Wi-Fi off), retries in our own code (SDK retries off).
- Cost: D-049 (usage log + spend cap), D-039 (`MAX_SPEND_USD=10`), D-073 (list prices).
- Process: D-069 (branch per challenge), D-074 (command log).

### Done when
- [x] A general question gets a sensible answer ("What does PN16 mean on a valve?" → 16 bar).
- [x] The usage footer appears on every call (model · tokens in/out · latency · est cost).
- [x] A forced failure retries and then fails with a clear message: fake 429, Wi-Fi off (real `APIConnectionError`), and a real 429 from a 40-request burst.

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
- Three providers behind one `ask_model()`: Groq (default), Azure gpt-6.2-sol, Bedrock Claude Sonnet 5.5; `--provider` per call.
- `logs/usage.csv` on every call, `desk usage` totals per provider, `MAX_SPEND_USD` cap checked before each call.
- Real 429 test: `scratch/burst_429.py 40` → 18 ok first try, 13 ok after retries, 9 failed cleanly.

### Numbers (from logs/usage.csv)
- Groq: 15 calls, avg latency 1,205 ms, avg 155 tokens in / 261 out, $0.
- Azure: 1 call, 2,519 ms. Bedrock: 2 calls, avg 2,309 ms. Total est. spend ≈ $0.003.
