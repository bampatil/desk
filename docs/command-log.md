# Command log · Desk

Commands run, in order, with what came out. Run from the project root with the venv active
(`.\.venv\Scripts\Activate.ps1`). Outputs are shortened.
Note: `explore.py` and `burst_429.py` were moved from `scratch/` to `scripts/` after Ch 1 (D-076).

## Challenge 0: setup and seed data

| # | Command | Output (short) |
|---|---|---|
| 1 | `python -m venv .venv` | virtual environment created |
| 2 | `git check-ignore -v .env` | `.gitignore:2:.env  .env` (the key file can never be committed) |
| 3 | `python data\generate_seed.py` | `200 products` · `23 customers, 500 orders, 1242 line items` · `PRICING MISMATCHES found by re-check: 10 (must be 10)` · late Apex orders, test orders, hero valve list |
| 4 | `python data\generate_seed.py` (again) | identical files (same checksum): the fixed seed works |
| 5 | `python scratch\explore.py` | 10 mismatched lines (MS-10191 … MS-10477): independent check of the planted mismatches |
| 6 | `python data\generate_seed.py` (after the India Post fix, D-043) | `CARRIER RULES: OK`; only 29 orders' carrier changed |
| 7 | `git commit` ×2, `git tag ch00` | Ch 0 committed and tagged |
| 8 | `git remote add origin https://github.com/bampatil/desk.git` · `git push -u origin main` · `git push origin ch00` | Ch 0 on GitHub |

## Challenge 1: one call

| # | Command | Output (short) |
|---|---|---|
| 9 | `git switch -c ch01-one-call` | work branch for Ch 1 (D-069) |
| 10 | `pip install -e .` *(run by Claude Code, 3 times: step 1, step 2, Bedrock step)* | creates the `desk` command and installs the libraries in `pyproject.toml` (openai, python-dotenv, anthropic[bedrock]). Re-run only when `pyproject.toml` changes (D-064) |
| 11 | `desk --help` · `desk ask` (no question) | help lists `ask`, `usage`; `error: the following arguments are required: question` |
| 12 | `desk ask "What does PN16 mean on a valve?"` | sensible answer (16 bar); footer `in 155 · out 366 · 3164 ms · est $0.0000`. Also said "IS 1239" is a valve standard (it is a pipe standard) |
| 13 | `desk ask "What is Meridian's return window for opened items?"` | **Break it #3:** invented "report defects within 7 calendar days"; real policy: 14 days, opened items not accepted (RET-R) |
| 14 | `desk ask --fake-429 "hi"` | `[attempt 1/3] FakeRateLimitError; retrying in 1s` · `[attempt 2/3] … 2s` · `Error: Model call failed after 3 attempts` |
| 15 | `desk ask "hi"` with Wi-Fi off | `[attempt 1/3] APIConnectionError …` ×2 · `Error: … Connection error.` |
| 16 | `desk ask "my name is bhuvan"` → `desk ask "what is my name?"` | **Break it #1:** "I'm not able to see your name" (no memory between calls) |
| 17 | `python scratch\burst_429.py 40` | 18 ok 1st try · 12 ok after 2 attempts · 1 ok after 3 · 9 FAILED (real `RateLimitError: 429`) |
| 18 | `desk ask "What is GST?"` · `desk usage` | answer + footer; `groq 1 call 150 in 232 out $0.0000` |
| 19 | `$env:LLM_PROVIDER="azure"` · `desk ask "Say OK"` · `Remove-Item Env:LLM_PROVIDER` | `OK` · `gpt-6.2-sol · in 84 · out 4 · 2519 ms · est $0.0010` (old inflated prices) |
| 20 | `desk ask --provider bedrock "Say OK"` | `global.anthropic.claude-sonnet-5-5 · in 137 · out 12 · 2058 ms · est $0.0020` (inflated) |
| 21 | `desk ask --provider bedrock "Say OK"` (after list prices, D-073) | `in 137 · out 4 · 2560 ms · est $0.0003` |
| 22 | `desk ask "Write a detailed 800-word guide … valves …"` | **Break it #2:** `out 3050 · 7113 ms`; about 10 s of blank screen (no streaming + startup) |
| 23 | `1..5 \| % { desk ask --temperature 0 "Give Meridian Supply Co. a one-line slogan." }` | same slogan every time: "Powering Industry, Delivering Reliability." |
| 24 | `1..5 \| % { desk ask --temperature 1 "…slogan." }` | 5 different slogans |
