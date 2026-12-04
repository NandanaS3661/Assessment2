# Architecture — Kestrel Bank on Microservices with a GenAI Assistant

*Deliverable D2 · service diagram, data ownership, event flow, AI flow*

## 1. Context and goals

The bank is replacing a monolith with independently deployable services and adding an AI Assistant that (a) answers product, fee and policy questions **only** from approved documents, with citations, and (b) explains a signed-in customer's **own** transactions in plain language. Non-goals for the prototype: real payments rails, real KYC providers, multi-region deployment.

Design priorities, in order: **correct service boundaries → safety of the AI feature → evidence (logs, audit, experiments) → simplicity**.

## 2. Service diagram

```mermaid
flowchart LR
  UI[Web UI<br/>nginx :3000] -->|/api/*| GW[api-gateway :8000<br/>routing · JWT check · rate limit · correlation ID]
  PM[Postman / REST Client] --> GW
  GW -->|POST /auth/validate| AUTH[auth-service]
  GW --> CUS[customer-service]
  GW --> ACC[account-service]
  GW --> TXN[transaction-service]
  GW --> NOT[notification-service]
  GW --> DOC[document-service]
  GW --> AI[ai-assistant-service]
  AUTH --- ADB[(authdb<br/>Postgres)]
  CUS --- CDB[(customerdb<br/>Postgres)]
  ACC --- AcDB[(accountdb<br/>Postgres)]
  TXN --- TDB[(transactiondb<br/>Postgres + outbox)]
  NOT --- NDB[(SQLite + delivery log)]
  DOC --- BLOB[(Azure Blob Storage<br/>bank-policies)]
  AI --- QD[(Qdrant<br/>vector DB)]
  AI --- AUD[(Audit store<br/>SQLite + JSONL)]
  AI -->|chat + embeddings| AOAI[Azure OpenAI<br/>gpt-4.1 · text-embedding-3-small]
  AI -->|read blobs for ingestion| BLOB
  ACC -->|REST: profile exists?| CUS
  TXN -->|REST: ownership, atomic transfer| ACC
  AI -->|tool: ownership + statement| ACC
  AI -->|tool: statement| TXN
  AUTH -. user.login .-> MQ{{RabbitMQ<br/>exchange bank.events}}
  TXN -. transfer.completed .-> MQ
  MQ -. durable queue .-> NOT
```

## 3. Services and data ownership

| Service | Responsibility | Owns (no other service touches it) | Talks to |
|---|---|---|---|
| **api-gateway** | Single entry point; route table; validates every bearer token with auth-service (60 s cache); per-IP, per-user and login rate limits; strips client-supplied identity headers and injects trusted `X-User-*`; adds `X-Correlation-ID` | nothing | all services |
| **auth-service** | Register, login, JWT (HS256) issue + validation, roles `CUSTOMER`/`ADMIN`; seeds the admin; publishes `user.login` | `authdb.users` | RabbitMQ |
| **customer-service** | Customer profile, KYC status (admin can change) | `customerdb.customers` | — |
| **account-service** | Open/list/view accounts; **the only place balances live**; idempotent internal debit/credit and atomic transfer | `accountdb.accounts`, `accountdb.applied_operations` | customer-service |
| **transaction-service** | Deposit, withdraw, transfer, statement (date filter, newest first, running balance); transactional outbox | `transactiondb.transactions`, `transactiondb.outbox_events` | account-service, RabbitMQ |
| **notification-service** | Consumes `transfer.completed`, `transaction.*`, `user.login`; records notifications; simulated e-mail log | SQLite `notifications` + `notifications.log` | RabbitMQ |
| **document-service** | Upload/list/fetch/delete policy documents (ADMIN only), validates type/size | Azure Blob container `bank-policies` | Azure Blob |
| **ai-assistant-service** | `/ai/chat`, RAG pipeline, ingestion, prompt templates, guardrails, tool calling, audit log, usage/cost, experiments | Qdrant collection `bank_policies`; audit SQLite + JSONL | Azure OpenAI, Azure Blob (read), account-, transaction-service |

**Why one database per service?** Each service can change its schema, scale and fail independently; a shared database would couple deployments (one migration breaks another service), let services bypass each other's business rules (e.g. updating a balance without the idempotency ledger), and blur ownership of data. Cross-service data is obtained only through APIs or events.

## 4. Inter-service rules (as implemented)

* **Synchronous REST** with `httpx` and a timeout (`HTTP_TIMEOUT_SECONDS`, default 5 s). A timeout returns **504 `UPSTREAM_TIMEOUT`**, an unreachable service **503 `SERVICE_UNAVAILABLE`**, and a downstream error is re-raised with the same status and code (`services/*/app/common.py → call_service`).
* **Structured JSON errors everywhere**: `{"error": {"status", "code", "message", "details"}, "correlation_id", "service"}`.
* **`/health`** on every service, returning JSON with dependency checks; the gateway aggregates them at `/health/all` (used by the UI and Compose health checks).
* **Correlation ID**: the gateway creates/propagates `X-Correlation-ID`; every service logs it on every line (JSON logs), forwards it on REST calls, and puts it into events, notifications and the AI audit record.
* **Internal trust**: services only accept requests carrying `X-Internal-Token` (shared secret held by gateway + services); `/internal/*` endpoints are never routed by the gateway.

## 5. Money movement and event flow

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant G as api-gateway
  participant T as transaction-service
  participant A as account-service
  participant Q as RabbitMQ
  participant N as notification-service
  C->>G: POST /transactions/transfer {from, to, amount, requestId}
  G->>G: validate JWT (auth-service), rate limit, add X-User-*, X-Correlation-ID
  G->>T: forward
  T->>T: requestId already used by this user? → return original result (idempotent replay)
  T->>A: GET /accounts/{from} (as caller) → 403 if not owner
  T->>A: POST /internal/transfer {operation_id=user:TRANSFER:requestId}
  A->>A: one DB transaction: lock both rows (sorted), check funds,<br/>debit + credit, insert applied_operations (UNIQUE operation_id)
  A-->>T: balances after
  T->>T: one DB transaction: TRANSFER_OUT + TRANSFER_IN rows + outbox event
  T-->>C: 201 receipt (does not wait for notifications)
  loop outbox publisher (every 1.5 s)
    T->>Q: publish transfer.completed (persistent)
  end
  Q->>N: deliver (durable queue)
  N->>N: insert notification (UNIQUE event_id → duplicates ignored)
```

* **Atomicity** — the debit and credit are one SQL transaction in the service that owns balances; rows are locked in a fixed order to avoid deadlocks.
* **Idempotency** — enforced twice: transaction-service (`UNIQUE(user_id, request_id, account_id, txn_type)`) and account-service (`UNIQUE operation_id`). If transaction-service crashed after the money moved, a retry with the same requestId gets the stored result from account-service and records the ledger — no double debit.
* **Notification-service down?** Transfers still succeed. Events stay in the outbox (RabbitMQ down) or in the durable queue (consumer down) and are processed when it returns; `event_id` de-duplication makes redelivery safe.

## 6. AI flow

```mermaid
flowchart TB
  Q[Question from customer] --> RL{per-user AI<br/>rate limit}
  RL -->|over| R429[429 + audit]
  RL --> IG[Input guardrails<br/>length/tokens · PII masking · injection · scope · advice · human request]
  IG -->|blocked / refused / escalated| SAFE[Safe message + audit]
  IG -->|transaction intent| TOOL[Function calling:<br/>model requests get_recent_transactions]
  TOOL --> OWN{caller owns<br/>account?}
  OWN -->|no| DENY[tool error → 'access denied']
  OWN -->|yes| DATA[statement from transaction-service<br/>minimised + masked] --> GEN2[gpt-4.1 explains → JSON]
  IG -->|policy question| EMB[embed masked question]
  EMB --> TOPK[Qdrant top-k]
  TOPK --> TH{any chunk ≥<br/>threshold?}
  TH -->|no| NF[“I could not find this…” — no chat call]
  TH -->|yes| PROMPT[prompt template vX + cited context]
  PROMPT --> GEN[gpt-4.1 JSON mode] --> VAL[schema validation · repair once]
  VAL --> GR{found + valid source<br/>labels?}
  GR -->|no| NF
  GR -->|yes| OG[output guardrails: PII, leak canary] --> ANS[answer + sources + confidence + usage + disclaimer]
  ANS --> LOW{confidence < 0.5?} -->|yes| ESC[escalation record]
  ANS --> AUDIT[(audit log)]
```

**Ingestion** (`POST /ai/ingest`, ADMIN): list blobs → skip blobs whose ETag is already indexed → download → extract text per page (PDF pages, DOCX page breaks, TXT form feeds) → token windows (`CHUNK_SIZE_TOKENS`, `CHUNK_OVERLAP_TOKENS`) that record start/end page → embeddings → upsert into Qdrant with metadata `{doc_name, blob_path, page, page_end, chunk_id, chunk_index, upload_date, etag, content_hash, token_count}` → remove chunks of deleted blobs. Chunk IDs are `uuid5(blob, size, overlap, index)`, so re-ingestion overwrites instead of duplicating.

## 7. Security summary

| Concern | Control |
|---|---|
| Authentication | JWT (HS256, 60 min) issued only by auth-service; gateway validates every protected call |
| Authorisation | Role checks (`ADMIN` for documents, ingestion, audit, usage, experiments); ownership checks in account-service (403) reused by transaction-service and by the AI tool |
| Header spoofing | Gateway strips `X-User-*`/`X-Internal-Token` from clients; services require the internal token |
| Brute force / abuse | Login/register limit per IP, gateway per-IP and per-user limits, AI per-user limit |
| Secrets | Only in `.env` (git-ignored); each container receives only its variables; `scripts/check_secrets.py` |
| PII | Masked before the model, logs and audit; PAN masked in API responses; account numbers masked in events |
| Containers | Non-root user in every service image; health checks; restart policy |

## 8. Deployment

`docker compose up --build -d` starts 4 Postgres instances, RabbitMQ, Qdrant, the 8 services and the UI on one bridge network. Start order uses health checks (`depends_on: condition: service_healthy`). Only the UI (3000), gateway (8000) and the two infrastructure consoles are published to the host.

**Moving to a managed environment (e.g. AKS / Azure Container Apps):** images to Azure Container Registry; secrets from **Azure Key Vault** via managed identity (and keyless Entra ID auth to Azure OpenAI and Blob instead of keys); Postgres → Azure Database for PostgreSQL (one database per service); RabbitMQ → Azure Service Bus topics; Qdrant → managed Qdrant or Azure AI Search; audit → Log Analytics / immutable storage; gateway → Azure API Management or an ingress controller; scaling with HPA/KEDA on queue depth and CPU; monitoring with Application Insights (OpenTelemetry traces keyed by the correlation ID), alerts on 5xx, 429 and token spend.
