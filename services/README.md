# Services

Every service is an independent FastAPI app with its own `Dockerfile`, `requirements.txt` and data store. They share no code at runtime — `app/common.py` (logging, correlation ID, errors, REST client) is deliberately copied into each service.

| Service | Container port | Data store | Key endpoints (via gateway :8000) |
|---|---|---|---|
| api-gateway | 8000 (published) | — | `/health`, `/health/all`, routes everything else |
| auth-service | 8000 | Postgres `authdb` | `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, internal `POST /auth/validate` |
| customer-service | 8000 | Postgres `customerdb` | `POST /customers`, `GET/PUT /customers/me`, admin `GET /customers`, `PUT /customers/{id}/kyc` |
| account-service | 8000 | Postgres `accountdb` | `POST /accounts`, `GET /accounts`, `GET /accounts/{id}`; internal `/internal/...` |
| transaction-service | 8000 | Postgres `transactiondb` | `POST /transactions/deposit|withdraw|transfer`, `GET /accounts/{id}/statement?from=&to=`, admin `GET /transactions/outbox` |
| notification-service | 8000 | SQLite + log file (volume) | `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all` |
| document-service | 8000 | Azure Blob `bank-policies` | `POST /documents`, `GET /documents`, `GET /documents/{name}`, `DELETE /documents/{name}` (ADMIN) |
| ai-assistant-service | 8000 | Qdrant + SQLite audit (volume) | `POST /ai/chat`, `POST /ai/explain-transactions`, `POST /ai/ingest`, `GET /ai/audit`, `GET /ai/usage`, `/ai/experiments/*`, `/ai/vector/*`, `/ai/prompts`, `/ai/config`, `/ai/escalations` |

Run one service locally for debugging (SQLite is used when `DATABASE_URL` is unset):
```bash
cd services/customer-service
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
INTERNAL_SERVICE_TOKEN=dev uvicorn app.main:app --reload --port 8102
```
