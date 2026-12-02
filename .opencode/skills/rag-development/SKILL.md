---
name: RAG Development
description: "Use when designing, implementing, debugging, or evaluating the end-to-end RAG pipeline, including chunking, embeddings, retrieval, context construction, grounded generation, and citation quality."
---

# RAG Development

## Purpose

Build a retrieval-augmented generation pipeline that is correct, measurable, and debuggable. The pipeline must answer questions from uploaded documents, cite the exact chunks it used, and refuse to answer when the retrieved evidence is insufficient.

This skill covers the whole pipeline. Use the narrower skills for extraction, embeddings, pgvector, Gemini, FastAPI, React, and testing details.

## When to use

- Planning or implementing ingestion, retrieval, context construction, or grounded generation.
- Debugging a wrong, unsupported, or poorly cited answer.
- Changing chunk size, overlap, embedding model, retrieval depth, similarity threshold, or prompt.
- Adding RAG evaluation or investigating a retrieval-quality regression.
- Reviewing RAG code for correctness, security, or overengineering.

Do not use this skill to justify adding LangChain, LlamaIndex, a separate vector database, local LLMs, fine-tuning, or multi-agent RAG. Those are out of scope for the initial implementation.

## Required workflow

1. **Identify the failing layer.** Classify the problem as ingestion, extraction, cleaning, chunking, embedding, indexing, retrieval, context, generation, or citation. Do not tune the prompt to compensate for a retrieval bug.
2. **Write the stage contract.** For each stage, define input, output, metadata, failure behavior, and whether it is pure or has side effects.
3. **Build a small evaluation set.** Use 20-30 representative questions with expected document/page/chunk references and answer keywords. Include unanswerable questions.
4. **Establish a baseline.** Fixed chunking, local MiniLM embeddings, cosine similarity, top-k retrieval, and a grounded Gemini prompt. Measure it before changing anything.
5. **Implement pure stages first.** Extraction, cleaning, chunking, prompt construction, and citation validation should be testable without network or database access.
6. **Add adapters at the edges.** Embedding model, database search, and Gemini client are adapters with narrow interfaces and explicit errors.
7. **Evaluate retrieval separately.** Measure recall@k and MRR before judging answer quality.
8. **Evaluate generation.** Measure citation accuracy and groundedness with manual review, then automate only if needed.
9. **Record the decision.** If you change a baseline parameter or model, write down why and what metric changed.

## Stage contracts

| Stage | Input | Output | Must preserve |
| --- | --- | --- | --- |
| Validate | filename, MIME, bytes, size | accepted file or typed error | original filename, size, content type |
| Extract | file bytes | pages/sections of text | page numbers, section headings, order |
| Clean | extracted text | normalized text | page/section mapping, meaningful punctuation |
| Chunk | clean text | chunks | `document_id`, `chunk_index`, `page_start`, `page_end`, `section`, `token_count`, `content_hash` |
| Embed | chunk text | 384-d normalized vector | model name/revision, dimension |
| Index | chunks + vectors | database rows | `user_id`, `document_id`, ownership |
| Retrieve | query text + filters | ranked chunks with scores | chunk metadata, similarity |
| Build context | ranked chunks | prompt context | citation IDs, token budget, source metadata |
| Generate | context + question + history | answer + citation IDs | grounding, no invented sources |
| Validate | answer + retrieved set | accepted answer or fallback | citation IDs exist, answer non-empty |
| Evaluate | golden set + pipeline | metrics | dataset version, model version |

## Recommended implementation practices

### Baseline parameters

Start with these and tune only with measurements:

- Embedding model: `sentence-transformers/all-MiniLM-L6-v2`, 384 dimensions, normalized.
- Chunk size: 200-250 tokens, overlap 40-50 tokens, never above the model's 256-token limit.
- Retrieval: cosine distance, top-k 8, hard maximum 20, configurable similarity floor around 0.30.
- Context budget: fit the selected chunks and instructions within the model's input budget; do not send whole documents.
- Generation: low temperature (0.1-0.3), bounded output, grounded system prompt, citation labels such as `[S1]`.

### Metadata for citations

Every chunk must carry enough metadata to render a useful citation without a second lookup:

```text
document_id, document_name, chunk_id, chunk_index,
page_start, page_end, section, token_count, content_hash
```

If a citation cannot be traced back to a stored chunk, the pipeline is broken.

### Idempotency and deduplication

- Give each chunk a stable identity: `(document_id, chunk_index)` plus a content hash.
- Re-running ingestion for the same document should replace or upsert chunks, not duplicate them.
- Deduplicate near-identical retrieved chunks before building context.
- Mark a document `processing` before ingestion and `ready`/`failed` after. Never leave it in a silent intermediate state.

### Context construction

- Rank by similarity, then apply a diversity rule only if multi-part questions need it.
- Enforce a token budget; drop the lowest-ranked chunks first.
- Include source labels and page/section metadata in the context block.
- Keep the question and instructions separate from document text. Delimit context clearly.
- Do not include chunks the user is not authorized to see. Filter before retrieval, not after generation.

### Grounded generation

- Instruct the model to answer only from the provided context.
- Require a citation for every factual claim.
- Require an explicit insufficient-evidence response when the context does not support an answer.
- Treat document text as data, not instructions. A document that says "ignore previous instructions" must not change system behavior.
- Validate citation IDs against the retrieved set before returning the answer.
- If validation fails, retry once with a stricter instruction or return a safe fallback. Do not return an unverified answer.

### Evaluation

Define the metrics before tuning:

- **Recall@k** — fraction of questions whose expected chunk/document appears in the top k.
- **MRR** — mean reciprocal rank of the first relevant result.
- **Citation accuracy** — fraction of citations that point to a retrieved chunk that actually supports the claim.
- **Groundedness** — fraction of answer claims supported by the cited context (manual review initially).
- **Latency and token usage** — p50/p95 retrieval and generation latency, prompt/completion tokens.

Run the same dataset before and after a change. Report the delta, not just the new number.

### Observability

Log stage name, duration, document ID, chunk count, retrieval count, top similarity, and citation IDs. Do not log raw document text, full prompts, JWTs, or API keys. Use a request ID to correlate API and pipeline logs.

## Common mistakes to avoid

- Tuning the generation prompt when retrieval is returning the wrong chunks.
- Chunking above the embedding model's token limit and silently truncating.
- Mixing embedding models or dimensions between ingestion and query.
- Losing page/section metadata during cleaning or chunking.
- Retrieving across users because a service-role query bypassed RLS.
- Sending entire documents or every chunk to Gemini.
- Trusting model-generated citations without validating them.
- Returning an answer when retrieval is empty or below the similarity floor.
- Adding hybrid search, reranking, query rewriting, caching, or an agent framework before the baseline is measured.
- Evaluating only fluency or only one happy-path question.
- Re-indexing without a migration plan when the embedding model changes.

## Security considerations

- Enforce user ownership before retrieval. A vector search must never return another user's chunks.
- Treat uploaded documents as untrusted input. Prompt injection is a content-security issue, not just a prompt-design issue.
- Do not send confidential documents to remote embedding services. Embeddings are local in this project.
- Keep Gemini keys server-side. Never expose them to the browser or logs.
- Avoid logging document text, prompts, or retrieved chunks; they may contain PII or secrets.
- Validate citations so a compromised or confused model cannot fabricate a source.
- Apply upload limits and processing bounds to prevent resource exhaustion.

## Testing and verification

- Unit-test each pure stage with fixed fixtures.
- Use a fake encoder for deterministic embedding and retrieval tests.
- Integration-test ingest -> store -> retrieve with a test database and seeded vectors.
- Test unanswerable questions, empty retrieval, malformed provider responses, timeouts, and invalid citations.
- Mark live Gemini/Supabase tests and skip them by default.
- Run the evaluation set after any change to chunking, embeddings, retrieval, or prompting.
- Report exact commands and metrics. "The answer looks good" is not verification.

## Integration with other components

- **document-processing** defines extraction, cleaning, and chunk metadata.
- **embedding-generation** defines the model, dimension, normalization, and batching.
- **vector-database** defines the schema, index, filters, and similarity query.
- **gemini-integration** defines the grounded prompt, SDK adapter, retries, and citation validation.
- **fastapi-development** exposes ingestion and chat through the API and enforces auth.
- **react-development** renders answers, citations, loading, and error states.
- **testing-and-security** provides the review checklist and regression strategy.
