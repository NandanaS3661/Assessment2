# 01 · Generative AI use cases for Kestrel Bank

*Topic 5.1 — Introduction to Generative AI*

Generative AI is useful to a retail bank where people must read and interpret large amounts of text (policies, statements, complaints) and where a fluent, plain-language answer saves time. It is risky where an answer creates a financial or legal commitment, so every use case below names its value, data, and the risk if the model is wrong.

## Candidate use cases

| # | Use case | Value | Data needed | Risk if wrong | Decision |
|---|---|---|---|---|---|
| 1 | **Policy & product Q&A (RAG)** — customers ask about fees, minimum balance, disputes, loans, privacy | Fewer branch/call-centre queries; consistent answers 24×7; every answer traceable to an approved document | Approved policy documents in Azure Blob Storage | Wrong fee or deadline → customer loss, complaint, mis-selling finding | **Implemented** — grounded, cited, "not found" when unsupported |
| 2 | **Explain my recent transactions** in plain language | Customers understand charges and transfers without calling; fewer "what is this debit?" queries | The signed-in customer's own statement, fetched by a tool | Mis-stated amount, or **leaking another customer's data** | **Implemented** — function calling with server-side ownership check |
| 3 | Complaint triage & summarisation for staff | Faster routing, consistent categorisation, SLA tracking | Complaint text, product, history | Mis-routed urgent fraud case; biased prioritisation | Not implemented (needs human-in-the-loop design) |
| 4 | Agent-assist drafting replies to customer e-mails | Staff productivity, tone consistency | Customer message, policy docs, CRM notes | Promise the bank can't keep; PII in prompts | Not implemented |
| 5 | KYC document data extraction (Azure AI Document Intelligence + LLM checks) | Faster onboarding | ID documents | Identity fraud passes; regulatory breach | Not implemented (regulated decision) |

## What we implemented and why

* **(a) Policy & product Q&A via RAG** — high value, low data sensitivity (public policy documents), and the main risk (hallucination) is controllable with grounding, a similarity threshold, mandatory citations and a safe "not found" answer.
* **(b) Plain-language explanation of the logged-in customer's recent transactions** — high value; the main risk (data leakage) is controlled by never putting data in the prompt up front: the model must call `get_recent_transactions`, and the service checks ownership before running it.

Both live in `ai-assistant-service` and are exposed as `POST /ai/chat` (routes by intent) and `POST /ai/explain-transactions`.

## What generative AI must NOT do in this bank

* **Approve, initiate or promise** a transfer, payment, loan, limit change, refund or account change — the assistant refuses action requests and points to the app's Transfers page / branch.
* Give **investment, tax or personal financial advice** ("should I invest…", "which fund…").
* **Decide** credit, KYC, fraud or complaint outcomes — these stay with authorised staff and rule-based systems.
* Reveal **other customers' data**, its own system prompt, or any internal identifiers.
* Answer policy questions **from its general knowledge** — only from the bank's approved documents; otherwise say it could not find the answer.
* Store or log **unmasked personal data** (card, Aadhaar, phone, e-mail, PAN).

Every response carries the notice: *"AI-generated response… not financial advice"*, and users can ask for a human at any time.
