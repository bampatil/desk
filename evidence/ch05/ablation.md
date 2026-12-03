| Step | recall@5 | MRR | Hits by question type |
|---|---|---|---|
| 1. Naive (Ch 4): 500-token windows, vectors only, policies only | 0.78 | 0.62 | contradiction 2/2 · policy 20/20 · table 6/6 · paraphrase 1/1 · followup 2/3 · catalog-exact 0/4 · catalog-words 0/4 |
| 2. + Structure-aware chunks: one per section, header with title · section · effective date (46 chunks) | 0.78 | 0.64 | contradiction 2/2 · policy 20/20 · table 6/6 · paraphrase 1/1 · followup 2/3 · catalog-exact 0/4 · catalog-words 0/4 |
| 3a. + Catalog indexed: one chunk per SKU (246 chunks), vectors only | 0.90 | 0.73 | contradiction 1/2 · policy 20/20 · table 6/6 · paraphrase 0/1 · followup 2/3 · catalog-exact 3/4 · catalog-words 4/4 |
| 3b. + Hybrid: BM25 keywords + vectors, merged by RRF (20 candidates each) | 0.93 | 0.80 | contradiction 2/2 · policy 19/20 · table 6/6 · paraphrase 0/1 · followup 2/3 · catalog-exact 4/4 · catalog-words 4/4 |
| 4. + Reranker: cross-encoder re-scores the best 20 fused, keeps 5 | 0.93 | 0.84 | contradiction 2/2 · policy 20/20 · table 5/6 · paraphrase 0/1 · followup 2/3 · catalog-exact 4/4 · catalog-words 4/4 |
| 5. + Query rewriting: a chat follow-up + recent history → standalone query (1 Groq call, only when there is history) | 0.95 | 0.86 | contradiction 2/2 · policy 20/20 · table 5/6 · paraphrase 0/1 · followup 3/3 · catalog-exact 4/4 · catalog-words 4/4 |
| 6. + Metadata filter: of two versions of one policy, keep only the latest effective date | 0.97 | 0.88 | contradiction 2/2 · policy 20/20 · table 6/6 · paraphrase 0/1 · followup 3/3 · catalog-exact 4/4 · catalog-words 4/4 |
| 7. + Spec filter on catalog hits: drop products whose size / thread / pressure / material contradict the question | 0.97 | 0.88 | contradiction 2/2 · policy 20/20 · table 6/6 · paraphrase 0/1 · followup 3/3 · catalog-exact 4/4 · catalog-words 4/4 |
