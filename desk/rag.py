"""Naive RAG over the policy documents (Ch 4).

Sections: settings · chunking · ingest (idempotent) · search · answer.
search() is the one retrieval function Ch 5 improves and Ch 6 exposes as a tool (D-096).
Heavy libraries (torch, chromadb) are imported inside functions, so `desk usage` etc. stay fast.
"""
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from desk.llm import ModelCallFailed, ask_model
from desk.prompts import JUDGE, RAG, REWRITE

ROOT = Path(__file__).resolve().parent.parent
POLICIES_DIR = ROOT / "data" / "policies"
CATALOG = ROOT / "data" / "catalog.csv"
DB_DIR = ROOT / "chroma"                       # vector store files; rebuilt by `desk ingest`, git-ignored
MODEL = "BAAI/bge-small-en-v1.5"               # 384-dim vectors, reads up to 512 tokens (D-094)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "   # bge's recommended query prefix
CHUNK_TOKENS, OVERLAP, TOP_K = 500, 50, 5      # guide values; tokens counted by the model's tokenizer (D-095)
CANDIDATES, RRF_K = 20, 60                     # each search method proposes 20; RRF constant (D-099)
RERANKER, RERANK_POOL = "cross-encoder/ms-marco-MiniLM-L-6-v2", 20   # rerank the best 20 fused, keep k (D-100)


@lru_cache(maxsize=None)
def _embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(MODEL)          # downloads ~130 MB on first use, then cached


@lru_cache(maxsize=None)
def _collection():
    import chromadb
    client = chromadb.PersistentClient(path=str(DB_DIR))
    return client.get_or_create_collection("policies", metadata={"hnsw:space": "cosine"})   # cosine similarity


# --- Chunking: fixed windows of 500 tokens, each starting 450 tokens after the previous (50 overlap) ----
def chunk_text(text):
    enc = _embedder().tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    spans = enc["offset_mapping"]               # (start_char, end_char) of every token in the original text
    chunks, start = [], 0
    while start < len(spans):
        end = min(start + CHUNK_TOKENS, len(spans))
        chunks.append(text[spans[start][0]:spans[end - 1][1]])   # cut the ORIGINAL text, so nothing is altered
        if end == len(spans):
            break
        start = end - OVERLAP
    return chunks


# --- Structure-aware chunking (Ch 5): one chunk per "## " section, with a context header -----------------
def policy_meta(text):
    """Title and the values row of the Doc ID table at the top of every policy file."""
    title = text.splitlines()[0].lstrip("# ").strip()
    doc_id, version, effective = re.search(r"^\| ([A-Z-]+) \| ([\d.]+) \| ([^|]+?) \|", text, re.M).groups()
    return {"title": title, "doc_id": doc_id, "version": version,
            "effective": datetime.strptime(effective, "%d %B %Y").date().isoformat(),   # "1 July 2026" → 2026-07-01
            "topic": re.sub(r"\s*\(.*?\)", "", title)}  # "Returns Policy (revised)" → "Returns Policy" (D-103)


def chunk_sections(text):
    """Split on '## ' headings (a table stays inside its section); prepend title · section · effective date.
    A section longer than CHUNK_TOKENS falls back to fixed windows, each keeping the header."""
    meta, chunks = policy_meta(text), []
    for section in re.split(r"(?m)^(?=## )", text)[1:]:                 # [0] is the title + Doc ID table
        heading = section.splitlines()[0].lstrip("# ").strip()
        header = f"{meta['title']} · {heading} · effective {meta['effective']} (Doc {meta['doc_id']} v{meta['version']})\n"
        chunks += [header + part for part in chunk_text(section.strip())]
    return chunks, meta


# --- Ingest: same files in → same chunks with the same IDs out, however often it runs -----------------
def ingest():
    col = _collection()
    for path in sorted(POLICIES_DIR.glob("*.md")):
        chunks, meta = chunk_sections(path.read_text(encoding="utf-8"))
        ids = [f"{path.name}#{i}" for i in range(1, len(chunks) + 1)]   # stable ID = the citation, e.g. returns.md#3
        col.delete(where={"source": path.name})                         # drop this file's old chunks first
        col.add(ids=ids, documents=chunks,
                embeddings=_embedder().encode(chunks, normalize_embeddings=True).tolist(),
                metadatas=[{"source": path.name, "chunk": i, **meta} for i in range(1, len(chunks) + 1)])
        print(f"{path.name}: {len(chunks)} chunk(s)")
    ingest_catalog(col)
    print(f"\nTotal in store: {col.count()} chunks → {DB_DIR.name}/")


def ingest_catalog(col):
    """One chunk per SKU (D-102): code, name, category, price, stock and specs in one line of text."""
    import csv
    with open(CATALOG, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    texts = [f"{r['sku']} · {r['name']} · {r['category']} · ₹{r['unit_price']} · stock {r['stock']} · {r['specs']}"
             for r in rows]
    col.delete(where={"source": CATALOG.name})
    col.add(ids=[f"{CATALOG.name}#{r['sku']}" for r in rows], documents=texts,   # citation e.g. catalog.csv#MS-VLV-0200
            embeddings=_embedder().encode(texts, normalize_embeddings=True).tolist(),
            metadatas=[{"source": CATALOG.name, "sku": r["sku"], "category": r["category"]} for r in rows])
    print(f"{CATALOG.name}: {len(rows)} chunk(s), one per SKU")


# --- Search: question → the TOP_K most similar chunks with their scores --------------------------------
def search(question, k=TOP_K, history=None):     # history: used from the query-rewriting step on
    """Hybrid (Ch 5): vector ranking + BM25 keyword ranking, merged by reciprocal rank fusion (D-099).
    score = sum of 1/(60 + rank) over both lists: high in both → best; high in one → still good."""
    if history:                                # chat follow-up: make it a standalone query first (step 5)
        question = rewrite_query(question, history)
    fused = {}
    for ranking in (_vector_ranking(question, CANDIDATES), _keyword_ranking(question, CANDIDATES)):
        for rank, chunk_id in enumerate(ranking, 1):
            fused[chunk_id] = fused.get(chunk_id, 0) + 1 / (RRF_K + rank)
    _, texts, _, metas = _bm25()
    pool = _latest_versions(sorted(fused, key=fused.get, reverse=True)[:RERANK_POOL], metas)   # best 20, step 6
    specs = stated_specs(question)             # step 7: drop products that contradict the stated specs
    pool = [i for i in pool if not (metas[i].get("sku") and _conflicts(specs, texts[i]))]
    # Rerank (D-100): the cross-encoder reads question + chunk TOGETHER, so it judges relevance more sharply
    scores = _reranker().predict([(question, texts[i]) for i in pool])
    best = sorted(zip(pool, scores), key=lambda pair: pair[1], reverse=True)[:k]
    return [{"id": i, "text": texts[i], "score": round(float(s), 3), "query": question} for i, s in best]


def rewrite_query(question, history):
    """One small LLM call: last few turns + follow-up → standalone query ("what about pumps?" → "pump warranty")."""
    recent = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-4:])   # last 2 turns, trimmed
    return ask_model(REWRITE, f"CONVERSATION:\n{recent}\n\nFOLLOW-UP: {question}")["text"].strip()


# --- Spec filter for catalog hits (D-102): a product that contradicts a spec the customer stated is dropped ---
FRACTIONS = {"0.5": "1/2", "0.75": "3/4", "1.25": "1-1/4", "1.5": "1-1/2", "2.5": "2-1/2"}
MATERIALS = ["forged brass", "brass", "ss304", "ss316", "stainless", "gi", "cast iron", "pvc"]   # longest first


def stated_specs(question):
    """Specs written in the question: size (inches), thread, pressure, material. Missing = not checked."""
    q = question.lower().replace("ss 3", "ss3")
    specs = {}
    size = re.search(r"(\d+(?:[- ]\d/\d)?|\d/\d|\d+\.\d+)\s*(?:inch|in\b|\")", q)   # 2 inch, 1-1/2in, 1.5", 3/4 inch
    if size:
        s = size.group(1).replace(" ", "-")
        specs["size"] = FRACTIONS.get(s, s) + "in"
    if m := re.search(r"\b(bsp|npt)\b", q):
        specs["thread"] = m.group(1)
    if m := re.search(r"\bpn\s?(\d+)", q):
        specs["pressure"] = "pn" + m.group(1)
    if m := next((x for x in MATERIALS if re.search(rf"\b{x}\b", q)), None):
        specs["material"] = "ss" if m == "stainless" else m
    return specs


def _conflicts(specs, chunk_text):
    """True if the product's own specs (key=value; ...) contradict any stated spec it also has."""
    item = dict(kv.split("=", 1) for kv in re.findall(r"\b(\w+=[^;]+)", chunk_text.lower()))
    for key, want in specs.items():
        have = item.get(key, "").strip()
        if not have or (key == "size" and not have.endswith("in")):
            continue                               # product has no such spec (or a metric size): nothing to compare
        if (key == "material" and want not in have) or (key != "material" and have != want):
            return True
    return False


def _latest_versions(ids, metas):
    """Metadata filter (D-103): if chunks of two versions of the same policy (same topic) were found,
    keep only the version with the latest effective date. Catalog chunks have no topic and always stay."""
    latest = {}
    for i in ids:
        m = metas[i]
        if m.get("topic"):
            latest[m["topic"]] = max(latest.get(m["topic"], ""), m["effective"])   # ISO dates compare as text
    return [i for i in ids if not metas[i].get("topic") or metas[i]["effective"] == latest[metas[i]["topic"]]]


@lru_cache(maxsize=None)
def _reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(RERANKER)              # ~90 MB on first use, then cached


def _vector_ranking(question, n):
    """Chunk IDs by meaning: nearest vectors first."""
    vector = _embedder().encode(QUERY_PREFIX + question, normalize_embeddings=True).tolist()
    return _collection().query(query_embeddings=[vector], n_results=n)["ids"][0]


def _tokens(text):          # words and codes: "MS-VLV-0200?" → ["ms-vlv-0200"], "1-1/2in" stays one token
    return re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", text.lower())


@lru_cache(maxsize=None)
def _bm25():
    """BM25 index over every chunk, built once per run: (index, {id: text}, [ids in index order], {id: metadata})."""
    from rank_bm25 import BM25Okapi
    data = _collection().get(include=["documents", "metadatas"])
    return (BM25Okapi([_tokens(t) for t in data["documents"]]), dict(zip(data["ids"], data["documents"])),
            data["ids"], dict(zip(data["ids"], data["metadatas"])))


def _keyword_ranking(question, n):
    """Chunk IDs by exact words: rare words (like a SKU) weigh most; chunks sharing no word are left out."""
    index, _, ids, _ = _bm25()
    scores = index.get_scores(_tokens(question))
    best = sorted(range(len(ids)), key=lambda i: scores[i], reverse=True)[:n]
    return [ids[i] for i in best if scores[i] > 0]


# --- Answer: retrieved chunks go into the prompt; the model may only use them --------------------------
def answer(question, history=None, **model_opts):
    """Retrieve, then ask. model_opts (provider, model, temperature, on_token, ...) go straight to ask_model."""
    chunks = search(question, history=history)
    context = "\n\n".join(f"[{c['id']}]\n{c['text']}" for c in chunks)   # each chunk labelled with its citation
    result = ask_model(RAG, f"CONTEXT:\n{context}\n\nQUESTION: {question}", history=history, **model_opts)
    return result, chunks


# --- Evaluation (Ch 5): golden set → recall@5 and MRR, one ablation row per run (D-098) ------------------
GOLDEN = ROOT / "data" / "golden.jsonl"
ABLATION = ROOT / "evidence" / "ch05" / "ablation.md"
EVAL_K = 5


def evaluate(step):
    """Run every golden question through search(); a chunk is a hit if it contains an expected section ID or SKU."""
    import json
    golden = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    found, rr, by_type, misses = 0, 0.0, {}, []
    for g in golden:
        chunks = search(g["question"], k=EVAL_K, history=g.get("history"))
        markers = [e if e.startswith("MS-") else f"## {e}." for e in g["expected"]]   # SKU, or a section HEADING
        rank = next((i for i, c in enumerate(chunks, 1) if any(m in c["text"] for m in markers)), None)
        found += rank is not None
        rr += 1 / rank if rank else 0                  # reciprocal rank: 1st → 1, 2nd → 0.5, missed → 0
        t = by_type.setdefault(g["type"], [0, 0])
        t[0], t[1] = t[0] + (rank is not None), t[1] + 1
        if not rank:
            misses.append(f"  {g['id']} ({g['type']}) {g['question']}  → got {[c['id'] for c in chunks]}")
    recall, mrr = found / len(golden), rr / len(golden)
    types = " · ".join(f"{name} {ok}/{n}" for name, (ok, n) in by_type.items())
    print(f"{step}: recall@{EVAL_K} {recall:.2f} ({found}/{len(golden)}) · MRR {mrr:.2f}\n{types}")
    print("\nMisses:\n" + "\n".join(misses) if misses else "\nNo misses.")
    ABLATION.parent.mkdir(parents=True, exist_ok=True)
    if not ABLATION.exists():
        ABLATION.write_text("| Step | recall@5 | MRR | Hits by question type |\n|---|---|---|---|\n", encoding="utf-8")
    with open(ABLATION, "a", encoding="utf-8") as f:
        f.write(f"| {step} | {recall:.2f} | {mrr:.2f} | {types} |\n")


FAITHFULNESS = ROOT / "evidence" / "ch05" / "faithfulness.jsonl"
JUDGE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["unsupported_claims", "verdict"],
                "properties": {"unsupported_claims": {"type": "array", "items": {"type": "string"}},
                               "verdict": {"type": "string",
                                           "enum": ["supported", "partly", "unsupported", "no_answer"]}}}


def evaluate_faithfulness(pause_s=25):
    """Answer every golden question with RAG, then an LLM judge lists claims not backed by the chunks (D-101).
    Faithfulness = supported answers / answers that make claims. Resumable: questions already in the results file
    are skipped. pause_s: each question costs ~3,500 tokens and Groq's free tier allows 8,000 tokens/minute."""
    import json
    import time
    golden = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    done = {r["id"]: r for r in map(json.loads, FAITHFULNESS.read_text(encoding="utf-8").splitlines())
            if r} if FAITHFULNESS.exists() else {}
    with open(FAITHFULNESS, "a", encoding="utf-8") as out:
        for g in [g for g in golden if g["id"] not in done]:
            for attempt in (1, 2):                 # a 429 that outlasts ask_model's retries: wait a minute, try once more
                try:
                    result, chunks = answer(g["question"], history=g.get("history"))
                    context = "\n\n".join(f"[{c['id']}]\n{c['text']}" for c in chunks)
                    judged = json.loads(ask_model(JUDGE, f"CONTEXT:\n{context}\n\nANSWER:\n{result['text']}",
                                                  json_schema=JUDGE_SCHEMA)["text"])
                    break
                except ModelCallFailed:
                    if attempt == 2:
                        raise
                    time.sleep(60)
            done[g["id"]] = {"id": g["id"], "question": g["question"], "answer": result["text"],
                             "chunks": [c["id"] for c in chunks], **judged}
            out.write(json.dumps(done[g["id"]], ensure_ascii=False) + "\n")
            out.flush()
            print(f"{g['id']}: {judged['verdict']}  {judged['unsupported_claims'][:2]}", flush=True)
            time.sleep(pause_s)
    counts = {v: sum(r["verdict"] == v for r in done.values()) for v in ("supported", "partly", "unsupported", "no_answer")}
    claims = counts["supported"] + counts["partly"] + counts["unsupported"]
    print(f"\n{counts}\nFaithfulness: {counts['supported']}/{claims} answers fully supported"
          f" ({counts['supported'] / claims:.2f}); {counts['no_answer']} said 'not in the documents'")
