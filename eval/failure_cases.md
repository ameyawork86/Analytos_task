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
