# Sample bank documents (fictional "Kestrel Bank")

Upload these to the Azure Blob container `bank-policies` (Admin › Documents & RAG, `POST /documents`, or `python scripts/smoke_test.py --with-ingest`).

| File | Format | Pages | Covers |
|---|---|---|---|
| savings-account-terms.pdf | PDF | 4 | minimum balance (AMB), charges, interest, BSBDA, dormancy, closure |
| fees-and-charges-schedule.pdf | PDF | 4 | debit cards, overseas mark-up, ATM, cash, cheques, transfers, alerts, DDs |
| loan-eligibility-policy.pdf | PDF | 4 | personal-loan eligibility, FOIR, fees, documents required, timelines |
| card-dispute-procedure.pdf | PDF | 3 | dispute window, liability, provisional credit, ATM failures |
| privacy-policy.pdf | PDF | 3 | data collected, sharing, consent, retention, rights, DPO |
| complaint-redressal-policy.txt | TXT | 2 | complaint levels, nodal officer, RBI Ombudsman |
| **demo-fixed-deposit-rates.docx** | DOCX | 1 | FD rates and rules — **keep for the live demo** (step 13: upload, ingest, ask "What extra interest do senior citizens get on fixed deposits?") |

Regenerate / customise (teams must not share one set): edit `scripts/generate_sample_docs.py`, run it, then update `eval/eval_set.json`.
