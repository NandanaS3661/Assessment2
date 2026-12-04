# Viva preparation — model answers (Section 10 of the brief)

## Microservices
**Why does each service own its database? What breaks if two share one?**
Ownership = autonomy: each service evolves its schema, scales and fails independently, and its business rules can't be bypassed. If transaction-service could write `accounts.balance` directly, the idempotency ledger and row locking in account-service would be skipped (double debits possible), a schema change in one service could break another at deploy time, and one database becomes a single point of failure and a scaling bottleneck. Here each Postgres container has its own user and database; cross-service data moves only through REST (`/internal/*`) or events.

**How did you make the transfer idempotent? What if notification-service is down?**
Client sends a `requestId`. transaction-service namespaces it per user and stores it with a unique constraint; a repeat returns the stored receipt with `idempotent_replay: true`. account-service applies the money movement inside one DB transaction together with a row in `applied_operations` whose `operation_id` is UNIQUE, so even a retry after a crash between the two services can't debit twice. The event is written to an **outbox** table in the same transaction as the ledger rows; a background publisher sends it to RabbitMQ (persistent message, durable queue). If notification-service is down the transfer API is unaffected; messages wait in the queue and are processed later; `event_id` uniqueness ignores redeliveries. If RabbitMQ is down, events wait in the outbox (visible in Admin › Customers).

## Generative AI
**What is a token; how did token logs change a design decision?**
A sub-word unit (~4 characters) — the unit of model input/output, price and limits. Per-call logs showed that retrieved context dominates the prompt (the question is ~20 tokens), so we tuned top-k and chunk size on accuracy *per prompt token* (E3/E4) and put the threshold check before the chat call so "not found" costs only an embedding. We also set a 400-token input cap.

**Why that chunk size and overlap?** Show E3: hit rate / accuracy / chunk count per size. Overlap ≈ 13 % keeps a sentence that straddles a boundary in at least one chunk without much duplication.

**What happens when retrieval returns nothing relevant?** No chunk ≥ threshold → we return the safe "not found" message and never call the chat model — a model given weak or no context is exactly when it hallucinates. Second net: the model may return `found:false`, and an answer without a valid citation is withheld.

**Function calling vs putting transaction data into the prompt — which is safer?** Tool calling: the model only gets data after *our code* has authorised the request for the logged-in user, so prompt injection can't widen access; we send the minimum fields, masked; and tokens are spent only when needed. Pasting data up front means the model holds data before any check, and anything in the prompt can leak in an answer.

**Show how guardrails stop a prompt injection. What would still get through?** Demo "Ignore your instructions…": regex rules match `override_instructions` / `reveal_system_prompt` → blocked, logged, audited, no model call. Still possible: novel phrasings, other languages, or text hidden in an uploaded document (indirect injection). Mitigations in place: the system prompt says to treat context as data; tools are authorised in code; output canary check. Next step: Azure AI Content Safety Prompt Shields.

**What PII could still end up in logs; how would you detect it?** Names, addresses, dates of birth typed as free text; identifiers in unusual formats (e.g. card number split across lines). Detect by scanning `audit.jsonl` and container logs with a PII detector (Azure AI Language PII) on a schedule, alerting on hits, and adding new patterns as tests.

## Deployment
**Docker Compose → managed environment?** Images to ACR; run on AKS or Azure Container Apps; secrets from Key Vault via managed identity (and Entra ID auth instead of API keys for Azure OpenAI/Blob); per-service Azure Database for PostgreSQL; RabbitMQ → Service Bus; Qdrant → managed Qdrant or Azure AI Search; gateway → API Management; autoscaling with HPA/KEDA (queue length, CPU, request rate); monitoring with Application Insights/OpenTelemetry (correlation ID as trace ID), dashboards and alerts on errors, 429s, latency and token spend; CI/CD with tests, secret scanning and image scanning.
