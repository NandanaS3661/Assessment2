# 04 · RAG pipeline and vector database

*Topic 5.4 — Azure Blob Storage is the only document store; Qdrant (local container) is the vector DB*

## Ingestion
| Step | Implementation |
|---|---|
| 1. Upload ≥ 5 documents to container **`bank-policies`** through document-service | UI drag-and-drop (Admin › Documents & RAG), `POST /documents`, or `python scripts/smoke_test.py --with-ingest`. Files: savings-account-terms.pdf, fees-and-charges-schedule.pdf, loan-eligibility-policy.pdf, card-dispute-procedure.pdf, privacy-policy.pdf, complaint-redressal-policy.txt (+ demo-fixed-deposit-rates.docx for the live demo) |
| 2. Read each blob, extract text, chunk with overlap, record metadata | `app/documents.py`: PDF per page (pypdf), DOCX by page breaks (python-docx), TXT by form feeds. Token windows of `CHUNK_SIZE_TOKENS` with `CHUNK_OVERLAP_TOKENS` overlap that run across pages and record `page`/`page_end`. Metadata: **document name, blob path, page, chunk ID, upload date**, plus chunk index, token count, ETag, content hash, chunk settings |
| 3. Embed with the Azure OpenAI embedding deployment; store vectors + metadata | Batches of 16; Qdrant collection `bank_policies`, cosine distance, payload indexes on `blob_name` and `etag` |
| 4. Re-ingestion without duplicates | Deterministic chunk IDs (`uuid5(blob, size, overlap, index)`); unchanged blob (same ETag already indexed) → **skipped**; changed blob → old chunks deleted then new upserted; blob deleted from the container → chunks removed. Unit-tested in `test_ingest_and_reingest_without_duplicates` and checked by the smoke test |

`POST /ai/ingest` (ADMIN) returns a per-document report (`ingested / skipped_unchanged / removed / failed`, pages, chunks, tokens) and the embedding token cost. Logs: `"msg":"ingested blob"` lines in `docker compose logs ai-assistant-service`.

## Query
| Step | Implementation |
|---|---|
| 5. Embed the question, retrieve top-k | The **masked** question is embedded; `query_points(limit=TOP_K)` |
| 6. Build the prompt from the template | Passages labelled `[S1] Document: … | Page n` inside the `rag_answer.v2` template |
| 7. Generate and cite | JSON answer; source labels are validated and mapped to `{doc_name, page, blob_path, chunk_id, score, excerpt}` and shown as clickable citation chips in the UI |
| 8. Threshold | If no chunk scores ≥ `SIMILARITY_THRESHOLD`, the service returns *"I could not find this in the bank's documents…"* and **does not call the chat model** (unit-tested: `test_not_found_does_not_call_model`). A second safety net: if the model says `found:false` or cites nothing valid, the same safe answer is returned |

### Similarity threshold
The brief's starting value 0.75 suits `text-embedding-ada-002`, whose cosine scores bunch high. The `text-embedding-3-*` models spread scores lower (relevant passages commonly score ~0.4–0.65), so 0.75 would reject most good questions. We start at **0.40** and calibrate with experiment **E6** (threshold sweep: recall on answerable questions vs rejection of unanswerable ones).

## Evidence to capture (see `docs/evidence/README.md`)
* Azure portal screenshot of container `bank-policies` with ≥ 5 blobs.
* Ingestion report from the UI (or `POST /ai/ingest` response) and the `ingested blob` log lines.
* Qdrant dashboard (`http://localhost:6333/dashboard`) collection `bank_policies` with the point count, and the per-document chunk table on Admin › Documents & RAG.
* Ten test questions with cited answers + the two "not found" answers — run the E1 experiment or ask them in the UI; the audit log keeps the sources.
