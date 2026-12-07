"""Sandboxed code execution (Ch 10, D-140): model-written Python runs inside bubblewrap.

Inside the box: system Python, a fresh /work folder (copies of catalog.csv, orders.db and every skill's scripts),
/tmp. NOT inside: the network (--unshare-all), your home directory, the repo, .env. 30 s limit.
"""
import json
import shutil
import subprocess
from datetime import datetime

from desk.tools import ROOT

SANDBOX_ROOT = ROOT / "logs" / "sandbox"
TIME_LIMIT_S = 30
MAX_OUTPUT = 4_000
DATA_FILES = [ROOT / "data" / "catalog.csv", ROOT / "data" / "orders.db"]


def _workdir():
    work = SANDBOX_ROOT / f"{datetime.now():%Y%m%d-%H%M%S-%f}"
    work.mkdir(parents=True)
    for f in DATA_FILES:
        shutil.copy(f, work / f.name)                     # copies: code in the box cannot change the real data
    for script_dir in (ROOT / "skills").glob("*/scripts"):
        shutil.copytree(script_dir, work / "skills" / script_dir.parent.name)
    return work


def run_python(arguments):
    code = json.loads(arguments or "{}").get("code", "")
    work = _workdir()
    (work / "main.py").write_text(code, encoding="utf-8")
    command = ["bwrap",
               "--unshare-all",                            # ⭐ own network (none), process, user... namespaces
               "--die-with-parent", "--new-session",
               "--ro-bind", "/usr", "/usr",                # read-only system files (Python lives here)
               "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
               "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
               "--bind", str(work), "/work", "--chdir", "/work",   # ⭐ the ONLY folder from the real disk
               "--clearenv", "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", "/work",
               "/usr/bin/python3", "-I", "main.py"]
    try:
        p = subprocess.run(command, capture_output=True, text=True, timeout=TIME_LIMIT_S)
    except subprocess.TimeoutExpired:
        return {"error": f"Stopped after {TIME_LIMIT_S} s (time limit)."}
    except FileNotFoundError:
        return {"error": "bubblewrap is not installed (sudo apt install bubblewrap)."}
    out = {"exit_code": p.returncode, "stdout": p.stdout[-MAX_OUTPUT:], "stderr": p.stderr[-1_500:]}
    return out if p.returncode == 0 else {**out, "error": "The code failed; see stderr."}


SCHEMA = {"type": "function", "function": {
    "name": "run_python",
    "description": "Run Python 3 code in a sealed sandbox and get its printed output. The working folder has "
                   "catalog.csv and orders.db (SQLite: customers, orders, order_items) and skills/<name>/ scripts. "
                   "Standard library only (csv, sqlite3, statistics, json); no internet; 30 s limit. "
                   "print() what you need.",
    "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"],
                   "additionalProperties": False}}}
