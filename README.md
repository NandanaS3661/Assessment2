# Kestrel Bank — AI-Enabled Bank Application on Microservices

**EY AI Training Programme · Assessment 2 (Capstone)**
A retail bank rebuilt as eight microservices, with a customer-facing AI Assistant that answers from the bank's own policy documents (RAG over **Azure Blob Storage** + **Azure OpenAI**), explains a customer's own transactions with **function calling**, and is wrapped in guardrails, an audit log and documented experiments.

> Kestrel Bank is a fictional bank created for training. All documents in `sample-docs/` are invented.

```
Web UI (nginx :3000) ──► api-gateway (:8000) ──► auth · customer · account · transaction · notification · document · ai-assistant
                                                     │        │         │          │   └─ RabbitMQ ─┘        │            │
                                                  Postgres Postgres  Postgres   Postgres            Azure Blob   Qdrant + Azure OpenAI
```

---

## 1. What is in the box

| Area | Where |
|---|---|
| 8 microservices (FastAPI, Python 3.12), one Dockerfile each, own data store each | `services/` |
| Interactive web UI (dashboard, transfers, statement, AI chat, admin consoles) | `ui/` |
| One-command deployment (Postgres ×4, RabbitMQ, Qdrant, 8 services, UI) | `docker-compose.yml` |
| Versioned prompt templates (few-shot, JSON contract, tool calling) | `prompts/` |
| Bank policy documents for RAG (5 PDFs + 1 TXT, plus a DOCX for the live demo) | `sample-docs/` |
| Evaluation set (18 questions incl. unanswerable, attacks, PII) + experiment results | `eval/` |
| Use-case note, LLM fundamentals, prompt/RAG notes, experiments, governance, architecture | `docs/` |
| Postman collection (56 requests, with tests) + VS Code REST Client file | `postman/` |
| Smoke test (B1–B7 + AI), secret scanner, document generator | `scripts/` |
| Unit tests for guardrails, error handling (429 / timeout / content filter), RAG, tool scoping, experiments | `services/ai-assistant-service/tests/` |

Requirement-to-file map: see [`docs/submission-checklist.md`](docs/submission-checklist.md).

---

## 2. Prerequisites

* **Docker Desktop** (Windows/macOS) or Docker Engine + Compose v2 (Linux). Give Docker at least 4 GB RAM.
* **VS Code** (recommended extensions are suggested automatically from `.vscode/extensions.json`: Python, Docker, REST Client, YAML, Mermaid preview).
* **Python 3.10+** on your machine — only for the smoke test and helper scripts (they use the standard library).
* An **Azure subscription** with:
  * an **Azure OpenAI** resource (or Azure AI Foundry project) with **two deployments**: a chat model (e.g. `gpt-4.1`) and an embedding model (e.g. `text-embedding-3-small`);
  * a **Storage account** (Blob) — the app creates the `bank-policies` container itself.

---

## 3. Azure setup (one time)

### 3a. Azure OpenAI deployments
**Portal:** Azure AI Foundry → your resource → *Deployments* → *Deploy model*:
1. Chat: `gpt-4.1` (Global Standard). Note the **deployment name**.
2. Embeddings: `text-embedding-3-small`. Note the **deployment name**.
3. *Keys and Endpoint* → copy **Endpoint** and **Key 1**.

**Azure CLI alternative:**
```bash
az cognitiveservices account deployment create -g <rg> -n <aoai-resource> \
  --deployment-name gpt-4.1 --model-name gpt-4.1 --model-version 2025-04-14 --model-format OpenAI --sku-name GlobalStandard --sku-capacity 50
az cognitiveservices account deployment create -g <rg> -n <aoai-resource> \
  --deployment-name text-embedding-3-small --model-name text-embedding-3-small --model-version 1 --model-format OpenAI --sku-name Standard --sku-capacity 50
az cognitiveservices account keys list -g <rg> -n <aoai-resource>
```
Both endpoint styles work: `https://<resource>.openai.azure.com/` (uses `AZURE_OPENAI_API_VERSION`) or `https://<resource>.openai.azure.com/openai/v1`.

### 3b. Blob Storage
**Portal:** Storage accounts → *Create* (Standard, LRS) → *Security + networking › Access keys* → copy **Connection string**.
**CLI:**
```bash
az storage account create -g <rg> -n <storageacct> -l centralindia --sku Standard_LRS
az storage account show-connection-string -g <rg> -n <storageacct> -o tsv
```
The container `bank-policies` is created automatically by `document-service` on start (or create it yourself: `az storage container create -n bank-policies --connection-string "<conn>"`).

---

## 4. Configure

```powershell
# PowerShell (Windows)                     # bash (macOS/Linux)
Copy-Item .env.example .env                 cp .env.example .env
code .env                                   code .env
```
Fill in `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_CHAT_DEPLOYMENT`, `AZURE_OPENAI_EMBEDDING_DEPLOYMENT`, `AZURE_STORAGE_CONNECTION_STRING`, and set long random values for `JWT_SECRET` and `INTERNAL_SERVICE_TOKEN`
(e.g. `python -c "import secrets;print(secrets.token_urlsafe(48))"`).
Also set `PRICE_*_PER_1M` to the **current** price of your deployment from the Azure OpenAI pricing page (defaults: gpt-4.1 Global Standard $2.00 in / $8.00 out per 1M tokens, text-embedding-3-small $0.02).

`.env` is git-ignored. Each container receives only the variables it needs (see `docker-compose.yml`).

---

## 5. Start — one command

```bash
docker compose up --build -d
```
First build takes a few minutes. Then:

| URL | What |
|---|---|
| http://localhost:3000 | **Web UI** |
| http://localhost:8000/health/all | All services' health through the gateway |
| http://localhost:8000/docs | Gateway OpenAPI |
| http://localhost:15672 | RabbitMQ console (user/pass from `.env`, default `bank` / `bank_pw`) |
| http://localhost:6333/dashboard | Qdrant dashboard (vector collections) |

`docker compose ps` should show every service **healthy** (startup order is enforced with `depends_on: condition: service_healthy`).
Admin login (seeded from `.env`): **admin@bank.local / Admin@12345** — change it in `.env`.

Stop: `docker compose down` · wipe all data: `docker compose down -v`.

---

## 6. Load the documents and run the smoke test

```bash
# uploads sample-docs/*.pdf|txt to Blob via document-service, runs ingestion twice (checks no duplicates),
# then runs B1-B7 and the AI checks
python scripts/smoke_test.py --with-ingest
```
Or in the UI: log in as admin → **Documents & RAG** → drag the files from `sample-docs/` (not the `demo-` one) → **Run ingestion**.

Unit tests (no Azure needed — they use a fake client):
```bash
docker compose exec ai-assistant-service sh -c "pip install -q -r requirements-dev.txt && python -m pytest -q"
```

---

## 7. Run the experiments (E1–E6)

UI: admin → **Experiments** → *Run selected*. Or CLI:
```bash
docker compose exec ai-assistant-service python -m app.experiments E1 E2 E3 E4 E5 E6 G1
```
Results land in `eval/results/` (`experiment_log.csv`, `results.json`, `report.md`, `recommended.env`).
Copy the recommended values into `.env`, `docker compose up -d ai-assistant-service`, and **commit `eval/results/`**.
See [`docs/05-experiments.md`](docs/05-experiments.md). (On Linux, if the bind mount is not writable for the container user, results go to the `ai-data` volume and can be downloaded from the Experiments page.)

---

## 8. Live demo (Section 8 of the brief)
Step-by-step script with exact clicks and expected results: [`docs/demo-script.md`](docs/demo-script.md).

## 9. Working in VS Code
* Open the folder → accept the recommended extensions.
* **Docker** sidebar: view containers, logs (`ai-assistant-service` logs show every token count), restart a service.
* `postman/requests.http`: send requests directly from VS Code with REST Client.
* Run one service outside Docker for debugging: `cd services/account-service && pip install -r requirements.txt && uvicorn app.main:app --reload --port 8103` (set the env vars it needs; SQLite is used if `DATABASE_URL` is not set).
* Regenerate or customise the documents: `pip install reportlab python-docx && python scripts/generate_sample_docs.py` (then update `eval/eval_set.json`).

## 10. Before you submit
```bash
python scripts/check_secrets.py        # fails if anything that looks like a key is in the repo
git status                             # .env must NOT be listed
```
Then tick [`docs/submission-checklist.md`](docs/submission-checklist.md) and capture the screenshots listed in [`docs/evidence/README.md`](docs/evidence/README.md).

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `ai` / `document` show **DEGRADED** in health | `.env` Azure values missing or wrong; `docker compose logs ai-assistant-service` |
| Chat answers "Azure OpenAI configuration error" | Deployment name in `.env` must be the *deployment* name, not the model name |
| Every question returns "not found" | Run ingestion first; or lower `SIMILARITY_THRESHOLD` (calibrate with E6) |
| 429 from the assistant | Per-user limit `AI_RATE_LIMIT_PER_MINUTE` (default 10) — wait a minute, or raise it for experiments |
| Port already in use | Change the left side of `ports:` in `docker-compose.yml` (e.g. `3001:80`) |
| Windows line-ending errors | The repo has `.gitattributes` forcing LF; re-clone after `git config core.autocrlf false` |
| Fonts look plain offline | The UI falls back to system fonts when Google Fonts is unreachable |
