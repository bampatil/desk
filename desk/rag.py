"""Naive RAG over the policy documents (Ch 4).

Sections: settings · chunking · ingest (idempotent) · search · answer.
search() is the one retrieval function Ch 5 improves and Ch 6 exposes as a tool (D-096).
Heavy libraries (torch, chromadb) are imported inside functions, so `desk usage` etc. stay fast.
"""
from functools import lru_cache
from pathlib import Path

from desk.llm import ask_model
from desk.prompts import RAG

ROOT = Path(__file__).resolve().parent.parent
POLICIES_DIR = ROOT / "data" / "policies"
DB_DIR = ROOT / "chroma"                       # vector store files; rebuilt by `desk ingest`, git-ignored
MODEL = "BAAI/bge-small-en-v1.5"               # 384-dim vectors, reads up to 512 tokens (D-094)
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "   # bge's recommended query prefix
CHUNK_TOKENS, OVERLAP, TOP_K = 500, 50, 4      # guide values; tokens counted by the model's tokenizer (D-095)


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


# --- Ingest: same files in → same chunks with the same IDs out, however often it runs -----------------
def ingest():
    col = _collection()
    for path in sorted(POLICIES_DIR.glob("*.md")):
        chunks = chunk_text(path.read_text(encoding="utf-8"))
        ids = [f"{path.name}#{i}" for i in range(1, len(chunks) + 1)]   # stable ID = the citation, e.g. returns.md#3
        col.delete(where={"source": path.name})                         # drop this file's old chunks first
        col.add(ids=ids, documents=chunks,
                embeddings=_embedder().encode(chunks, normalize_embeddings=True).tolist(),
                metadatas=[{"source": path.name, "chunk": i} for i in range(1, len(chunks) + 1)])
        print(f"{path.name}: {len(chunks)} chunk(s)")
    print(f"\nTotal in store: {col.count()} chunks → {DB_DIR.name}/")


# --- Search: question → the TOP_K most similar chunks with their scores --------------------------------
def search(question, k=TOP_K):
    vector = _embedder().encode(QUERY_PREFIX + question, normalize_embeddings=True).tolist()
    r = _collection().query(query_embeddings=[vector], n_results=k)
    return [{"id": i, "text": t, "score": round(1 - d, 3)}       # cosine distance → similarity (1 = identical)
            for i, t, d in zip(r["ids"][0], r["documents"][0], r["distances"][0])]


# --- Answer: retrieved chunks go into the prompt; the model may only use them --------------------------
def answer(question, **model_opts):
    """Retrieve, then ask. model_opts (provider, model, temperature, on_token, ...) go straight to ask_model."""
    chunks = search(question)
    context = "\n\n".join(f"[{c['id']}]\n{c['text']}" for c in chunks)   # each chunk labelled with its citation
    result = ask_model(RAG, f"CONTEXT:\n{context}\n\nQUESTION: {question}", **model_opts)
    return result, chunks
