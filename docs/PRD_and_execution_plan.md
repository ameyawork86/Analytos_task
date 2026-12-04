# Stockly Signal Radar — PRD & Execution Plan

Dec 3, 2026 · @Gwen

## 1. Overview

We will build **Signal Radar**: a Python pipeline plus a simple UI that finds US manufacturers showing buying signals for Stockly, and hands sales a short, ranked, evidence-backed list. Every reported signal carries a word-for-word quote and a source URL; no quote, no signal.

**What Stockly is.** Stockly is the AI inventory and supply-planning layer that Analytos Labs builds on top of a company's existing ERP. Its buyers feel pain as shortages, expediting, manual hot lists and planner overload, long before they say "we need AI planning".

**The problem.** Sales reps can't read thousands of job posts and filings to spot that pain. Generic intent data is keyword-driven and shallow. It misses indirect signals such as "own the morning hot list of short parts", and pattern signals such as a planner role reposted for 90 days.

**What we build.** A repeatable pipeline: **source → extract → resolve → score → output**.

1. Pull job postings from at least 2 sources and filings or news from at least 1 non-job source, caching every raw document.
2. Detect the 15 Stockly signals, direct and indirect, with a keyword pass plus an LLM classifier and a strict quote check.
3. Resolve postings to one record per company, drop staffing agencies, and filter to the ICP.
4. Score and tier each company (Hot, Warm, Watch) with a breakdown a rep can read.
5. Output a ranked list, a per-company drill-down, a persona and outreach angle, and CSV and JSON exports.

**Task context.** This is the Analytos Labs GTM Engineer take-home. Reviewers judge GTM thinking, signal precision, architecture, extensibility, observability and data responsibility, not page volume. Early submission and AI-assisted coding are encouraged; an honest evaluation counts more than high numbers.

## 2. Goals, non-goals and success metrics

Success means a rep opens the Hot list, reads three companies' evidence, and would send the outreach without re-checking the sources.

**Goals**

- Turn Stockly's 15 buying signals into a config-driven, repeatable detection pipeline.
- Catch indirect and pattern signals, not just keywords, while never inventing evidence.
- Rank companies with a score anyone can trace back to individual quotes.
- Give each company a buyer persona and an outreach line grounded in its own evidence.
- Show honest quality numbers: precision and recall on a hand-labelled set, plus real failure cases.

**Non-goals**

- Maximising page volume or coverage; a short, strong list beats a long weak one.
- Scraping LinkedIn or any logged-in or gated source.
- Contact-level enrichment (emails, phone numbers); we stop at persona.
- Production hardening: multi-tenant auth, horizontal scaling, SLAs.
- A full CRM integration; a webhook push is a stretch item only.

**Success metrics** (targets we set; the brief fixes only the minimums)

| Metric | Target | Source of the bar |
| --- | --- | --- |
| US manufacturers with ≥ 1 Very high or High signal in the sample run | ≥ 25 | Brief (minimum) |
| Hand-labelled evaluation documents | ≥ 40, of which ≥ 10 negatives | Brief (minimum) |
| Matches with a verbatim quote found in the source | 100% | Brief ("no quote, no signal") |
| Precision, direct matches | ≥ 0.90 | Our target |
| Precision, indirect matches | ≥ 0.75 | Our target |
| Recall, direct / indirect | Reported honestly; aim ≥ 0.70 / ≥ 0.50 | Our target |
| Hot-tier companies a reviewer judges a real lead | ≥ 80% on a spot check of 10 | Our target |
| LLM cost per 100 documents | Measured and reported in the run log and README | Brief |
| Add a new signal | YAML edit only, no code change | Brief |

## 3. Users, ICP and use cases

The primary user is a Stockly sales rep who needs a short, trustworthy target list; the GTM engineer who maintains signals is the second.

**Users**

| User | What they need | Where they work |
| --- | --- | --- |
| SDR / AE (primary) | Ranked accounts, the quote behind each signal, a persona and an opener | Company list, drill-down, CSV export |
| GTM engineer / RevOps | Edit signals, weights and ICP rules without a developer; see run health and cost | `signals.yaml`, `icp.yaml`, run log |
| Sales leader | Confidence the list is precise; evaluation numbers | Evaluation report, Hot-tier spot check |

**Ideal customer profile (all values configurable in `icp.yaml`)**

- Industry: manufacturing, NAICS 31–33 (SIC 2000–3999 used as a proxy for SEC filers).
- Geography: United States headquarters or US plant postings.
- Size: roughly 50–5,000 employees.
- Excluded: staffing agencies, distributors and retailers without production, and companies with no resolvable identity.

**Buyer personas** the hand-off can name: VP Supply Chain, Director of Materials, Materials Manager, Supply Chain / Planning Manager, Plant Manager, VP Operations, CFO or Controller (for inventory-reduction mandates), and CIO (only alongside an ERP-modernization signal).

**User stories**

1. As a rep, I run a scan for "material planner" roles in the Midwest and get a tiered list in minutes.
2. As a rep, I enter `acmemfg.com` and see every signal found for Acme, each with its quote, link and date.
3. As a rep, I open a Hot company and copy a persona plus an outreach line that cites what the company actually wrote.
4. As a rep, I filter to Hot companies with a PFEP/Kanban signal from a 10-K and export them to CSV.
5. As a GTM engineer, I add a signal or a new phrase to `signals.yaml` and the next run picks it up.
6. As a GTM engineer, I open the run log and see sources hit, documents fetched, matches, errors, retries, tokens and cost.
7. As a sales leader, I read precision and recall per match type and three explained misses before trusting the list.

## 4. Functional requirements

Eight requirement groups map one-to-one to the brief's capabilities; every "Must" below is needed to submit, "Should" lifts the score, "Could" is stretch.

### 4.1 Signal catalogue (lives in `config/signals.yaml`)

Each signal has an ID, strength, weight, detection mode, Stockly module and default persona. The module names other than Dashboard are our proposal and need confirming with Analytos.

| Signal ID | Strength (weight) | Detected from | Stockly module (proposed) | Default persona |
| --- | --- | --- | --- | --- |
| `material_shortages_disrupt_production` | Very high (5) | Text: jobs, 10-K, news | Shortage alerts / Dashboard | VP Supply Chain |
| `excess_and_shortage_coexist` | Very high (5) | Text: jobs, 10-K | Inventory optimisation | Director of Materials |
| `safety_stock_lead_time_review` | Very high (5) | Text: jobs | Planning parameters | Supply Chain Planning Manager |
| `supplier_delay_manual_investigation` | Very high (5) | Text: jobs, 10-K | Supplier and PO risk | Materials Manager |
| `pfep_kanban_implementation` | Very high (5) | Text: jobs, news | Replenishment (Kanban / PFEP) | Plant Manager |
| `inventory_reduction_mandate` | Very high (5) | Text: 10-K, earnings, jobs | Inventory optimisation | CFO / VP Operations |
| `manual_daily_shortage_reports` | High (4) | Text: jobs | Dashboard | Materials Manager |
| `emergency_purchases_expediting` | High (4) | Text: jobs | Supplier and PO risk | Purchasing Manager |
| `confirmed_vs_requested_dates` | High (4) | Text: jobs | Supplier and PO risk | Materials Manager |
| `frequent_schedule_revisions` | High (4) | Text: jobs | Scenario / schedule planning | Production Planning Manager |
| `increasing_product_variety` | High (4) | Text: jobs, 10-K, news | Planning parameters | VP Operations |
| `planner_hiring_difficulty` | Medium-high (3) | **Pattern** across postings | Planner productivity | VP Supply Chain |
| `knowledge_concentration` | Medium-high (3) | Text: jobs | Planner productivity | Director of Materials |
| `erp_modernization` | Conditional (1) | Text: jobs, news | ERP integration layer | CIO + VP Supply Chain |
| `corporate_ai_initiative` | Low (0.5) | Text: news, 10-K | (context only) | CIO |

Shape of one entry, so the GTM team can edit without a developer:

```yaml
- id: manual_daily_shortage_reports
  name: Manual daily shortage reports
  strength: High            # weight looked up from strengths: block
  description: Planners compile a daily list of short parts by hand.
  direct_phrases:           # regex, case-insensitive; keyword pass
    - "daily shortage report"
    - "shortage list"
  indirect_hints:           # fed to the LLM prompt as examples
    - "Own the morning hot list of short parts for production"
  negative_phrases: ["no shortages"]
  stockly_alignment: [Dashboard]
  personas: [Materials Manager, Plant Manager]
  outreach_hook: replace the daily shortage list with live shortage alerts
```

### 4.2 Source connectors

| ID | Requirement | Priority |
| --- | --- | --- |
| SRC-1 | At least 2 job sources behind one `SourceConnector` interface (`search(query)`, `fetch(id)`) returning a common `Document` | Must |
| SRC-2 | At least 1 non-job source; recommended SEC EDGAR full-text search (10-K, 10-Q, 8-K) | Must |
| SRC-3 | Cache every raw response to disk keyed by URL hash, with fetch time; a run can replay from cache with `--offline` | Must |
| SRC-4 | Respect robots.txt and published rate limits; send a descriptive User-Agent (EDGAR requires one with a contact) | Must |
| SRC-5 | Retry with exponential backoff; log every error and retry to the run log | Must |
| SRC-6 | Google News RSS or GDELT as a second non-job source | Could |

### 4.3 Signal detection

| ID | Requirement | Priority |
| --- | --- | --- |
| DET-1 | Keyword pass: regexes from `direct_phrases` tag direct candidates and pick the containing sentence as the quote | Must |
| DET-2 | Relevance gate: only documents that mention planning, materials, purchasing, inventory or supply chain go to the LLM (saves cost) | Must |
| DET-3 | LLM classifier returns structured JSON per match: signal ID, match type, exact quote, confidence 0–1, one-line reason | Must |
| DET-4 | Quote verifier: normalise whitespace, curly quotes and dashes, then require an exact substring match in the source text; reject otherwise and log the rejection | Must |
| DET-5 | Merge keyword and LLM results; a keyword hit the LLM marks as negated ("no expediting required") is dropped | Must |
| DET-6 | Pattern detector for `planner_hiring_difficulty`: same normalised planner title open ≥ 90 days, or ≥ 3 planner/buyer roles open at once; the job title is the quote | Must |
| DET-7 | Signals, phrases, weights and prompts load from YAML at run start; no signal text in code | Must |
| DET-8 | Prompt follows the brief's agent personality: pain over buzzwords, precision over recall, structured output only | Must |

### 4.4 Company resolution and ICP filter

| ID | Requirement | Priority |
| --- | --- | --- |
| RES-1 | Normalise names (case, punctuation, suffixes such as Inc, LLC, Corp; Mfg → Manufacturing) and fuzzy-match aliases (`rapidfuzz`, threshold in config) | Must |
| RES-2 | Capture a domain from the ATS board, posting URL, EDGAR record or company site; domain is the primary key when present | Must |
| RES-3 | Merge evidence for one company across all sources and runs | Must |
| RES-4 | Staffing agencies: detect via a blocklist plus phrases ("our client", "on behalf of"); resolve to the named employer or drop the posting | Must |
| RES-5 | ICP filter on industry, country and headcount, all in `icp.yaml`; unknown values are kept but flagged, never silently passed as ICP | Must |
| RES-6 | Manual override file (`company_overrides.csv`) for aliases, domains and firmographics | Should |

### 4.5 Scoring and ranking

Each piece of evidence gets a decayed, confidence-weighted score; each signal keeps only its best evidence, boosted when a second source type confirms it; the company score sums distinct signals, so breadth beats repetition.

```latex
s_e = w_{signal} \times c_e \times 2^{-\,\text{age}_e / 90}
```

```latex
S_k = \max_{e \in k} s_e \times \min\left(1 + 0.25\,(n^{src}_k - 1),\; 1.5\right)
```

```latex
\text{Score} = \sum_{k \in \text{distinct signals}} S_k
```

Here w is the strength weight, c the match confidence, age in days since the evidence was published (half-life 90 days, configurable), and n the number of distinct source types for that signal.

Tier rules (thresholds in `scoring.yaml`, calibrated after the first real run):

- **Hot:** Score ≥ 7, computed only over Very high, High and Medium-high signals, and at least one Very high or High match with confidence ≥ 0.7. Conditional and Low signals can never lift a company into Hot.
- **Warm:** Score ≥ 3.5, or any single Very high match with confidence ≥ 0.8.
- **Watch:** at least one verified signal, below Warm.

Worked example: a Very high direct match (confidence 0.95, this week) scores 5 × 0.95 × 1.0 = 4.75. Add a High indirect match (0.8, 30 days old): 4 × 0.8 × 0.79 = 2.54. Total 7.29, so Hot. Either alone is Warm.

Every company stores its breakdown (each signal, its best evidence, weight, confidence, decay, source boost) and the UI shows it as a table under the score.

### 4.6 Output

- **Company list:** rank, company, domain, location, score, tier, number of signals, top signals, matched Stockly modules, date last seen.
- **Drill-down,** one row per signal: signal, strength, match type, evidence quote, source type, source URL, date posted, confidence, Stockly alignment.
- **Sales hand-off:** persona from the top signal's `personas`; a one-line outreach angle written by the LLM from the top two quotes, ≤ 30 words, no hype, with a template fallback built from `outreach_hook`.
- **Export:** CSV and JSON of the list and the drill-down. Webhook push to a CRM is Could.

### 4.7 Run modes

- **On-demand (Must):** scan by search query, region, or a list of companies or domains.
- **Single-company lookup (Must):** enter a domain, get its signals (from cache plus a fresh targeted fetch).
- **Scheduled daily refresh (Could):** a cron or APScheduler job that reports only evidence first seen since the last run.

### 4.8 Evaluation

- Hand-label ≥ 40 documents in `eval/labels.jsonl` (doc ID, source, signals present, match type each), including ≥ 10 negatives: non-manufacturing postings and manufacturing postings with no signal.
- `make eval` runs detection on the frozen cached documents and reports precision and recall for direct and indirect separately, at the (document, signal) level.
- The report shows 3 real errors (aim for one false positive, one false negative, one wrong match type) with the cause and the fix we would make.

## 5. System architecture, data sources and data model

One Python service runs a five-stage pipeline (source → extract → resolve → score → output) over a SQLite store, with FastAPI on top and a Streamlit UI calling it.

&#91;embedded content: pipeline · 5 stages, 1 verifier, 3 config files\]

Read it top to bottom: a match the verifier cannot find word for word in the source never reaches resolution, scoring or the rep.

### 5.1 Tech stack

| Layer | Choice | Why |
| --- | --- | --- |
| Language / API | Python 3.12, FastAPI, Pydantic v2 | Brief recommends FastAPI; Pydantic models double as the JSON contract |
| Storage | SQLite via SQLModel; raw cache as files under `data/raw/` | Zero setup, committed sample DB, reproducible runs |
| HTTP | `httpx` + `tenacity` (retries) + `urllib.robotparser` | Async fetch, backoff, robots.txt checks |
| Matching | `rapidfuzz`, `regex`, `PyYAML` | Fuzzy company names, keyword pass, config |
| LLM | OpenAI Python SDK, gpt-6.2-sol at low reasoning effort, strict structured outputs (Anthropic supported as an alternative provider) | Indirect-signal classification and outreach lines; schema-checked JSON |
| UI | Streamlit (Next.js only if time allows) | Fastest path to a run panel, filters, drill-down and run log |
| Quality | `pytest`, `ruff`; `make eval` | Unit tests on verifier, resolver and scorer; repeatable evaluation |

### 5.2 Repository layout

```
stockly-signal-radar/
  config/        signals.yaml  icp.yaml  scoring.yaml  sources.yaml  prompts/
  app/
    sources/     base.py  greenhouse.py  lever.py  jsearch.py  adzuna.py  edgar.py
    extract/     keyword.py  llm.py  verifier.py  patterns.py
    resolve/     normalize.py  resolver.py  icp.py  staffing.py
    score/       scorer.py  tiers.py  handoff.py
    output/      export.py
    api/         main.py  routes.py
    store/       models.py  db.py  cache.py
    runlog.py    pipeline.py
  ui/            streamlit_app.py
  eval/          labels.jsonl  run_eval.py  report.md
  data/          raw/  radar.db  exports/sample_run.csv
  README.md
```

### 5.3 Data sources (recommended set)

Manufacturers rarely use Greenhouse or Lever, so an aggregator API does the discovery and ATS APIs add full, first-party text. Access details below are from memory and are checked against each site's terms on day 1.

| Source | Type | Access | Role | Caveat |
| --- | --- | --- | --- | --- |
| JSearch (RapidAPI) or SerpAPI Google Jobs | Jobs | API key, paid quota | Primary discovery: keyword + US location, full descriptions | Quota cost; pick one after checking free tier |
| Greenhouse Job Board API | Jobs | Public JSON per board token | Full text for companies on Greenhouse | Few manufacturers; needs a list of board tokens |
| Lever Postings API | Jobs | Public JSON per company | Same as Greenhouse | Same |
| Adzuna API | Jobs | Free API key | Backup discovery, posting dates for repost patterns | Descriptions are truncated; quotes must come from stored text |
| SEC EDGAR full-text search | Filings | Free; User-Agent with contact; about 10 requests/s | 10-K / 10-Q language on shortages, inventory reduction, supplier delays; SIC code for the ICP filter | Public companies only, often above 5,000 employees |
| Google News RSS | News | Public RSS | Kanban/PFEP rollouts, plant expansions, ERP projects | Could; headline-level text only |

### 5.4 Data model

| Table | Key fields | Purpose |
| --- | --- | --- |
| `documents` | id, source, source\_type, url, title, company\_raw, location, published\_at, fetched\_at, text, raw\_path, content\_hash | Normalised document plus pointer to the cached raw payload |
| `companies` | id, name, domain, hq\_country, naics, employees, is\_icp, icp\_flags | One record per resolved company |
| `company_aliases` | alias\_normalized, company\_id, method, score | Every name variant seen and how it was matched |
| `matches` | id, document\_id, company\_id, signal\_id, match\_type, quote, quote\_start, confidence, reason, detector (keyword / llm / pattern), verified | One row per accepted signal match |
| `rejections` | document\_id, signal\_id, quote, reason | Matches dropped by the verifier or ICP filter, for debugging and evaluation |
| `company_scores` | company\_id, run\_id, score, tier, breakdown\_json, persona, outreach | Scored snapshot per run |
| `runs` / `run_events` | run\_id, mode, params, started\_at, docs\_fetched, matches, errors, retries, input\_tokens, output\_tokens, cost\_usd | Run log for the UI and README cost figures |

### 5.5 API

| Method | Path | Does |
| --- | --- | --- |
| POST | `/scans` | Start a scan (query, region, company list, or domain); returns run\_id |
| GET | `/scans/{run_id}` | Status and run log |
| GET | `/companies` | Ranked list; filters: tier, signal\_id, source\_type, min\_score |
| GET | `/companies/{id}/signals` | Drill-down rows plus score breakdown and hand-off |
| GET | `/lookup?domain=` | Single-company lookup |
| GET | `/export?format=csv\|json` | Export the current filtered list |

### 5.6 LLM usage and cost

The LLM sees only documents that pass the relevance gate, with the signal catalogue in a cached system prompt and a strict JSON schema for output. Provider is configurable (`config/llm.yaml`); the build uses OpenAI.

Planning estimate, assuming about 3,000 input tokens per document (2,000 of them the cached catalogue) and about 800 output tokens including reasoning. The real figure comes from token counts in the run log.

| Model | Input / cached input / output per 1M tokens | Est. cost per 100 documents |
| --- | --- | --- |
| OpenAI gpt-6.2-sol (default) | $2 / $0.10 / $10 | about $1.00 |
| OpenAI gpt-6.1-terra | $1 / $0.05 / $5 | about $0.50 |
| OpenAI gpt-6-luna (cost option) | $0.10 / $0.01 / $0.50 | about $0.05 |

We start on gpt-6.2-sol and try the cheaper models against the evaluation set; we switch only if indirect precision holds. (Updated 2026-12-04: originally planned on Claude Opus 5.5; switched to OpenAI.)

## 6. Non-functional requirements, risks and open questions

The biggest risk is not code but data: finding 25 US manufacturers with strong, quotable signals through permitted sources, and knowing their industry and size.

**Non-functional requirements**

| Area | Requirement |
| --- | --- |
| Reproducibility | Every run stores its config hash and raw documents; `--offline` replays a run from cache with identical matches (LLM responses cached by prompt hash) |
| Explainability | Every score has a stored breakdown; every match has quote, URL, detector and reason |
| Data responsibility | Official APIs and public pages only; robots.txt checked; no LinkedIn, no logins; per-source terms noted in README |
| Observability | Run log per run: sources hit, documents fetched, matches, rejections, errors, retries, tokens, cost in USD |
| Cost control | Configurable cost cap per run; the pipeline stops LLM calls and logs a warning when reached |
| Performance | A 300-document scan finishes in under 15 minutes on a laptop (our target) |
| Extensibility | New source = one connector class + one entry in `sources.yaml`; new signal = YAML only |
| Security | API keys in `.env`, never committed; `.env.example` documents them |

**Risks**

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Job APIs return few US manufacturers with strong signals | Miss the 25-company bar | Role-based queries (material planner, buyer/planner, materials manager, MRP, expeditor, Kanban) across manufacturing states; EDGAR adds public manufacturers |
| No NAICS or headcount for private companies | Weak ICP filter | LLM infers industry from posting text; flag "unverified"; overrides CSV; SIC from EDGAR where available |
| Every planner job "manages inventory" | Over-matching, false Hot leads | Prompt demands pain language, confidence floor 0.6, generic-duty negatives in the eval set |
| LLM invents or paraphrases quotes | Untrustworthy evidence | Exact-substring verifier; rejections logged and counted |
| Staffing-agency postings | Wrong company credited | Blocklist + phrase detection; resolve or drop |
| API quotas or terms block a source | Fewer documents | Two job sources plus a backup (Adzuna); cache everything early |
| Tuning prompts on the same labelled set | Inflated precision | Split labels into dev (tuning) and test (reported) |
| Time overrun on UI polish | Late submission | Streamlit first; UI is the last build phase and kept simple |

**Open questions**

- [ ] What are Stockly's actual module names, so "Stockly alignment" uses real product language?
- [ ] What is the submission deadline? The plan below assumes 7 working days.
- [ ] Which paid job API (JSearch or SerpAPI) can we use, and what budget is allowed?
- [ ] Does "US" mean US headquarters, or any US plant posting?
- [ ] Should large public companies (> 5,000 employees) found via EDGAR be kept as Watch or dropped?
- [ ] Who signs off the Hot and Warm thresholds after the first real run?

## 7. Execution plan

We ship in 7 working days across 8 phases, with an end-to-end pipeline by day 4 and the real sample run plus evaluation on day 6. Detection quality is the critical path, so labelling starts on day 2 in parallel.

&#91;embedded content: build plan · 8 phases over 7 working days, 3 gates\]

Detection runs longest (days 2–4) and gates everything after it; if G2 slips, cut UI polish, not evaluation.

### Phase tasks

**P0 · Setup and signal config (day 1, half day)**

- [ ] Create the `stockly-signal-radar` repo, `pyproject.toml`, `ruff`, `pytest`, `.env.example`, Makefile
- [ ] Write `signals.yaml` with all 15 signals: phrases, hints, negatives, modules, personas, outreach hooks
- [ ] Write `icp.yaml`, `scoring.yaml`, `sources.yaml`; Pydantic models validate them at load
- [ ] Read terms and rate limits for each chosen source; get API keys

**P1 · Source connectors and cache (days 1–2)** — gate G1: ≥ 300 documents cached from 3 sources

- [ ] `SourceConnector` base class, `Document` model, file cache, robots.txt check, retry wrapper
- [ ] Jobs connector 1: JSearch or SerpAPI Google Jobs (discovery by role and US state)
- [ ] Jobs connector 2: Greenhouse + Lever boards for discovered companies (Adzuna as fallback)
- [ ] Non-job connector: EDGAR full-text search for shortage, inventory-reduction and supplier-delay language in 10-K / 10-Q
- [ ] Run log skeleton: counts, errors and retries per source

**P2 · Signal detection (days 2–4)** — gate G2: dev-set precision ≥ 0.90 direct, ≥ 0.75 indirect

- [ ] Keyword pass and relevance gate
- [ ] LLM classifier: system prompt from the agent personality, signal catalogue cached, JSON schema output, response cache by prompt hash
- [ ] Quote verifier with unit tests (curly quotes, line breaks, paraphrase rejection)
- [ ] Pattern detector for planner hiring difficulty (repost age, concurrent openings)
- [ ] Token and cost tracking per call into `run_events`

**Label evaluation set (days 2–3, parallel)**

- [ ] Pick ≥ 40 cached documents: ≥ 30 likely positives across direct and indirect, ≥ 10 negatives
- [ ] Label in `eval/labels.jsonl`; split into dev (tuning) and test (reported)
- [ ] `run_eval.py`: precision and recall by match type, confusion list for failure analysis

**P3 · Company resolution and ICP (day 4)**

- [ ] Name normaliser, fuzzy alias matcher, domain capture
- [ ] Staffing-agency detection and employer resolution
- [ ] ICP filter with "unverified" flags; overrides CSV

**P4 · Scoring and sales hand-off (day 5)**

- [ ] Scorer with stored breakdown; tier rules including the Conditional/Low guard; unit tests on the worked example
- [ ] Persona selection and outreach line (LLM, ≤ 30 words, template fallback)
- [ ] CSV and JSON export

**P5 · API, UI and run log (days 5–6)**

- [ ] FastAPI routes: scans, companies, signals, lookup, export
- [ ] Streamlit: run panel, ranked list with tier / signal / source filters, drill-down with links and score breakdown, run log page

**P6 · Sample run and evaluation (day 6)** — gate G3: ≥ 25 US manufacturers with a Very high or High signal

- [ ] Full real run; tune thresholds once, then freeze
- [ ] Commit `data/exports/sample_run.csv` and JSON
- [ ] Evaluate on the test split; write `eval/report.md` with 3 failure cases
- [ ] Spot-check 10 Hot companies by hand

**P7 · README, demo, submit (day 7)**

- [ ] README: architecture, add a source, add a signal, scoring, cost per 100 documents, limitations and terms per site
- [ ] Record the 2–5 minute demo: scan, ranked list, drill-down, evaluation
- [ ] Email repo, video, CSV and resume with the required subject line

### Deliverables checklist

| Deliverable | Phase | Done when |
| --- | --- | --- |
| Backend with 3+ connectors and separate detect / resolve / score modules | P1–P4 | Pipeline runs end to end from CLI and API |
| Frontend | P5 | Run panel, filtered list, drill-down and run log all work against the API |
| Sample run CSV | P6 | ≥ 25 qualifying companies; CSV committed |
| Evaluation report | P6 | ≥ 40 labelled docs, precision and recall by match type, 3 failure cases |
| README | P7 | All six required sections present, with measured cost per 100 documents |
| Demo video | P7 | 2–5 minutes, covers the four required flows |

### Working method (AI-assisted build)

- Build module by module with an AI coding tool, one prompt per module, each with its Pydantic contract and tests named up front.
- Review every generated module against this PRD before moving on; the verifier, scorer and resolver get hand-written tests.
- Commit at each gate, and submit as soon as G3 passes and the README is honest; polish only after that.
