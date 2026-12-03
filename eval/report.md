# Evaluation report

Generated 2026-12-03T11:19:12+00:00 on 43 hand-labelled documents (28 negatives). Gold matches: 20 direct, 10 indirect. Unit: (document, signal); a prediction counts if it passes the quote verifier and has confidence >= scoring.min_confidence.

| Mode | Split | Type | Precision | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| keyword-only | all | direct | 0.41 | 0.60 | 0.49 | 12 | 17 | 8 |
| keyword-only | all | indirect | n/a | 0.00 | n/a | 0 | 0 | 10 |
| keyword-only | all | signal (type ignored) | 0.48 | 0.47 | 0.47 | 14 | 15 | 16 |

## All errors (keyword-only, all)

- **false positive** · `corporate_ai_initiative` · Rocket Lab / Finance Manager - Manufacturing & Supply Chain quote: "Experience leading digital transformation initiatives across finance, operations, and supply chain." — pred direct
- **false positive** · `supplier_delay_manual_investigation` · Zipline / Global Supply Manager quote: "You will operate at the intersection of manufacturing ramp execution, product engineering, and global sourcing—delivering reliable, scalable supply for systems " — pred direct
- **false negative** · `frequent_schedule_revisions` · Mach Industries / Production Scheduler — gold indirect
- **false positive** · `increasing_product_variety` · Mach Industries / Production Scheduler quote: "The ideal candidate thrives in a fast-paced, high-mix manufacturing environment, demonstrates strong attention to detail, and is comfortable navigating evolving" — pred direct
- **false negative** · `supplier_delay_manual_investigation` · Mach Industries / Production Scheduler — gold indirect
- **false positive** · `increasing_product_variety` · Ursa Major / Supplier Engineering Technician II quote: "3 years of experience in manufacturing, quality, or supplier-facing roles in a high product complexity environment, such as Space, Aerospace, Defense, or Medica" — pred direct
- **false positive** · `confirmed_vs_requested_dates` · Ursa Major / Supplier Engineering Technician II quote: "Support Supply Chain by updating contractual due dates, follow up with PO acknowledgments, update tracking and closing Purchase Orders as necessary." — pred direct
- **false negative** · `material_shortages_disrupt_production` · Divergent Technologies / Material Planner — gold direct
- **false positive** · `confirmed_vs_requested_dates` · Divergent Technologies / Material Planner quote: "Confirming and tracking delivery dates." — pred direct
- **wrong match type** · `erp_modernization` · Form Energy / Production Planner quote: "Experience supporting ERP implementation or upgrade projects." — gold indirect — pred direct
- **false positive** · `increasing_product_variety` · Saronic Technologies / Material Expeditor quote: "Experience supporting prototype builds or low-volume, high-mix manufacturing environments." — pred direct
- **wrong match type** · `supplier_delay_manual_investigation` · Saronic Technologies / Material Expeditor quote: "Proactively identify material shortages, late deliveries, or supply chain risks and drive timely resolution." — gold indirect — pred direct
- **false positive** · `excess_and_shortage_coexist` · WHOOP / Apparel & Accessories Inventory Planner quote: "Monitor inventory levels, analyze selling trends, and proactively identify risks and opportunities, including potential stockouts, excess inventory, and slow-mo" — pred direct
- **false positive** · `erp_modernization` · Zoox / Logistics MRO Associate quote: "Experience in SAP S/4HANA EWM, TM, MM, or PM is a plus" — pred direct
- **false negative** · `manual_daily_shortage_reports` · Formlabs / Global Sourcing Manager — gold indirect
- **false negative** · `material_shortages_disrupt_production` · Relativity Space / Production Planner — gold indirect
- **false negative** · `manual_daily_shortage_reports` · Relativity Space / Production Planner — gold indirect
- **false positive** · `pfep_kanban_implementation` · Relativity Space / Production Planner quote: "Log incoming work requests into the Kanban system on the same day you receive them, with a clear title and priority, so that every request is tracked outside of" — pred direct
- **false negative** · `emergency_purchases_expediting` · Vast / Demand & Supply Planner — gold direct
- **false negative** · `confirmed_vs_requested_dates` · Vast / Demand & Supply Planner — gold indirect
- **false negative** · `emergency_purchases_expediting` · Zipline / Head of Logistics, Africa — gold indirect
- **false negative** · `erp_modernization` · Optex Systems Holdings Inc / 10-K filed 2025-12-17 (period 2025-09-28) — gold direct
- **false negative** · `emergency_purchases_expediting` · Optex Systems Holdings Inc / 10-K filed 2025-12-17 (period 2025-09-28) — gold direct
- **false negative** · `pfep_kanban_implementation` · Optex Systems Holdings Inc / 10-K filed 2025-12-17 (period 2025-09-28) — gold direct
- **false negative** · `erp_modernization` · REGENERON PHARMACEUTICALS, INC. / 10-Q filed 2026-10-30 (period 2026-09-30) — gold direct
- **false positive** · `safety_stock_lead_time_review` · REGENERON PHARMACEUTICALS, INC. / 10-Q filed 2026-10-30 (period 2026-09-30) quote: "For example, the impact of having to prioritize certain manufacturing-related resources for our COVID-19 monoclonal antibodies included, among other things, dra" — pred direct
- **false negative** · `corporate_ai_initiative` · REGENERON PHARMACEUTICALS, INC. / 10-Q filed 2026-10-30 (period 2026-09-30) — gold direct
- **false negative** · `material_shortages_disrupt_production` · ADTRAN Holdings, Inc. / 10-Q filed 2026-11-05 (period 2026-09-30) — gold direct
- **false negative** · `excess_and_shortage_coexist` · ADTRAN Holdings, Inc. / 10-Q filed 2026-11-05 (period 2026-09-30) — gold indirect
- **false positive** · `inventory_reduction_mandate` · LOUISIANA-PACIFIC CORP / 10-Q filed 2026-11-03 (period 2026-09-30) quote: "The improvement was driven by $23 million of net price gains, $4 million from higher sales volumes, and a $2 million decrease in marketing expense, partially of" — pred direct
- **false positive** · `emergency_purchases_expediting` · Terrestrial Energy Inc. /DE/ / 10-K filed 2026-03-30 (period 2025-12-31) quote: "Department of Energy (“DOE”) pathway (the Advanced Reactor Pilot Program) to fast-track commercial licensing activities for small and modular nuclear plants tha" — pred direct
- **false positive** · `supplier_delay_manual_investigation` · Terrestrial Energy Inc. /DE/ / 10-K filed 2026-03-30 (period 2025-12-31) quote: "As a result, supplier delays, unexpected performance testing results, issues in the manufacturing process or procuring necessary materials, international procur" — pred direct
- **false positive** · `safety_stock_lead_time_review` · MADRIGAL PHARMACEUTICALS, INC. / 10-K filed 2026-02-19 (period 2025-12-31) quote: "1.87 “Safety Stock” or “Materials Safety Stock” has the meaning set forth in Section 4.6(a)." — pred direct
