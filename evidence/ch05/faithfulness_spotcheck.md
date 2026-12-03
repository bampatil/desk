# Faithfulness: LLM judge result and manual spot check (D-101)

Run: `desk eval-faith` — every golden question answered with RAG (gpt-oss-120b, top 4 chunks), then a judge call
(gpt-oss-120b, structured output) lists claims not backed by the retrieved chunks. Raw results: faithfulness.jsonl.

**Judge verdict: 34/40 fully supported (0.85)** — supported 34 · partly 4 · unsupported 2 · no_answer 0.

## Manual check of all 6 flagged answers
| ID | Judge said | Checked against the chunks and policy text | Real problem? |
|---|---|---|---|
| g12 | unsupported: "says not in the documents" | Answer was "not in the documents"; the 4 chunks given to the model did not include SHP-2 (zones). Honest answer | No unfaithful claim; a retrieval miss at top 4. Judge should have said `no_answer` |
| g29 | unsupported: "says not in the documents" | Same: helmet products outranked the warranty rule, answer honestly said not in the documents | No unfaithful claim; judge should have said `no_answer` |
| g14 | partly: "the order is 8 days late" | "8 days" comes from the question itself, not invented | Judge false alarm |
| g19 | partly: "GSTIN change needs Finance if it doesn't match the delivery state" | GST-3.3 says exactly this | Judge false alarm |
| g30 | partly: "effective 2026-01-04 is not stated" | The answer says **2026-01-01**, which is correct; the judge misread the date | Judge false alarm (judge invented the error) |
| g38 | partly: "rubber seals on both sides" | The chunk says `seal=2RS`; "2RS" means rubber seals on both sides (the customer's own words) | Judge too strict |

**After the manual check: 0 unfaithful claims in 40 answers.** 38 answers make only supported claims; 2 honestly say
"not in the documents" because retrieval missed (g12 at top 4, g29). The judge raised 6 flags, 4 of them false.

Lesson: an LLM judge is a useful first filter but not a final verdict — here it was too strict (false alarms) and
once hallucinated a date itself. The spot check is what makes the number trustworthy.
