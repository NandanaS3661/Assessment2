# Submission checklist and requirement map

## Appendix E checklist
- [ ] Repository link with commit history (commit regularly — see "Suggested commit plan" below)
- [ ] README tested on a clean clone (`git clone … && cp .env.example .env && docker compose up --build -d`)
- [ ] `docker compose up` starts every service (`docker compose ps` all healthy)
- [ ] All core banking acceptance checks pass (B1–B7) — `python scripts/smoke_test.py`
- [ ] Five or more documents present in Azure Blob Storage (screenshot)
- [ ] Vector database populated; ingestion re-run does not duplicate chunks (`--with-ingest` checks it)
- [ ] Cited answers and "not found" behaviour demonstrated
- [ ] Token usage logged for every AI call (logs + Admin › Tokens & cost)
- [ ] PII masking and injection blocking demonstrated
- [ ] Audit log sample included, with no unmasked PII (`docs/evidence/audit-log-sample.json`)
- [ ] Experiment log with E1 to E5 and a final configuration (`eval/results/*` committed, `docs/05-experiments.md` filled)
- [ ] No secrets in the repository (checked) — `python scripts/check_secrets.py`
- [ ] Architecture document, governance note and Postman collection included

## Mandatory gates
| Gate | How this repo satisfies it |
|---|---|
| No secrets or keys committed | `.env` git-ignored; `.env.example` has placeholders; scanner script |
| Azure OpenAI only; documents read from Azure Blob | `app/llm.py` uses only `AzureOpenAI`/Azure v1 endpoint; ingestion reads blobs with `azure-storage-blob` (`app/documents.py`) |
| Starts locally from a clean clone using the README | One command `docker compose up --build -d`; health-ordered startup |

## Requirement → implementation map
| Requirement | Files |
|---|---|
| 3.1 Eight services, own codebase/container/store | `services/*/` (each has `Dockerfile`, `requirements.txt`, `app/`), `docker-compose.yml` |
| 3.3 REST with timeouts + clear errors | `services/*/app/common.py` (`call_service`, `ApiError`, handlers) |
| 3.3 Transfer event → notification | `transaction-service` outbox publisher → RabbitMQ → `notification-service` consumer |
| 3.3 `/health`, structured JSON errors | every `app/main.py`; gateway `/health/all` |
| 3.3 Correlation ID logged everywhere | `common.py` middleware + JSON logger; propagated in REST headers, events, audit |
| B1 register/login/JWT, 401/200 | `auth-service`, `api-gateway` |
| B2 profile + account, number generated, balance 0 | `customer-service`, `account-service` |
| B3 deposit/withdraw, insufficient funds message | `transaction-service` → `account-service /internal/accounts/{id}/post` |
| B4 atomic, idempotent transfer | `account-service /internal/transfer`, `transaction-service /transactions/transfer` |
| B5 statement with date filter, newest first, running balance | `transaction-service GET /accounts/{id}/statement` |
| B6 notification without the transfer waiting | outbox + RabbitMQ + `notification-service` |
| B7 own data only → 403 | `account-service _owned()`; reused by transaction-service and the AI tool |
| 5.1 Use-case note | `docs/01-use-cases.md` |
| 5.2 Token logging, input cap, parameters, cost, note | `app/llm.py`, `app/tokens.py`, `app/config.py`, `app/store.py`, `docs/02-llm-fundamentals.md` |
| 5.3 Azure OpenAI API, versioned templates, few-shot, validated JSON, tool calling, error handling + tests | `app/llm.py`, `prompts/`, `app/rag.py`, `app/explainer.py`, `tests/test_llm_errors.py` |
| 5.4 Blob → chunk/overlap/metadata → embeddings → Qdrant; re-ingestion; top-k; citations; threshold | `document-service`, `app/documents.py`, `app/ingestion.py`, `app/vectorstore.py`, `app/rag.py`, `docs/04-rag.md` |
| 5.5 E1–E5 (+E6, G1), eval set, log, final config | `app/experiments.py`, `eval/`, `docs/05-experiments.md` |
| 5.6 Guardrails, audit, rate limit, escalation, RAI note, deployment | `app/guardrails.py`, `app/store.py`, `app/main.py`, `docs/06-governance.md`, `docker-compose.yml` |
| D2 Architecture | `docs/architecture.md` |
| D3 API collection | `postman/bank-genai-capstone.postman_collection.json`, `postman/requests.http`, gateway `/docs` |
| D9 Demo | `docs/demo-script.md`, `docs/viva-prep.md` |

## Suggested commit plan (regular commits are assessed)
1. `chore: repo skeleton, compose, env template`
2. `feat(auth,gateway): JWT login and routing`
3. `feat(customer,account): profiles and accounts`
4. `feat(transaction): deposit/withdraw/transfer + idempotency`
5. `feat(notification): outbox + RabbitMQ consumer`
6. `feat(document): Azure Blob upload/list/delete`
7. `feat(ai): ingestion + RAG with citations + threshold`
8. `feat(ai): prompt templates, JSON validation, tool calling`
9. `feat(ai): guardrails, audit log, rate limit, escalation`
10. `test(ai): guardrail and error-handling tests`
11. `feat(ui): web client`
12. `exp: E1-E6 results and final configuration`
13. `docs: architecture, governance, evidence`
