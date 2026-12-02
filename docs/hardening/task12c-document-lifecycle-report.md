# Task 12C.2 — Document Lifecycle and Reliability Report

## 1. Problem addressed

Before this stage, upload created a `pending` document but did not schedule ingestion. The Task 12B harness used a local-only endpoint to trigger processing; production behavior was incomplete.

## 2. Implementation

- `app/services/ingestion.py`: new `IngestionScheduler`:
  - in-process `asyncio` tasks with a semaphore (default 2 concurrent jobs);
  - deduplication by document ID, so duplicate schedules are ignored;
  - tasks tracked and cancelled on shutdown;
  - failures logged with typed error codes only;
  - `recover()` scans `pending` rows and reschedules them after restart using stored `storage_path` and the `StoragePort.download()` method.
- `app/storage/port.py`: added `download(bucket, path)` to the storage port; implemented in `FakeStorage` and `SupabaseStorageAdapter` (documented REST GET).
- `app/db/repositories/documents.py`: added `list_pending_for_recovery()`.
- `app/api/routes/documents.py`: upload now calls `scheduler.schedule(...)` after the document row is created; scheduler is injectable/optional for tests.
- `app/main.py`: creates the scheduler at app construction, recovers pending documents at startup when Storage is configured, and cancels tasks on shutdown.
- `app/services/ingestion.py`: `IngestionService` now re-checks document state before persisting chunks. If the row is deleted or no longer `processing`, it returns `aborted=True` without writing chunks or resurrecting the document.

## 3. Design decision

FastAPI BackgroundTasks-style in-process scheduling is sufficient for this single-instance scope: it avoids Redis/Celery/Kafka and is bounded. A durable queue is required only for multi-instance deployment or guaranteed crash-resume processing. This is documented as a release condition, not silently assumed.

## 4. Reliability behavior

- Duplicate upload: 409 before object write; no duplicate ingestion.
- Repeated retry: `ingestion_attempts` cap 3 enforced by retry endpoint and claim transition.
- Processing exception: typed `error_code` and `error_message` set on `failed` document; no partial chunks persisted.
- Embedding failure: mapped to `embedding_failed`, document `failed`.
- Worker interruption: task cancelled on shutdown; pending rows recovered on next startup.
- Deletion during processing: final state re-check aborts chunk persistence; deletion lifecycle stays authoritative.
- Repeated deletion: 202/404 handled as before.
- Concurrent attempts: scheduler dedupe plus conditional `pending -> processing` claim.

## 5. Tests

- New `tests/integration/test_ingestion_scheduler_live.py`: automatic ingestion after upload and recovery of a pending row both pass (2 tests).
- Existing Task 1–12B suites preserved; upload-focused tests explicitly disable the scheduler where they test only metadata.
- Full backend suite: 396 passed, 1 skipped, exit 0.

## 6. Remaining limitation

Crash-resume recovery depends on the object still existing in Storage; a missing object is logged and skipped. Production deployment with multiple processes needs a durable queue and shared lock; not authorized here.
