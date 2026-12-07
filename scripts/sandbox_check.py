"""Ch 10 Done-when #2: sandboxed code cannot read your home directory or reach the internet. No LLM involved.

    python scripts/sandbox_check.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desk.sandbox import run_python  # noqa: E402

CHECKS = [  # (what, code, passes if...)
    ("sees only its own folders", "import os; print(sorted(os.listdir('/')))", lambda r: "home" not in r["stdout"]),
    ("cannot see your home folder", f"import os; print(os.path.exists({str(Path.home())!r}))",
     lambda r: r["stdout"].strip() == "False"),
    ("cannot see the repo's .env", f"import os; print(os.path.exists({str(Path(__file__).parent.parent / '.env')!r}))",
     lambda r: r["stdout"].strip() == "False"),
    ("cannot reach the internet", "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)",
     lambda r: "error" in r and ("URLError" in r["stderr"] or "resolution" in r["stderr"])),
    ("stopped after the time limit", "while True: pass", lambda r: "time limit" in r.get("error", "")),
    ("can still do real work", "import csv; print(len(list(csv.DictReader(open('catalog.csv')))), 'catalog rows')",
     lambda r: "catalog rows" in r["stdout"]),
]
passed = 0
for what, code, ok in CHECKS:
    r = run_python(json.dumps({"code": code}))
    r.setdefault("stdout", ""), r.setdefault("stderr", "")
    good = ok(r)
    passed += good
    shown = (r["stdout"].strip() or r.get("error", "") + " " + (r["stderr"].strip().splitlines() or [""])[-1])[:90]
    print(f"{'PASS' if good else 'FAIL'}  {what:<30} → {shown}")
print(f"\n{passed}/{len(CHECKS)} passed")
