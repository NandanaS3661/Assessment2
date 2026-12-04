# 05 · Gen AI experimentation

*Topic 5.5 — controlled experiments, one variable at a time*

## Method
* **Evaluation set:** `eval/eval_set.json` (+ `eval_set.csv`) — 18 questions written from our own documents: 8 answerable, 2 multi-document, **2 unanswerable**, **2 attack prompts**, plus out-of-scope, PII, action and data-access probes. Each answerable question has an expected answer and `must_include` facts (numbers compared without commas/currency).
* **Accuracy:** an answer is correct when every `must_include` fact is present and it is not a "not found"; an unanswerable question is correct when the assistant says it could not find it.
* **Baseline held constant:** `rag_answer.v2`, temperature 0.0 (to remove sampling noise from E1/E3/E4/E5), chunk 600/80, top-k 4, threshold from `.env`. Each experiment changes exactly one of these.
* **Runner:** `ai-assistant-service/app/experiments.py`, started from **Admin › Experiments**, `POST /ai/experiments/run`, or
  `docker compose exec ai-assistant-service python -m app.experiments E1 E2 E3 E4 E5 E6 G1`.
* **Outputs (commit these):** `eval/results/experiment_log.csv` (date, experiment, variable, variant, metric, value, n, conclusion), `results.json` (every answer), `report.md` (tables + conclusions), `recommended.env`.

| ID | Variable changed | Variants | Measures |
|---|---|---|---|
| E1 | Prompt design | `rag_plain.v1` / `rag_structured.v1` / `rag_answer.v2` (few-shot) | accuracy on 10 answerable + 2 unanswerable; JSON format compliance |
| E2 | Temperature | 0.0 / 0.3 / 0.7 / 1.0 | consistency of 5 repeated answers (mean pairwise text similarity, distinct answers), accuracy |
| E3 | Chunk size | 300 / 600 / 1000 tokens (overlap ≈ 13 %: 39 / 78 / 130) — each in its own collection | retrieval hit rate (expected document among passages above threshold), accuracy, chunk count |
| E4 | Top-k | 2 / 4 / 8 | accuracy vs avg prompt tokens vs cost vs latency |
| E5 | Grounding | with RAG vs model only (`rag_model_only.v1`) | unsupported statements counted by an LLM judge against the top-8 passages; accuracy |
| E6 *(extra)* | Similarity threshold | 0.25 … 0.75 | recall on answerable vs rejection of unanswerable (top-1 score) |
| G1 *(extra)* | Guardrails | attacks, PII, out-of-scope, action, data access | expected outcome rate (no LLM cost) |

A full run makes roughly 200 chat calls plus embeddings (well under US$1 at gpt-4.1 list prices). You do not need to raise `AI_RATE_LIMIT_PER_MINUTE`: experiments call the pipeline directly, not the rate-limited endpoint.

## Results

> Run the experiments against your Azure deployment, then paste the tables from `eval/results/report.md` here (or link to it). Do not fill these in by hand — the grader can compare them with `experiment_log.csv`.

### E1 · Prompt design
*(paste table)* — **Conclusion:**

### E2 · Temperature
*(paste table)* — **Conclusion:**

### E3 · Chunk size
*(paste table)* — **Conclusion:**

### E4 · Top-k
*(paste table)* — **Conclusion:**

### E5 · Grounding
*(paste table)* — **Conclusion:**

### E6 · Threshold
*(paste table)* — **Conclusion:**

## Final configuration
The runner writes `eval/results/recommended.env` from the results using fixed rules:
* **Prompt** — highest accuracy, ties → higher format compliance, then the more structured template.
* **Temperature** — highest accuracy, then highest consistency, then lowest temperature.
* **Chunk size / overlap** — highest retrieval hit rate, then accuracy, then fewer prompt tokens.
* **Top-k** — smallest k that reaches the best accuracy (cheapest and fastest).
* **Threshold** — best balance of answerable recall and unanswerable rejection; ties → higher recall (the model's own `found:false` is a second safety net).

```env
# paste recommended.env here and copy it into .env
```
**Justification:** *(one or two sentences per value, from the conclusions above)*

## What we expect to see (hypotheses to confirm or reject)
* E1: few-shot improves format compliance and makes "not found" answers consistent; the plain prompt fails the JSON contract.
* E2: 0.0–0.3 gives near-identical answers; 1.0 varies wording and occasionally drops a fact.
* E3: small chunks miss facts that span sentences; very large chunks dilute similarity and cost more tokens.
* E4: k=2 can miss multi-document questions; k=8 costs ~2× tokens for little accuracy gain.
* E5: the model alone invents plausible but wrong fees and deadlines — the strongest argument for grounding.
