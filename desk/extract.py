"""Email → structured OrderRequest (Ch 3). One area per file (D-089).

Sections: schema · (next) extraction with validate-and-repair · batch run · accuracy report.
"""
import json
import os
import re
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from desk.llm import PROVIDERS, ModelCallFailed, ask_model
from desk.prompts import EXTRACT

INTENTS = Literal["order", "quote", "status", "complaint", "return", "other"]   # + quote (D-091)
MAX_REPAIRS = 2                                    # guide: max 2 repair attempts, then needs_review


# --- Schema: 3 levels = email → requests (one per intent, D-087) → line items -------------------------
# Field(description=...) goes INTO the JSON schema the model sees; a # comment does not.
class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")      # unknown keys are an error (also required by strict mode)
    description: str = Field(description="the product in the customer's words, with every spec given")
    sku: str | None = Field(description="Meridian SKU only if written in the email, else null (D-088)")
    quantity: float | None = Field(description="number of units, null if not stated")
    unit: str | None = Field(description='unit as written: "nos", "litre", "length"..., or null')

    @property
    def needs_sku_match(self):                     # computed by code, not asked of the model
        return self.sku is None


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: INTENTS
    order_id: str | None = Field(description='existing order id like "MS-10463", else null')
    items: list[LineItem] = Field(description="items this request is about; empty if none")
    summary: str = Field(description="one line: what the customer wants")


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer: str | None = Field(description="the customer's COMPANY name, not the person; null if unknown")
    requests: list[Request] = Field(description="one entry per intent in the email (D-087)")
    requested_date: str | None = Field(description="YYYY-MM-DD if the customer asks for a date, else null")
    urgency: Literal["low", "normal", "high"]
    confidence: float = Field(description="0 to 1: how sure you are the whole extraction is right")


# --- Extraction: ask → validate → repair (max 2) → else needs_review --------------------------------
SCHEMA = OrderRequest.model_json_schema()          # the JSON Schema sent to the provider, generated once


def extract_email(path, provider=None, model=None):
    """Read one email file and return a record: status ok | needs_review, the data, repairs used, error."""
    system = EXTRACT.format(today=os.environ.get("DESK_TODAY", "unknown"))   # fixed date, never now() (D-035)
    temperature = 0 if _provider(provider) == "groq" else None   # 0 = repeatable; gpt-6.2-sol and Claude reject it
    message, history, error = Path(path).read_text(encoding="utf-8"), [], None
    cost = {"latency_ms": 0, "est_cost": 0.0}      # summed over all attempts, for the model comparison
    for repair in range(MAX_REPAIRS + 1):          # 1st try + up to 2 repairs
        result = ask_model(system, message, history=history, provider=provider, model=model,
                           temperature=temperature, json_schema=SCHEMA)
        cost["latency_ms"] += result["latency_ms"]
        cost["est_cost"] += result["est_cost"]
        record = {"email": Path(path).stem, "model": result["model"], "repairs": repair, **cost}
        try:
            data = OrderRequest.model_validate_json(result["text"])
            return {**record, "status": "ok", "data": data.model_dump()}
        except ValidationError as err:             # show the model its own answer and exactly what was wrong
            error = str(err)
            history += [{"role": "user", "content": message}, {"role": "assistant", "content": result["text"]}]
            message = f"Your JSON did not validate:\n{error}\nReturn the corrected JSON only."
    return {**record, "status": "needs_review", "error": error}


def _provider(provider):
    return provider or os.environ.get("LLM_PROVIDER", "groq")


def _model_name(provider, model):                  # the model a run will use, before any call is made
    return model or os.environ.get(PROVIDERS[_provider(provider)]["model_env"], "unknown")


# --- Batch: every email → one JSON line each -------------------------------------------------------------
EMAILS_DIR = Path(__file__).resolve().parent.parent / "data" / "emails"
RESULTS = Path(__file__).resolve().parent.parent / "evidence" / "ch03" / "results.jsonl"   # committed evidence
LABELS = Path(__file__).resolve().parent.parent / "data" / "labels.jsonl"
PAUSE_S = 10        # between emails on Groq: free tier allows 8,000 tokens/minute (~2,000 per extraction)


def run_batch(provider=None, model=None, labelled=False):
    """Extract emails into a .jsonl file. A failed call becomes needs_review instead of stopping the batch.
    All 30 → results.jsonl. labelled=True: only the 15 labelled emails → results_<model>.jsonl (comparison)."""
    paths = sorted(EMAILS_DIR.glob("email_*.txt"))
    out_path = RESULTS
    if labelled:
        wanted = set(_read_jsonl(LABELS))
        paths = [p for p in paths if p.stem in wanted]
        safe = re.sub(r"[^\w.-]", "_", _model_name(provider, model))   # "openai/gpt-oss-20b" → "openai_gpt-oss-20b"
        out_path = RESULTS.with_name(f"results_{safe}.jsonl")
    pause_s = PAUSE_S if _provider(provider) == "groq" else 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    counts = {"ok": 0, "needs_review": 0}
    with open(out_path, "w", encoding="utf-8") as out:
        for i, path in enumerate(paths):
            if i:
                time.sleep(pause_s)
            try:
                record = extract_email(path, provider=provider, model=model)
            except ModelCallFailed as err:     # e.g. 429 after 3 attempts: keep going, flag it
                record = {"email": path.stem, "status": "needs_review", "repairs": 0, "error": str(err)}
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()                        # each line is on disk at once; a crash keeps what's done
            counts[record["status"]] += 1
            print(f"{path.stem}: {record['status']} (repairs {record['repairs']})", flush=True)
    print(f"\n{counts['ok']} ok, {counts['needs_review']} needs_review → {out_path.relative_to(out_path.parents[2])}")


# --- Accuracy: results vs hand labels, field by field (rules: see NOTES Ch 3, D-092) ---------------------
ITEM_INTENTS = {"order", "quote", "return"}        # items are scored only on these (D-092)
EMPTY = {"customer": None, "urgency": None, "requested_date": None, "requests": []}   # for needs_review emails


def _read_jsonl(path):
    return {r["email"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if r}


def _letters(text):                                # "Indus Valley Plumbing Co." → "indusvalleyplumbingco"
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _words(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _items(record):
    return [i for r in record["requests"] if r["intent"] in ITEM_INTENTS for i in r["items"]]


def _score(results_path):
    """Compare one results file with the labels. Returns ({field: [correct, total]}, [miss lines])."""
    labels, results = _read_jsonl(LABELS), _read_jsonl(results_path)
    score, misses = {}, []                         # score[field] = [correct, total]

    def check(field, email, ok, expected, got):
        s = score.setdefault(field, [0, 0])
        s[0], s[1] = s[0] + bool(ok), s[1] + 1
        if not ok:
            misses.append(f"  {email}  {field}: expected {expected}  got {got}")

    for email, label in labels.items():
        res = results.get(email, {})
        got = res["data"] if res.get("status") == "ok" else EMPTY
        a, b = _letters(label["customer"]), _letters(got["customer"])
        check("customer", email, a == b or (a and b and (a in b or b in a)), label["customer"], got["customer"])
        for field in ("urgency", "requested_date"):
            check(field, email, label[field] == got[field], label[field], got[field])
        for field, key in (("intents", "intent"), ("order_ids", "order_id")):
            want = sorted({r[key] for r in label["requests"] if r[key]})
            have = sorted({r[key] for r in got["requests"] if r[key]})
            check(field, email, want == have, want, have)

        pool = _items(got)                         # model items not yet paired
        for item in _items(label):                 # pair by most shared words in the description
            best = max(pool, key=lambda m: len(_words(m["description"]) & _words(item["description"])), default=None)
            if best is None or not _words(best["description"]) & _words(item["description"]):
                check("items found", email, False, item["description"], "no matching item")
                continue
            pool.remove(best)
            check("items found", email, True, None, None)
            check("quantity", email, best["quantity"] == item["quantity"],
                  f'{item["quantity"]} ({item["description"]})', best["quantity"])
            check("sku", email, best["sku"] == item["sku"], f'{item["sku"]} ({item["description"]})', best["sku"])
    return score, misses


def _total(score):
    ok, total = sum(s[0] for s in score.values()), sum(s[1] for s in score.values())
    return ok, total, ok * 100 // total


def accuracy_report():
    """`desk accuracy`: field-by-field table and the list of misses for the main results.jsonl."""
    score, misses = _score(RESULTS)
    print(f"{'field':<16}{'correct':>8}{'total':>7}{'%':>6}")
    for field, (ok, total) in score.items():
        print(f"{field:<16}{ok:>8}{total:>7}{ok * 100 // total:>5}%")
    print(f"{'ALL FIELDS':<16}{'{}':>8}{'{}':>7}{'{}':>5}%".format(*_total(score)))
    print("\nMisses:" if misses else "\nNo misses.")
    print("\n".join(misses))


def compare_report():
    """`desk accuracy --compare`: one row per results_<model>.jsonl (same 15 labelled emails)."""
    print(f"{'model':<38}{'accuracy':>9}{'misses':>8}{'avg ms':>8}{'$ / email':>11}")
    for path in sorted(RESULTS.parent.glob("results_*.jsonl")):
        score, misses = _score(path)
        rows = list(_read_jsonl(path).values())
        ms = sum(r.get("latency_ms", 0) for r in rows) // len(rows)
        cost = sum(r.get("est_cost", 0) for r in rows) / len(rows)
        model = rows[0].get("model", path.stem)
        print(f"{model:<38}{_total(score)[2]:>8}%{len(misses):>8}{ms:>8}{cost:>11.5f}")
