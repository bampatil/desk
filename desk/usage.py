"""Usage log and spend cap (D-049, D-039, D-041).

Every successful model call appends one row to logs/usage.csv.
ask_model() checks total_spend() before each call and refuses once MAX_SPEND_USD is reached.
"""
import csv
import os
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path

LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "usage.csv"
COLUMNS = ["timestamp", "provider", "model", "input_tokens", "output_tokens", "latency_ms", "est_cost"]
_lock = threading.Lock()   # several threads (e.g. burst_429.py) may write at once; one at a time


def est_cost(provider, input_tokens, output_tokens):
    """USD estimate from the (deliberately inflated) prices in .env. Missing price = 0 (Groq is free)."""
    p_in = float(os.environ.get(f"PRICE_IN_PER_M_{provider.upper()}") or 0)
    p_out = float(os.environ.get(f"PRICE_OUT_PER_M_{provider.upper()}") or 0)
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000   # prices are per 1M tokens


def log_call(result):
    """Append one row for a finished call."""
    with _lock:
        new_file = not LOG_FILE.exists()
        LOG_FILE.parent.mkdir(exist_ok=True)                  # create logs/ on first use
        with open(LOG_FILE, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if new_file:
                writer.writerow(COLUMNS)                      # header only once
            writer.writerow([datetime.now().isoformat(timespec="seconds"), result["provider"], result["model"],
                             result["input_tokens"], result["output_tokens"], result["latency_ms"],
                             f"{result['est_cost']:.6f}"])


def read_rows():
    if not LOG_FILE.exists():
        return []
    with open(LOG_FILE, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def total_spend():
    return sum(float(r["est_cost"]) for r in read_rows())


def max_spend():
    return float(os.environ.get("MAX_SPEND_USD") or 0)


def summary_by_provider():
    """{provider: {"calls", "input_tokens", "output_tokens", "est_cost"}} for `desk usage`."""
    totals = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "est_cost": 0.0})
    for r in read_rows():
        t = totals[r["provider"]]
        t["calls"] += 1
        t["input_tokens"] += int(r["input_tokens"])
        t["output_tokens"] += int(r["output_tokens"])
        t["est_cost"] += float(r["est_cost"])
    return dict(totals)
