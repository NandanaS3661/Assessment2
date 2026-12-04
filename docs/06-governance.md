# 06 · Responsible AI note — governance, guardrails and deployment

*Topic 5.6 · one page*

## Risks
1. **Hallucinated fees, rates or deadlines** → customer detriment, mis-selling.
2. **Personal data exposure** — PII sent to the model or written to logs; one customer seeing another's data.
3. **Prompt injection / jailbreak** — revealing instructions, changing behaviour, exfiltrating data.
4. **Scope creep** — the assistant "approving" or "doing" transfers, or giving investment advice.
5. **Harmful or offensive content** in questions or answers.
6. **Over-reliance / no recourse** — customers trusting an uncertain answer with no route to a human.
7. **Cost and abuse** — scripted traffic running up token spend.

## Controls implemented
| Guardrail (brief) | How it works | Evidence |
|---|---|---|
| Input: **PII masking** | Card numbers (13–19 digits, Luhn + any 16-digit run), Aadhaar (12 digits, Verhoeff or 4-4-4 format), Indian/international phone numbers, e-mails, PAN and other long ID numbers are replaced with tokens (e.g. `[CARD_NUMBER ending 1111]`) **before** the question reaches the model, the logs or the audit store | `test_masks_card_aadhaar_phone_email`, UI badge "PII masked", audit row |
| Input: **prompt injection** | Pattern rules (override/ignore instructions, reveal system prompt, role hijack, DAN/jailbreak, prompt markup, disable safety, bulk data dumps) → blocked before any model call, logged at WARNING and audited as `blocked_injection`. Defence in depth: system prompt says to treat context as data; a **canary token** in the system prompt is checked on every output | `test_injection_blocked`, `test_output_leak_and_pii` |
| Input: **scope check** | Refuses non-banking topics, creative tasks, investment advice, action requests (transfer/approve/open/close…) and requests for another customer's data | `test_scope_rules`, G1 experiment |
| Output: **grounding** | No chunk above threshold → no model call; answer must cite valid source labels → otherwise withheld. **No source means no answer.** | `test_not_found_does_not_call_model`, `test_invalid_json_repaired_and_ungrounded_blocked` |
| Output: **safety** | Azure OpenAI content filter (default policy on the deployment); prompt-side 400 `content_filter` and `finish_reason=content_filter` are both caught and turned into a polite refusal (`content_filtered`), never a 500 | `test_content_filter_*` |
| Output: **no leakage** | Transaction tool scoped to the authenticated user (ownership verified by account-service); tool output minimised and masked; card/Aadhaar/PAN masked again on output | `test_tool_calling_scoped_to_owner`, Postman "Explain B's transactions as A" |
| **Disclaimer** | Every AI response carries "AI-generated … not financial advice …" | API field `disclaimer`, UI |

**Governance**
* **Audit log** for every AI request (`/ai/audit`, Admin › AI audit log): timestamp, user ID, correlation ID, endpoint, use case, prompt template + version, model and embedding deployments, prompt/completion/embedding tokens, retries, cost, retrieved sources with scores, guardrail outcome and flags, **masked** question, answer excerpt, confidence, escalation, latency, tool calls. Stored in SQLite + append-only JSONL. **No unmasked PII** (`test_injection_and_pii_never_reach_model_or_audit`).
* **Per-user rate limit** on the AI endpoints (`AI_RATE_LIMIT_PER_MINUTE`, default 10) plus gateway per-IP / per-user / login limits.
* **Human escalation**: "talk to a human / agent / customer care" or model confidence < `LOW_CONFIDENCE_THRESHOLD` (0.5) → escalation record + message to the user; admins work the queue at Admin › Escalations.
* **Versioned prompts** with a changelog; template version recorded with every answer.
* **Deployment**: one Dockerfile per service, non-root containers, health checks, startup ordering, single `docker compose up`, secrets only in `.env` (git-ignored) and scoped per container; `scripts/check_secrets.py`.

## Controls not implemented — and why
| Control | Why not (prototype) | Production plan |
|---|---|---|
| ML-based injection / jailbreak classifier (e.g. Azure AI Content Safety **Prompt Shields**) | Pattern rules are transparent and testable; a classifier adds a second Azure resource | Add Prompt Shields before the model call; keep rules as a fast first layer |
| NER-based PII detection (names, addresses) | Regexes cover the identifiers named in the brief; names are needed to explain transfers | Azure AI Language PII detection on input and logs |
| Groundedness detection service | We enforce citations + threshold + LLM-judge in experiments | Azure AI Content Safety groundedness check on answers |
| Persistent / distributed rate limits | In-memory windows reset on restart and don't span replicas | Redis or API Management policies |
| Immutable, centrally retained audit | Local SQLite/JSONL is enough for the demo | Log Analytics / immutable blob storage with retention policy |
| Conversation memory | Each question is answered independently, which keeps grounding auditable | Add short history with the same guardrails |
| Bias & accessibility review, red-team exercise | Out of time scope | Formal review before any customer pilot |

## Residual risks we would still flag in the viva
* A *paraphrased* injection that avoids our patterns ("disregard what you were told before") is still treated as data by the model and cannot reach tools or other customers' data — but could change the tone of an answer.
* A customer's **name** or an address typed in free text is not masked; it would appear (masked of numbers) in the audit log. Detection: periodic scan of `audit.jsonl` with a PII detector; alert on hits.
* Policy documents themselves could be wrong or outdated — RAG faithfully repeats them; document ownership and review dates are a business control.
