# Evaluation report

Generated 2026-12-05T09:39:35+00:00 on 61 hand-labelled documents (37 negatives). Gold matches: 33 direct, 11 indirect. Unit: (document, signal); a prediction counts if it passes the quote verifier and has confidence >= scoring.min_confidence.

Splits: holdout 18 docs, test 21 docs, dev 22 docs. **holdout** is the headline: those documents were picked and labelled after the last tuning round and never used for tuning. **test** was meant to be held out, but one prompt revision was written from errors on both dev and test, so it is optimistic. **dev** is the tuning set. All labels are first-pass drafts awaiting human review (`LABEL_REVIEW.md`).

| Mode | Split | Type | Precision | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| keyword-only | holdout | direct | 0.71 | 0.77 | 0.74 | 10 | 4 | 3 |
| keyword-only | holdout | indirect | n/a | 0.00 | n/a | 0 | 0 | 1 |
| keyword-only | holdout | signal (type ignored) | 0.71 | 0.71 | 0.71 | 10 | 4 | 4 |
| keyword-only | test | direct | 0.41 | 0.64 | 0.50 | 7 | 10 | 4 |
| keyword-only | test | indirect | n/a | 0.00 | n/a | 0 | 0 | 5 |
| keyword-only | test | signal (type ignored) | 0.47 | 0.50 | 0.48 | 8 | 9 | 8 |
| keyword-only | dev | direct | 0.46 | 0.67 | 0.55 | 6 | 7 | 3 |
| keyword-only | dev | indirect | n/a | 0.00 | n/a | 0 | 0 | 5 |
| keyword-only | dev | signal (type ignored) | 0.54 | 0.50 | 0.52 | 7 | 6 | 7 |
| keyword-only | all | direct | 0.52 | 0.70 | 0.60 | 23 | 21 | 10 |
| keyword-only | all | indirect | n/a | 0.00 | n/a | 0 | 0 | 11 |
| keyword-only | all | signal (type ignored) | 0.57 | 0.57 | 0.57 | 25 | 19 | 19 |
| hybrid (keyword + LLM) | holdout | direct | 1.00 | 0.69 | 0.82 | 9 | 0 | 4 |
| hybrid (keyword + LLM) | holdout | indirect | n/a | 0.00 | n/a | 0 | 0 | 1 |
| hybrid (keyword + LLM) | holdout | signal (type ignored) | 1.00 | 0.64 | 0.78 | 9 | 0 | 5 |
| hybrid (keyword + LLM) | test | direct | 1.00 | 0.91 | 0.95 | 10 | 0 | 1 |
| hybrid (keyword + LLM) | test | indirect | 0.33 | 0.20 | 0.25 | 1 | 2 | 4 |
| hybrid (keyword + LLM) | test | signal (type ignored) | 0.85 | 0.69 | 0.76 | 11 | 2 | 5 |
| hybrid (keyword + LLM) | dev | direct | 0.89 | 0.89 | 0.89 | 8 | 1 | 1 |
| hybrid (keyword + LLM) | dev | indirect | 0.50 | 0.40 | 0.44 | 2 | 2 | 3 |
| hybrid (keyword + LLM) | dev | signal (type ignored) | 0.92 | 0.86 | 0.89 | 12 | 1 | 2 |
| hybrid (keyword + LLM) | all | direct | 0.96 | 0.82 | 0.89 | 27 | 1 | 6 |
| hybrid (keyword + LLM) | all | indirect | 0.43 | 0.27 | 0.33 | 3 | 4 | 8 |
| hybrid (keyword + LLM) | all | signal (type ignored) | 0.91 | 0.73 | 0.81 | 32 | 3 | 12 |

LLM (openai:gpt-6.2-sol): 50 of 61 documents classified (the rest failed the relevance gate), 0 new calls, 50 cached, 0 failed, new-call cost $0.00.

## Three cases the tool got wrong

### 1. False positive: inferring a shortage from "resolving constraints" (Vast, Demand & Supply Planner, test split)

- **Quote:** "Serve as a key resource in Clear-to-Build and Material Readiness meetings, providing accurate material availability insights and resolving constraints."
- **Predicted:** `material_shortages_disrupt_production`, indirect, confidence 0.79. **Gold:** not present.
- **Model's reason:** "The planner resolves material constraints in Clear-to-Build meetings, which suggests that unavailable parts can hold up builds."
- **Why it is wrong:** "constraints" and "material availability insights" never say that parts are short or that builds are held up. The model inferred the pain from the meeting's name. The prompt rule that a duty naming the pain counts as the signal is right, but here the pain is not named, so the rule was stretched to cover an inference.
- **Fix we would make:** for indirect matches on the Very high shortage signal, require a named missing part, a held-up build or a line stoppage in the quote, and count indirect matches only at confidence 0.8 or above. This one (0.79) would then be stored but not scored. Check on dev before adopting: it also costs some true indirect matches.

### 2. False negative: a clear-to-build report is a shortage report (Formlabs, Global Sourcing Manager, test split)

- **Text:** "Maintain clear-to-build reports ahead of NPI builds and provide senior leadership updates on material availability, schedule, and program cost."
- **Gold:** `manual_daily_shortage_reports`, indirect. **Predicted:** nothing for this signal (the posting's PFEP match was found).
- **Why it was missed:** the catalogue describes the signal as "a daily list of short parts compiled by hand", and none of its indirect hints mention clear-to-build. A CTB report is that list under another name, but it is not daily here (it runs ahead of NPI builds), so the model did not connect the two.
- **Fix we would make:** add "Maintain the clear-to-build report and chase the parts that block it" to `indirect_hints`, and say in the description that the list may be called a hot list, a shortage log or a CTB report. Case 1 shows that clear-to-build wording is ambiguous, so the hint should tie the report to short parts, not to the meeting.

### 3. Wrong match type, and one sentence counted as two signals (Optex Systems 10-K, dev split)

- **Quote:** "The delays in key components, combined with labor shortages experienced in fiscal year 2023, negatively impacted our production levels and pushed the delivery dates of several of our contracts into fiscal year 2025 …"
- **Gold:** `material_shortages_disrupt_production`, **direct**. **Predicted:** the same signal as **indirect** (0.98), plus `supplier_delay_manual_investigation`, indirect (0.96), which the gold does not list.
- **Why:** the only shortage the sentence names is a *labor* shortage; the material problem is "delays in key components". Under the match-type rule (direct = the signal's own subject is named) the model's "indirect" is defensible, and the draft label is probably what is wrong. The extra supplier-delay match follows the filing rule we added (a reported supplier delay that pushed out the company's own deliveries counts), which the draft labels apply to MultiSensor but not to Optex.
- **Fix we would make:** settle both points in the human label review (`LABEL_REVIEW.md` items 2 and 5) and apply one rule to every filing. If one sentence keeps producing two signals, consider counting a quote toward at most one signal's score, so a single sentence cannot add both a Very high shortage and a Very high supplier delay.

### Pattern across the held-out documents

All 5 errors on the holdout split are misses, not false alarms (precision 1.00, recall 0.64): a governed schedule-change process (Kairos), pulling hardware into production (SpaceX), a junior role flagging shortages (Bright Machines, a borderline label), and risk-factor sentences in La-Z-Boy's 10-K that mix "have had" with "could". The classifier leans towards precision, as the brief asks; the cost is recall on indirect and mixed-tense wording.

## All errors (hybrid (keyword + LLM), all)

- **false negative** · test · `frequent_schedule_revisions` · Mach Industries / Production Scheduler — gold indirect
- **false negative** · test · `supplier_delay_manual_investigation` · Mach Industries / Production Scheduler — gold indirect
- **wrong match type** · dev · `erp_modernization` · Form Energy / Production Planner quote: "Partner with IT and Oracle support teams for upgrades, configuration changes, and module enhancements." — gold indirect — pred direct
- **false negative** · test · `supplier_delay_manual_investigation` · Saronic Technologies / Material Expeditor — gold indirect
- **false negative** · test · `manual_daily_shortage_reports` · Formlabs / Global Sourcing Manager — gold indirect
- **false negative** · dev · `material_shortages_disrupt_production` · Relativity Space / Production Planner — gold indirect
- **false positive** · test · `material_shortages_disrupt_production` · Vast / Demand & Supply Planner quote: "Serve as a key resource in Clear-to-Build and Material Readiness meetings, providing accurate material availability insights and resolving constraints." — pred indirect
- **false negative** · test · `manual_daily_shortage_reports` · Vast / Demand & Supply Planner — gold direct
- **wrong match type** · dev · `material_shortages_disrupt_production` · Optex Systems Holdings Inc / 10-K filed 2025-12-17 (period 2025-09-28) quote: "The
delays in key components, combined with labor shortages experienced in fiscal year 2023, negatively impacted our production levels
and pushed the delivery d" — gold direct — pred indirect
- **false positive** · dev · `supplier_delay_manual_investigation` · Optex Systems Holdings Inc / 10-K filed 2025-12-17 (period 2025-09-28) quote: "The
delays in key components, combined with labor shortages experienced in fiscal year 2023, negatively impacted our production levels
and pushed the delivery d" — pred indirect
- **false negative** · dev · `excess_and_shortage_coexist` · ADTRAN Holdings, Inc. / 10-Q filed 2026-11-05 (period 2026-09-30) — gold indirect
- **false positive** · test · `safety_stock_lead_time_review` · SCIENTIFIC INDUSTRIES INC / 10-K filed 2026-03-31 (period 2025-12-31) quote: "To minimize the risk of supply shortages, the Company keeps more than normal quantities on hand of the critical components that cannot easily be procured or, wh" — pred indirect
- **false negative** · holdout · `frequent_schedule_revisions` · Kairos Power / Manager, Manufacturing Planning — gold direct
- **false negative** · holdout · `emergency_purchases_expediting` · SpaceX / Production Scheduler (Starship) — gold indirect
- **false negative** · holdout · `material_shortages_disrupt_production` · Bright Machines / Material Handler — gold direct
- **false negative** · holdout · `material_shortages_disrupt_production` · LA-Z-BOY INC / 10-K filed 2026-06-16 (period 2026-04-25) — gold direct
- **false negative** · holdout · `corporate_ai_initiative` · LA-Z-BOY INC / 10-K filed 2026-06-16 (period 2026-04-25) — gold direct
