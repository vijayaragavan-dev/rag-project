---
name: Embedding Generation
description: "Use when implementing, changing, or debugging local sentence-transformer embeddings, model loading, batching, normalization, dimension validation, query encoding, or re-embedding plans."
---

# Embedding Generation

## Purpose

Generate consistent, normalized 384-dimensional embeddings for document chunks and user queries using `sentence-transformers/all-MiniLM-L6-v2`. Embeddings are local; document text must not be sent to a remote embedding service.

## When to use

- Adding the embedding stage to ingestion.
- Encoding a user query for retrieval.
- Changing the embedding model, revision, dimension, or normalization.
- Investigating poor retrieval, dimension mismatches, slow ingestion, or memory pressure.
- Planning a re-embedding migration after a model change.
- Writing deterministic tests for embedding-dependent code.

## Required workflow

1. **Load the model once.** Use an application lifespan, a cached provider, or a module-level singleton. Do not load the model per request or per chunk.
2. **Check the model contract.** Confirm the model name, revision, output dimension (384), and maximum sequence length (256 tokens for `all-MiniLM-L6-v2`).
3. **Preprocess consistently.** Use the same text normalization for chunks and queries. Do not strip punctuation or lowercase differently between the two paths.
4. **Encode in batches.** Use `normalize_embeddings=True`, `convert_to_numpy=True`, a bounded batch size, and no progress bar in production.
5. **Validate the output.** Check shape, dimension, finiteness, and non-zero norm before storing or searching.
6. **Persist model identity.** Store the model name, revision, and dimension with the chunk/collection metadata or in configuration. Never mix vectors from different models in one column.
7. **Reuse the same path for queries.** The query encoder must call the same model, preprocessing, and normalization as ingestion.
8. **Benchmark.** Record batch latency and memory on a representative document set. Tune batch size only after measuring.

## Recommended implementation practices

### Model loading

```python
from sentence_transformers import SentenceTransformer

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

def load_encoder() -> SentenceTransformer:
    model = SentenceTransformer(MODEL_NAME, device="cpu")
    model.max_seq_length = 256
    return model
```

- Keep the model in a cached provider or app state, not in a global mutable variable that tests cannot reset.
- Pin the model revision when reproducibility matters. Record the revision in configuration or metadata.
- CPU inference is acceptable for the initial single-instance deployment. Do not add GPU infrastructure without a measured need.
- Run `encode` in a thread pool from async FastAPI handlers so the event loop is not blocked.

### Encoding

```python
vectors = model.encode(
    texts,
    batch_size=32,
    normalize_embeddings=True,
    convert_to_numpy=True,
    show_progress_bar=False,
)
```

- Use the same `batch_size` behavior for ingestion and queries; batch size does not change the vector, but it affects memory and latency.
- Do not pass `truncation=True` as a silent safety net. Validate token counts before encoding so a too-long chunk is a visible ingestion error, not a truncated vector.
- Handle empty text explicitly. Do not encode `""` and store a meaningless vector.
- Convert to a plain list or `pgvector`-compatible value at the database boundary. Do not leak NumPy types into API schemas.

### Normalization and distance

- Normalize embeddings at generation time with `normalize_embeddings=True`.
- Use cosine distance (`<=>`) in pgvector. With normalized vectors, cosine similarity is stable and comparable across queries.
- Do not mix normalized and unnormalized vectors in the same column.
- If you change normalization, re-embed the entire corpus. A partial migration creates incomparable vectors.

### Dimension and model changes

- The database column is `vector(384)`. A different model with a different dimension requires a migration and a re-embedding plan.
- Prefer a versioned approach: add a new column/table or a `embedding_model` metadata field, backfill, verify, then switch reads.
- Never overwrite embeddings in place while the old index is still serving queries. Keep the old and new vectors distinguishable until the switch is verified.
- Re-run the retrieval evaluation after re-embedding. A model change is a retrieval change.

### Performance

- Batch 32-64 chunks for CPU inference; tune based on memory and latency.
- Avoid loading the model in every worker process if the deployment has many workers; accept per-process memory or use a dedicated embedding service only if measurements justify it.
- Cache the model files locally in CI or the container image. Do not download the model during a unit test.
- Bound the number of chunks per request and the total text length to prevent memory exhaustion.

## Common mistakes to avoid

- Using a different model for ingestion and queries.
- Forgetting `normalize_embeddings=True` while using cosine distance.
- Chunking above 256 tokens and relying on silent truncation.
- Storing 384-dimensional vectors in a `vector(1536)` column or vice versa.
- Loading the model per request or per chunk.
- Encoding empty or whitespace-only text.
- Mixing model revisions in one column without metadata.
- Re-embedding only new documents after a model change.
- Using a remote embedding API when the project requires local embeddings.
- Logging chunk text while debugging embeddings.

## Security considerations

- Local inference keeps document text on the server. Do not replace it with a remote service without explicit approval and a data-handling review.
- Pin the model source and revision. A compromised or unexpected model download is a supply-chain risk.
- Do not log text, vectors derived from sensitive text, or model prompts.
- Bound batch sizes and input lengths to prevent memory exhaustion from large documents.
- Treat the model cache as application data; do not commit model weights to the repository.

## Testing and verification

- Assert output shape is `(n, 384)` and dtype is numeric.
- Assert each vector has a finite norm close to 1.0 when normalization is enabled.
- Assert the same text encoded twice produces the same vector (or a very small tolerance on the same device).
- Assert batch encoding and single-item encoding produce equivalent vectors.
- Assert empty text is rejected or handled explicitly.
- Assert Unicode text and long text near the token limit behave as defined.
- Use a fake encoder in unit tests so no model download or network access is required.
- Run a small semantic sanity check: related sentences should be closer than unrelated ones.
- Benchmark ingestion on a representative document and report throughput/memory.

## Integration with other components

- **document-processing** must produce chunks within the 256-token limit and attach metadata.
- **vector-database** stores `vector(384)` and uses cosine distance with an HNSW index.
- **rag-development** uses the same encoder for queries and defines the retrieval evaluation.
- **fastapi-development** must not block the event loop; run encoding in a thread pool.
- **gemini-integration** handles generation only; do not confuse Gemini embeddings with the local embedding model.
