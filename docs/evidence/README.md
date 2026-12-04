# Evidence checklist (screenshots / exports to place in this folder)

| File name (suggested) | What to capture | Requirement |
|---|---|---|
| `01-compose-healthy.png` | `docker compose ps` showing all services healthy | Deployment |
| `02-health-ui.png` | Admin › System health | /health on every service |
| `03-blob-container.png` | Azure portal → Storage account → Containers → `bank-policies` with ≥ 5 blobs | RAG / mandatory gate |
| `04-ingestion-report.png` + `ingestion-log.txt` | UI ingestion report; `docker compose logs ai-assistant-service \| findstr "ingested blob"` (PowerShell) or `grep` | RAG ingestion logs |
| `05-reingest-no-duplicates.png` | Second ingestion: all `skipped_unchanged`, same total chunks | Re-ingestion |
| `06-qdrant-collection.png` | http://localhost:6333/dashboard → `bank_policies` points count | Vector DB statistics |
| `07-cited-answers.png` | Assistant answers with citation chips (10 questions — or `eval/results/results.json` E1 rows) | Cited answers |
| `08-not-found.png` | Two "not found" answers | Threshold handling |
| `09-tool-call.png` | Explain transactions with tool trace | Function calling |
| `10-guardrails.png` | PII masked + injection blocked | Guardrails |
| `audit-log-sample.json` | Admin › AI audit log › "JSON sample" | Audit log, no unmasked PII |
| `11-token-cost.png` | Admin › Tokens & cost | Token logging, cost estimate |
| `12-experiments.png` | Admin › Experiments charts + recommended config | Experiments |
| `13-transfer-idempotent.png` | Receipt with "idempotent replay" badge | B4 |
| `14-403.png` | Postman 403 for another customer's account | B7 |
| `smoke-test.txt` | `python scripts/smoke_test.py --with-ingest > docs/evidence/smoke-test.txt` | B1–B7 + AI |
| `pytest.txt` | unit test output | Error-handling tests |
