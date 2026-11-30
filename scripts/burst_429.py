"""Fire many requests at once to trigger a REAL 429 from Groq and watch our retries handle it.

Run from the project root:   python scripts/burst_429.py 40
Uses your free Groq quota for about a minute. Each request is tiny ("Reply with OK").
"""
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor   # runs many calls at the same time

from desk.llm import ModelCallFailed, ask_model

N = int(sys.argv[1]) if len(sys.argv) > 1 else 40


def one_call(i):
    try:
        result = ask_model("Reply with exactly: OK", f"request {i}")
        return "ok, 1st try" if result["attempts"] == 1 else f"ok after {result['attempts']} attempts"
    except ModelCallFailed as err:
        return f"FAILED ({str(err).split('Last error: ')[-1][:40]})"


with ThreadPoolExecutor(max_workers=N) as pool:      # N calls in flight together
    outcomes = list(pool.map(one_call, range(N)))

print(f"\n{N} requests:")
for outcome, count in Counter(outcomes).most_common():
    print(f"  {count:3d} × {outcome}")
