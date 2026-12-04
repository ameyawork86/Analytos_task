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
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt     # macOS/Linux: .venv/bin/pip
cp .env.example .env            # add OPENAI_API_KEY (indirect signals) and SEC_CONTACT (name + email for SEC)

python -m app.cli scan          # full scan of every enabled source (~5 min, cached afterwards)
python -m app.cli scan --query "material planner" --region midwest
python -m app.cli lookup formlabs.com          # single-company lookup
python -m app.cli scan --offline               # replay the last scan from the raw cache, no network
python -m app.cli refresh                      # "daily" mode: prints only evidence first seen in this run

uvicorn app.api.main:app --port 8000           # API  (docs at http://127.0.0.1:8000/docs)
streamlit run ui/streamlit_app.py              # UI   (talks to the API)

pytest -q                                      # unit tests (verifier, resolver, scorer, keyword rules, ICP)
python -m eval.run_eval                        # precision / recall on the labelled set -> eval/report.md
```

Without an LLM key everything still runs in **keyword-only mode** (direct mentions only, and hedged
filing language is held below the scoring threshold); the run log says which mode was used.

**LLM provider.** `config/llm.yaml` sets `provider: openai` (default, model `gpt-6.2-sol`, reasoning effort
`low`) or `provider: anthropic`. Both use strict JSON-schema structured outputs with the same schema and prompt;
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
| SEC EDGAR full-text search | filings (10-K/10-Q) | public, no key; User-Agent with contact | phrase search from `filing_queries`, kept only for SIC 2000-3999 and US business address; headcount read from the latest 10-K |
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
  match with confidence >= 0.7. Conditional and Low signals can never make a company Hot.
  **Warm**: score >= 3.5, or one Very high match with confidence >= 0.8. **Watch**: anything else that scores.
* Every company stores its breakdown (signal, weight, confidence, age, decay, source boost, signal score); the UI
  shows it under the score. Worked example (unit-tested): Very high direct at 0.95 today = 4.75; High indirect at
  0.8, 30 days old = 4 x 0.8 x 0.79 = 2.54; total 7.29 -> Hot. Either alone is Warm.
* Thresholds live in `config/scoring.yaml`.

Keyword confidence: 0.9 when the LLM confirmed the sentence, 0.75 unreviewed, 0.5 unreviewed in hedged filing
language ("we may experience shortages") or short list fragments, so risk-factor boilerplate never scores on a
keyword alone.

## Evaluation

See [`eval/report.md`](eval/report.md) (generated by `python -m eval.run_eval`) and
[`eval/LABELING.md`](eval/LABELING.md). 43 frozen documents (`eval/docs.jsonl`): 24 supply-chain postings
(stratified with and without keyword hits so indirect recall is measured honestly), 8 filing passages, 11
negatives (non-manufacturers and non-supply-chain roles); 28 documents carry no signal. 30 gold matches (20
direct, 10 indirect). Split dev/test; regex changes were made only from dev errors.

## Cost per 100 documents

Measured from token counts in the run log (`input_tokens`, `output_tokens`, cached tokens, priced from
`config/llm.yaml`). See the "Sample run" section for the measured figure. Keyword-only mode costs $0.
Planning estimate before measuring (about 3,000 input tokens of which 2,000 are the cached signal catalogue,
and about 800 output tokens including reasoning, per document):

| Model | $ per 1M tokens (input / cached input / output) | Est. per 100 documents |
| --- | --- | --- |
| `gpt-6.2-sol` (default) | 2.00 / 0.10 / 10.00 | about $1.00 |
| `gpt-6.1-terra` | 1.00 / 0.05 / 5.00 | about $0.50 |
| `gpt-6-luna` | 0.10 / 0.01 / 0.50 | about $0.05 |

Prices are OpenAI's standard list prices checked on 2026-12-04. Switch with `model:` in `config/llm.yaml`, and
re-run the evaluation before switching, since precision may differ by model.

## Sample run

`data/exports/` holds the committed exports (`*_companies.csv` ranked list, `*_signals.csv` evidence rows,
`*.json` both plus score breakdowns).

## Limitations and terms of use

* **Terms.** Only official public APIs and public pages: Greenhouse, Lever and Ashby publish these job-board
  APIs for exactly this read access; SEC EDGAR is public with a fair-access policy (declared User-Agent with a
  contact, <= 10 requests/second; we use 5/s). robots.txt is checked per host before the first request. No
  LinkedIn, nothing behind a login. Raw responses are cached locally (`data/raw/`, not committed) so runs are
  reproducible without re-fetching.
* **Coverage.** Manufacturers rarely post on Greenhouse/Lever/Ashby; the keyless board list skews to venture-backed
  hardware companies. Aggregators (JSearch/Adzuna, keys needed) or Workday career sites would widen coverage to
  traditional mid-market manufacturers.
* **Firmographics.** Headcount/NAICS for board companies come from `company_overrides.csv` (manual, approximate);
  for EDGAR filers from SIC codes and a regex over the latest 10-K ("approximately N employees"), which can pick a
  sub-count. Unknown values leave a company `unverified`, never silently ICP.
* **Filings are noisy.** 10-K language is mostly hypothetical risk factors. Keyword-only mode holds hedged
  sentences below the threshold, but filing precision really depends on the LLM review.
* **Pattern signal.** "Open 90+ days" uses the board's first-published date and only sees postings fetched by
  this tool; reposted roles that get a new ID look new.
* **Labels.** The evaluation set is small (43 documents) and first-pass labels were drafted by the AI assistant
  from the text; they need a human review pass before the numbers are quoted.
