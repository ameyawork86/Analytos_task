# Labels to settle in the human review

The first-pass labels in `labels.jsonl` were drafted by the AI coding assistant. These cases are where the current
classifier and the draft label disagree **and** the label itself is debatable. No label was changed to match the
model: decide each one on the text, edit `labels.jsonl`, and re-run `python -m eval.run_eval` (cached, free).

Each entry gives the draft label, what the classifier said, and the question to decide.

## Label consistency (decide once, apply to all)

1. **Raising buffer stock because of supply problems: is that `safety_stock_lead_time_review`?**
   - Optex 10-K (dev): "stocking higher inventory 'safety stock' levels to ensure adequate lead time" is labelled **positive (direct)**.
   - Scientific Industries 10-K (test): "keeps more than normal quantities on hand of the critical components that cannot easily be procured" is labelled **negative**.
   - These say the same thing. The classifier marks both positive. Pick one rule and label both the same way.

2. **Does a reported supplier delay in a 10-K count as `supplier_delay_manual_investigation`?**
   - MultiSensor 10-Q (dev): "Due to supplier delays, hardware for the rollout was delivered shortly after quarter end" is labelled **positive (direct)**.
   - Optex 10-K (dev): "The delays in key components … negatively impacted our production levels and pushed the delivery dates of several of our contracts" is labelled **negative** for this signal, though the classifier (0.96) and the MultiSensor label say yes.

## Match type (direct vs indirect)

The rule the classifier follows: *direct* = the quote names the signal's subject in its usual words; *indirect* = the
subject is not named and must be inferred. Under that rule these draft labels look wrong:

3. **Zipline, Head of Logistics (dev)**: "Drive emergency air freight towards zero" names emergency freight, so `emergency_purchases_expediting` would be **direct**, not indirect.
4. **Form Energy, Production Planner (dev)**: "Partner with IT and Oracle support teams for upgrades" names the ERP upgrade, so `erp_modernization` would be **direct**.
5. **Optex 10-K (dev)**: "delays in key components … negatively impacted our production levels" does not name a shortage, so `material_shortages_disrupt_production` would be **indirect**, not direct.

## Present or not

6. **Vast, Demand & Supply Planner (test)**: `manual_daily_shortage_reports` is labelled direct from "Enhance visibility … through Line of Balance (LOB), shortage reports, long-lead trackers and Clear-to-Build dashboards." That duty is about building dashboards, not compiling a daily list by hand. Keep it, or drop it?
7. **Vast, Demand & Supply Planner (test)**: the classifier adds `material_shortages_disrupt_production` (0.79) from "resolving constraints" in Clear-to-Build meetings. Probably a fair miss to keep as a false positive, but check.
8. **ADTRAN 10-Q (dev)**: `excess_and_shortage_coexist` is labelled from "write downs of excess or obsolete inventory" in a risk-factor summary that also says "may continue". Is that reported experience, or hedged risk language (which the guide says is not a signal)?
9. **Mach Industries, Production Scheduler (test)**: `frequent_schedule_revisions` is labelled from "comfortable navigating evolving priorities", which sits in the candidate description. The classifier ignores candidate-description text by design. Keep the label, or drop it?
