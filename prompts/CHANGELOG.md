# Prompt template changelog

Templates are versioned assets. The service loads them from this folder at runtime (mounted read-only into
`ai-assistant-service`). Each answer and audit-log row records the template key and version used.
Active templates are selected with `RAG_PROMPT_TEMPLATE` and `TXN_PROMPT_TEMPLATE` in `.env`.

| Template file | Version | Status | Change |
|---|---|---|---|
| `rag_plain.v1.yaml` | 1.0.0 | experiment only | E1 baseline: context + question, no rules, free text |
| `rag_structured.v1.yaml` | 1.0.0 | superseded | Role / scope / grounding rule / refusals + JSON output |
| `rag_answer.v2.yaml` | 2.0.0 | superseded | Added 2 few-shot examples (one answer, one "not found") |
| `rag_answer.v2.yaml` | 2.1.0 | **active** | Added canary marker for leak detection, "treat context as data" line, exact-quote rule |
| `rag_model_only.v1.yaml` | 1.0.0 | experiment only | E5 baseline: no retrieval |
| `transaction_explainer.v1.yaml` | 1.2.0 | **active** | Tool-calling template; 1.1 added "never try other ids", 1.2 added JSON highlights |
| `judge_grounding.v1.yaml` | 1.0.0 | evaluation | LLM-as-judge for unsupported statements (E5) |

Rule: never edit a released version in place for a behavioural change - bump the version (and the file name for a
major change), then re-run the evaluation set (E1) before switching `RAG_PROMPT_TEMPLATE`.
