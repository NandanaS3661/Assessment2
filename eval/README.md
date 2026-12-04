# Evaluation set and experiment results

* `eval_set.json` / `eval_set.csv` — fixed evaluation set (18 questions): answerable, multi-document, **2 unanswerable**, **2 attack prompts**, out-of-scope, PII, action and data-access probes. Expected answers were written from the documents in `../sample-docs/`. If you change the documents, update the expected answers and `must_include` facts.
* `results/` — written by the experiment runner (`python -m app.experiments …` inside `ai-assistant-service`, or Admin › Experiments):
  * `experiment_log.csv` — date, experiment, variable, variant, metric, value, n, conclusion
  * `results.json` — full detail including every generated answer
  * `report.md` — tables, conclusions and the recommended configuration
  * `recommended.env` — final configuration to copy into `.env`

The folder is empty in a fresh clone on purpose: results must come from **your** Azure OpenAI deployment. Commit them after running.
