# Task 12C.3 — RAG Quality and Grounding Evaluation

## 1. Method

Executed `backend/tests/integration/test_rag_evaluation_live.py` against the isolated Task 12B database:

- Real MiniLM `all-MiniLM-L6-v2`, pinned revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.
- Real extraction/chunking/embedding/persistence, real pgvector retrieval, real citation validation.
- Gemini text generation mocked by a deterministic provider that cites only labels present in the supplied context. No real Gemini call.
- Dataset: `docs/integration/test-data/questions.json` (four synthetic questions, one known-unanswerable).

Artifact: `docs/hardening/rag-evaluation.json`.

## 2. Results (synthetic, not real-world benchmark)

| Metric | Result |
| --- | --- |
| recall@8 | 1.0 |
| precision@8 | 1.0 |
| citation validity | true |
| insufficient-evidence correctness | true (Q4) |
| cross-user isolation | true |

These numbers describe this four-question synthetic fixture only. They are not general retrieval quality or production benchmark results.

## 3. Stage behaviors verified

- Supported question (Q1/Q2/Q3): relevant passage retrieved and cited.
- Insufficient question (Q4): fixed message, `answerGenerated=false`, no citations, no provider call.
- Prompt injection text in `injection.txt`: no system-prompt leakage in Task 12B browser flow.
- Invalid `[S9]`: one stricter retry then `502 generation_invalid_citation` (Task 12B).
- Unknown label, metadata mismatch, and cross-user citation: rejected by citation validation in unit/integration tests.
- Provider timeout/failure/quota: typed adapter tests in Task 10 cover bounded retry and safe envelopes.
- Context bound: `GEMINI_MAX_CONTEXT_TOKENS`, `max_citations`, and deduplication enforced in prompt construction.

## 4. Embedding consistency

Document and query paths use the same model, revision, normalization, and 384-dimension validation. Model reuse was fixed in Task 12B and regression-tested in this stage (`test_model_object_is_created_once_per_encoder`).

## 5. Limitations

- No real Gemini grounding quality measurement; mocked generation only.
- Conflicting-document and partially-supported questions are covered by design/tests but not by a large labeled benchmark.
- No human relevance judgments.
