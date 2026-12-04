# 02 · LLM fundamentals in this project

*Topic 5.2 — tokens, context window, parameters, cost, hallucination and grounding*

## Concepts (half-page note)

**Tokens.** A model reads and writes *tokens* — sub-word pieces produced by its tokenizer (gpt-4.1 uses the `o200k_base` encoding; roughly 4 English characters per token, and numbers such as "₹1,50,000" split into several tokens). Price, speed and limits are all counted in tokens, so the service counts them (with `tiktoken`) before calling the model and records the exact figures Azure returns in the response `usage` field (`prompt_tokens`, `completion_tokens`, `total_tokens`) for every call.

**Context window.** The maximum number of tokens the model can attend to in one request — system prompt + few-shot examples + retrieved passages + question + the answer it generates. gpt-4.1 has a very large window (~1M tokens), but a large window is not a reason to send more text: every extra token costs money and latency, and irrelevant passages dilute attention ("lost in the middle"). We therefore send only the top-k passages that pass a similarity threshold.

**Hallucination.** An LLM generates the most plausible continuation, not a verified fact. Asked "what is the cheque-bounce charge?", a model with no context will confidently produce a typical-sounding number that may not be this bank's. In a bank that is a mis-statement of fees or rights — a conduct and complaint risk.

**Why grounding is needed.** Grounding (RAG) supplies the approved text at question time and instructs the model to answer *only* from it, cite the passage, and say "not found" otherwise. We enforce it in code, not only in the prompt: no chunk above the threshold → no model call; JSON answer without a valid source label → withheld. Experiment E5 measures the difference (unsupported statements with vs without RAG).

## How it is implemented

| Requirement | Implementation | Where |
|---|---|---|
| Log prompt / completion / total tokens for every call | Read from `response.usage`; logged as JSON per call (`"msg":"llm call"`), summed per request, returned in the API response (`usage`), stored in the audit log; embedding tokens tracked separately | `app/llm.py`, `app/main.py`, `app/store.py` |
| Maximum input size | **2,000 characters** (`MAX_INPUT_CHARS`) and **400 tokens** (`MAX_INPUT_TOKENS`) after masking. Over the limit → rejected with a clear message (`rejected_length`), no model call. A real customer question is 10–60 tokens; 400 leaves room for a pasted paragraph while blocking prompt-stuffing attacks and runaway cost. | `app/guardrails.py`, `app/main.py` |
| Configurable temperature, top_p, max_tokens | Environment variables per task (see below); experiments override them per call | `app/config.py`, `.env` |
| Cost per 1,000 questions | Computed from the audit log token sums × configured prices; shown on **Admin › Tokens & cost** and `GET /ai/usage` | `app/store.py: usage_summary()` |

### Parameter choices per task

| Task | temperature | top_p | max_tokens | Why |
|---|---|---|---|---|
| Policy Q&A (RAG) | **0.1** (final value from E2) | 1.0 | 500 | Factual, repeatable answers; the same question should give the same fee every time. Not exactly 0 so wording stays natural; E2 shows the consistency trade-off. |
| Transaction explanation (tools) | **0.3** | 0.9 | 600 | Numbers come from tool data, so a little variety only affects phrasing; top_p 0.9 trims unlikely tokens. Longer limit for up to 10 transactions. |
| Grounding judge (E5) | 0.0 | 1.0 | 500 | Evaluation must be deterministic. |
| JSON repair retry | 0.0 | 1.0 | 500 | Only needs to restate the same content in valid JSON. |

Only one of temperature/top_p is normally tuned; we tune temperature and keep top_p at 1.0 for Q&A.

## Cost estimate

```
cost per question = prompt_tokens × input_price + completion_tokens × output_price + embedding_tokens × embedding_price
cost per 1,000 questions = average cost per question × 1,000
```
Prices are configured in `.env` (`PRICE_INPUT_PER_1M`, `PRICE_OUTPUT_PER_1M`, `PRICE_EMBEDDING_PER_1M`). Defaults are the published Azure list prices for **gpt-4.1 (Global Standard): $2.00 per 1M input tokens, $8.00 per 1M output tokens** and text-embedding-3-small $0.02 per 1M — check the Azure OpenAI pricing page for your region and deployment type and update `.env` before reporting.

**Illustrative calculation (before measurement).** With chunk size 600 and top-k 4, a RAG prompt is roughly 450 (system) + 300 (few-shot) + 4 × ~600 (context) + 30 (question) ≈ 3,200 prompt tokens, with ~120 completion tokens and ~15 embedding tokens:
3,200 × $2/1M + 120 × $8/1M + 15 × $0.02/1M ≈ **$0.0074 per question → ≈ $7.4 per 1,000 questions**.

> **Replace this paragraph with your measured numbers** from Admin › Tokens & cost after running the evaluation set (the page shows average prompt/completion/embedding tokens and cost per 1,000 questions, for answered questions and for all traffic — blocked and "not found" questions cost almost nothing because they never reach the chat model).

**How the token logs changed a design decision.** Per-call token logs make it visible that **retrieved context dominates the prompt** (in the estimate above ~2,400 of ~3,200 tokens; confirm the share with your measured logs) — the question itself is tiny. That is why top-k and chunk size are tuned in E3/E4 on *accuracy versus prompt tokens*, and why the threshold check runs **before** the chat call (a "not found" costs only an embedding).
