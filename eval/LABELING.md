# Labelling guide

`labels.jsonl` holds one line per document in `docs.jsonl` (a frozen snapshot, so the evaluation never changes
under us). Labels are made on exactly the text the pipeline sees: the full posting for jobs, the keyword passages
for filings.

**A signal is present** only when the text describes that pain or practice *at this company*:

- Generic duties ("manage inventory", "work with suppliers", "monitor stockouts and excess") are not signals.
- Hypothetical risk language ("we may experience shortages") is not a signal; reported experience is
  ("we experienced significant material shortages that pushed delivery dates").
- Candidate requirements ("experience leading digital transformation") are not company initiatives.
- False friends are negatives: a Kanban *work-request board*, "expediting permit review" by a government,
  "inventory reduction impacts" as an accounting line item.

**Direct** = the signal itself is named ("expedite critical materials", "PFEP", "shortage reports").
**Indirect** = the signal is implied by the work described ("keep the shortages assigned to you updated with
status and ETA" -> manual shortage reporting; "supplier commitments against need dates" -> confirmed vs requested
dates).

The cross-document signal `planner_hiring_difficulty` is not labelled per document and is excluded from scoring.

**Split.** Documents alternate dev/test. Use dev to tune phrases and prompts; report test as the headline.

**Who labelled.** First-pass labels were written by the AI coding assistant from the document text, before any
LLM classifier output existed for these documents. They must be reviewed by a human before submission; edit a
line, re-run `python -m eval.run_eval`, and the report updates.
