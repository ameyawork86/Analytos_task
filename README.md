# Stockly Signal Radar

Finds US manufacturers that show buying signals for **Stockly** (Analytos Labs' AI inventory and supply-planning
layer on top of the ERP), and hands sales a short, ranked list where every signal carries a **word-for-word quote
and a source link**. No quote, no signal.

```
source  ->  extract  ->  resolve  ->  score  ->  output
(jobs, filings)  (keyword + LLM + verifier)  (one record per company, ICP)  (explainable tiers)  (UI, API, CSV/JSON)
```

## Quick start

```bash
make install                    # creates .venv (Python 3.11+) and installs requirements; Windows: python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
cp .env.example .env            # put OPENAI_API_KEY (indirect signals) and SEC_CONTACT (name + email for SEC) in .env, never in .env.example
source .venv/bin/activate

python -m app.cli scan          # full scan of every enabled source (~5 min, cached afterwards)
python -m app.cli scan --query "material planner" --region midwest
python -m app.cli lookup formlabs.com          # single-company lookup
python -m app.cli scan --offline               # replay the last scan from the raw cache, no network
python -m app.cli refresh                      # "daily" mode: prints only evidence first seen in this run

uvicorn app.api.main:app --port 8000           # API  (docs at http://127.0.0.1:8000/docs)
streamlit run ui/streamlit_app.py              # UI   (talks to the API)

pytest -q                                      # unit tests (verifier, resolver, scorer, keyword rules, ICP, headcount)
python -m eval.run_eval                        # precision / recall per split on the labelled set -> eval/report.md
python -m app.cli export --prefix sample_run   # write the committed sample-run exports (make sample)
```

Without an LLM key everything still runs in **keyword-only mode** (direct mentions only, and hedged
filing language is held below the scoring threshold); the run log says which mode was used.

**LLM provider.** `config/llm.yaml` sets `provider: openai` (default, model `gpt-6.2-sol`, reasoning effort
`medium`, chosen on the dev split: it beat `low` on indirect matches at the same cost, and `high` was no better)
or `provider: anthropic`. Both use strict JSON-schema structured outputs with the same schema and prompt;
only `app/extract/llm.py` knows which SDK is behind it. Responses are cached by provider + model + prompt hash.

## Architecture

| Stage | Code | What it does |
| --- | --- | --- |
| Source | `app/sources/` | One connector per source behind `SourceConnector.collect(scan) -> Document`. Shared `Fetcher` (`app/http.py`) caches every raw response under `data/raw/`, checks robots.txt, rate-limits per host, retries with backoff and logs every retry. |
| Extract | `app/extract/` | `keyword.py` regex pass for direct mentions -> relevance gate -> `llm.py` classifier (reviews keyword hits, finds indirect signals, names the real employer) -> `verifier.py` rejects any quote not found word for word -> `patterns.py` computes cross-posting signals (planner roles open 90+ days / 3+ at once). |
| Resolve | `app/resolve/` | Name normalisation ("ACME Mfg. Inc." = "Acme Manufacturing"), override key -> domain -> exact alias -> fuzzy match, staffing agencies resolved to the named client or dropped, ICP filter (pass / fail / unknown per check). |
| Score | `app/score/` | Explainable score and Hot / Warm / Watch tier (below), persona + outreach line. |
| Output | `app/output/`, `app/api/`, `ui/` | Ranked list, drill-down, CSV/JSON export, FastAPI, Streamlit UI with run log. |

Storage is one SQLite file (`data/radar.db`). Everything a GTM person edits is in `config/`:
`signals.yaml`, `icp.yaml`, `scoring.yaml`, `sources.yaml`, `llm.yaml`, `company_overrides.csv`, `prompts/`.

### Sources used

| Source | Type | Access | Notes |
| --- | --- | --- | --- |
| Greenhouse Job Board API | jobs | public JSON, no key | 29 boards configured (manufacturers + 3 non-manufacturing controls) |
| Lever Postings API | jobs | public JSON, no key | 6 boards |
| Ashby Job Board API | jobs | public JSON, no key | 6 boards |
| SEC EDGAR full-text search | filings (10-K/10-Q) | public, no key; User-Agent with contact | phrase search from `filing_queries`, kept only for SIC 2000-3999 and US business address; headcount read from the latest 10-K's human-capital section |
| JSearch (RapidAPI), Adzuna | jobs | API key | implemented, skipped when no key is set (not exercised in the sample run) |
| Google News RSS | news | public RSS | implemented, disabled by default (Google returns 429 to automated clients) |

## How to add a source

1. Create `app/sources/<name>.py` with a class that subclasses `SourceConnector` (or `BoardConnector` for an
   applicant-tracking board), sets `name`, and implements `collect(scan)` yielding `Document`s. Use
   `self.ctx.fetcher.fetch(...)` for HTTP so caching, robots.txt, retries and the run log come for free.
   Override `available()` if it needs an API key.
2. Decorate it with `@register` and import it in `app/sources/__init__.py`.
3. Add a block under `sources:` in `config/sources.yaml` (`enabled`, `source_type`, any parameters).

Adding a new company on an existing board is config only: add its token to the board list (and optionally a row
in `company_overrides.csv` with domain, NAICS, headcount, HQ).

## How to add or edit a signal

Edit `config/signals.yaml`; no code change. Each signal has `strength` (sets the weight), `description` and
`indirect_hints` (sent to the LLM), `direct_phrases` (regexes for the keyword pass), `negative_phrases`
(drop a keyword hit when one appears in the same sentence), `filing_queries` (EDGAR phrases),
`stockly_alignment`, `personas` and `outreach_hook`. The config is validated at load (unknown strength,
duplicate id, broken regex all fail fast) and its hash is stored with each run, so documents are re-classified
automatically when the config changes.

## Scoring logic

```
evidence score  s = weight(strength) x confidence x 2^(-age_days / half_life)      half-life: jobs 90d, filings 180d
signal score    S = best s for that signal x min(1 + 0.25 x (source types - 1), 1.5)
company score     = sum of S over distinct signals
```

* Weights: Very high 5, High 4, Medium-high 3, Conditional 1, Low 0.5. Matches under confidence 0.6 are stored
  but do not count.
* Breadth beats repetition: each signal counts once (its best evidence); five postings that all say "expedite"
  score less than one "expedite" plus one "daily shortage report".
* Source diversity: the same signal in a job posting and a 10-K gets x1.25.
* **Hot**: score >= 7 counting only Very high / High / Medium-high signals, and at least one Very high or High
  match with confidence >= 0.7. Conditional and Low signals can never make a company Hot. Only confirmed-ICP
  companies can be Hot (`hot.require_icp`): an `unverified` company (headcount, industry or HQ unknown) is capped at
  Warm with the same score until `company_overrides.csv` fills the gap.
  **Warm**: score >= 3.5, or one Very high match with confidence >= 0.8 whose decayed evidence score is still
  >= 2.0 (about one half-life), so a single year-old 10-K sentence cannot make a company Warm on its own.
  **Watch**: anything else that scores.
* Every company stores its breakdown (signal, weight, confidence, age, decay, source boost, signal score); the UI
  shows it under the score. Worked example (unit-tested): Very high direct at 0.95 today = 4.75; High indirect at
  0.8, 30 days old = 4 x 0.8 x 0.79 = 2.54; total 7.29 -> Hot. Either alone is Warm.
* Thresholds live in `config/scoring.yaml`.

Keyword confidence: 0.9 when the LLM confirmed the sentence, 0.75 unreviewed, 0.5 unreviewed in hedged filing
language ("we may experience shortages") or short list fragments, so risk-factor boilerplate never scores on a
keyword alone. A keyword hit the LLM rejects is kept at 0.3 with the LLM's reason ("kept for review, not scored"):
it shows in the drill-down as not counted, so a rep or the GTM engineer can overrule the model, but it never adds
to a score.

## Evaluation

See [`eval/report.md`](eval/report.md) (generated by `python -m eval.run_eval`, includes the three failure
cases), [`eval/LABELING.md`](eval/LABELING.md) and [`eval/LABEL_REVIEW.md`](eval/LABEL_REVIEW.md).

61 frozen documents (`eval/docs.jsonl`), 37 of them with no signal; 44 gold matches (33 direct, 11 indirect).
Supply-chain postings are stratified with and without keyword hits so indirect recall is measured honestly; filing
passages are labelled on exactly the text the LLM reads; negatives are non-manufacturers and non-supply-chain roles.

| Split | Docs | What it is | Signal precision | Signal recall | Direct P / R | Indirect P / R |
| --- | --- | --- | --- | --- | --- | --- |
| **holdout** | 18 | picked and labelled after the last tuning round (`eval/build_holdout.py`), never tuned on | **1.00** | **0.64** | 1.00 / 0.69 | n/a / 0.00 (1 gold) |
| test | 21 | meant to be held out; see caveat | 0.85 | 0.69 | 1.00 / 0.91 | 0.33 / 0.20 |
| dev | 22 | tuning set | 0.92 | 0.86 | 0.89 / 0.89 | 0.50 / 0.40 |
| keyword-only, all | 61 | ablation, no LLM | 0.57 | 0.57 | 0.52 / 0.70 | n/a / 0.00 |

"Signal" ignores match type; a right signal with the wrong match type counts as a miss for both types.

How to read it:

* **Precision holds up; indirect recall does not.** On documents never used for tuning the classifier made no
  false calls, but it misses about a third of real signals, and indirect detection is weak everywhere (11 gold
  indirect matches in total, so those figures are noisy). That is the trade the brief asks for (a false Hot lead
  wastes a rep's time), but it means the list under-reports.
* **The test split is optimistic.** One prompt revision was written from the error list of a run over dev and test
  together, so test is no longer a clean estimate; that is why the holdout split exists. Later revisions (filing
  rule, signal descriptions, sentence splitting, reasoning effort) were driven by dev errors only.
* **Labels are first-pass drafts by the AI assistant**, not yet reviewed by a person. `eval/LABEL_REVIEW.md` lists
  9 labels where the draft is inconsistent or debatable; several current "errors" depend on how they are settled.
  The holdout labeller excluded postings from the 13 companies whose classifier output had been read during the
  Hot-list spot check.

## Cost per 100 documents

**Measured: about $0.50 per 100 documents** on `gpt-6.2-sol` at medium effort, outreach lines included.

* Sample run, first pass: 313 documents classified plus outreach lines for Hot/Warm companies, 332 LLM calls,
  1.16M input tokens (60% served from the prompt cache) and 58k output tokens: **$1.59**, i.e. $0.51 per 100.
* Evaluation run: 35 documents, $0.19, i.e. $0.53 per 100.
* Keyword-only mode costs $0. The run log stores tokens, cache reads and cost per run; `cost_cap_usd` in
  `config/llm.yaml` (default $15) stops LLM calls for the rest of a run once reached.

| Model | $ per 1M tokens (input / cached input / output) | Per 100 documents |
| --- | --- | --- |
| `gpt-6.2-sol` (default) | 2.00 / 0.10 / 10.00 | $0.50 measured |
| `gpt-6.1-terra` | 1.00 / 0.05 / 5.00 | about $0.25 (estimate) |
| `gpt-6-luna` | 0.10 / 0.01 / 0.50 | about $0.03 (estimate) |

Prices are OpenAI's standard list prices checked on 2026-12-04. Switch with `model:` in `config/llm.yaml`, and
re-run the evaluation before switching, since precision may differ by model.

## Sample run

`data/exports/sample_run_companies.csv` (ranked list), `sample_run_signals.csv` (one row per piece of evidence,
with quote, URL, date, confidence, detector and whether it counted) and `sample_run.json` (both, plus score
breakdowns). `keyword_only_baseline_*` is the earlier run without the LLM, kept for comparison.

Run on 2026-12-05: Greenhouse, Lever and Ashby (41 boards, 8,501 postings fetched, 313 supply-chain documents kept
after the relevance gate) plus SEC EDGAR (137 filings from US manufacturers, SIC 2000-3999).

| | Count |
| --- | --- |
| Companies scored (ICP or unverified) | 67: **13 Hot**, 24 Warm, 30 Watch |
| **US manufacturers with at least one counted Very high or High signal** | **64** (52 confirmed ICP, 12 unverified); the brief asks for 25 |
| Counted evidence rows | 174 (123 direct, 51 indirect; 75 keyword-confirmed, 86 LLM, 13 planner-hiring pattern) |
| LLM spend for the whole sample run | $2.02 |

Spot check of the 13 Hot companies (by the AI assistant, against the quotes): all 12 job-posting companies show
concrete, current shortage, expediting or planning-parameter pain in their own postings. ChargePoint is Hot from
two 10-Q sentences (inventory balancing, new charger models adding inventory complexity), which is the weakest
evidence in the tier. A few individual matches are loose without changing any tier (Zipline's vendor-managed
inventory bullet was also read as an inventory-reduction mandate; "maintain part lead times" counted as
safety-stock review). A human spot check is still to do.

## Limitations and terms of use

* **Terms.** Only official public APIs and public pages: Greenhouse, Lever and Ashby publish these job-board
  APIs for exactly this read access; SEC EDGAR is public with a fair-access policy (declared User-Agent with a
  contact, <= 10 requests/second; we use 5/s). robots.txt is checked per host before the first request. No
  LinkedIn, nothing behind a login. Raw responses are cached locally (`data/raw/`, not committed) so runs are
  reproducible without re-fetching.
* **Coverage.** Manufacturers rarely post on Greenhouse/Lever/Ashby, so the keyless board list skews to
  venture-backed hardware companies, not Stockly's typical mid-market manufacturer. Probing 70 more food, consumer
  and industrial brands found almost no supply-chain roles on these boards. Aggregators (Adzuna has a free key;
  JSearch is paid) are the practical fix; Workday career sites would be next, but they did not respond from the
  build machine, so no Workday connector was built or tested. EDGAR adds traditional public manufacturers.
* **SEC search reliability.** EDGAR full-text search intermittently returns HTTP 500. Failed queries are retried
  with backoff and logged; in the sample run 2 of the 17 phrase searches ("supply shortages", "shortages and excess inventory") never succeeded across three passes, so filing coverage for those two phrases is missing.
* **Firmographics.** Headcount/NAICS for board companies come from `company_overrides.csv` (manual, approximate);
  for EDGAR filers from SIC codes and the largest headcount figure in the latest 10-K's human-capital section
  (covers "approximately N regular full-time employees", "a total workforce of N individuals", "the full-time
  equivalent of N persons", "over N employees"). Filers with only a 10-Q in range often stay `unverified`; they are
  listed with a flag, capped at Warm, and never silently treated as ICP.
* **Filings are noisy.** 10-K language is mostly hypothetical risk factors. Keyword-only mode holds hedged
  sentences below the threshold, but filing precision really depends on the LLM review.
* **Pattern signal.** "Open 90+ days" uses the board's first-published date and only sees postings fetched by
  this tool; reposted roles that get a new ID look new.
* **Labels.** The evaluation set is small (61 documents, 11 indirect gold matches) and every label is a
  first-pass draft by the AI assistant; settle `eval/LABEL_REVIEW.md` and review the rest before quoting the numbers.
