# **Stockly Signal Radar – GTM Engineer Task**

**An AI-powered buying-signal finder for Stockly by Analytos Labs**

## **Task Overview**

You are asked to design and build **Signal Radar**, a tool that finds manufacturing companies showing buying signals for **Stockly**. Stockly is the AI inventory and supply-planning layer that Analytos Labs builds on top of a company's existing ERP.

Signal Radar scans public sources, starting with **job postings**. It finds companies that mention a Stockly buying signal, either **directly** or **indirectly**. It then returns a **ranked list of companies**, with the signal, the evidence and the source URL for each match.

👉 **Strongly encouraged:** Use vibe coding. Let AI coding tools such as Cursor, Claude or GitHub Copilot write most of the code. Your job is to review, refine and test it, and to make sure it is correct.

👉 **Early submission is encouraged.** We value working systems and clear thinking over completeness or polish.

👉 **Important:** We are not looking for the scraper that collects the most pages. We want to see how you turn a product's buying signals into a pipeline that is repeatable and explainable, with output a sales rep would trust enough to act on.

## **Context: Stockly buying signals**

These are the signals your tool must detect. Strength says how strongly the signal predicts a real need for Stockly.

| Buying signal | Strength |
| :---- | :---- |
| Material shortages disrupt production | Very high |
| Excess inventory and shortages coexist | Very high |
| Safety stock and lead times reviewed periodically | Very high |
| Supplier delays require manual order-impact investigation | Very high |
| PFEP or Kanban implementation | Very high |
| Inventory reduction mandate without service compromise | Very high |
| Manual daily shortage reports | High |
| Emergency purchases / expediting | High |
| Confirmed dates differ from requested dates | High |
| Frequent production schedule revisions | High |
| Increasing product variety | High |
| Difficulty hiring experienced planners | Medium-high |
| Knowledge concentrated in a few employees | Medium-high |
| ERP modernization | Conditional |
| Corporate AI initiative | Low |

### **Direct vs indirect: what we mean**

| Signal | Direct mention (example) | Indirect mention (example) |
| :---- | :---- | :---- |
| PFEP or Kanban implementation | "Lead our Kanban and PFEP rollout across 3 plants" | "Design point-of-use replenishment loops and two-bin systems" |
| Manual daily shortage reports | "Prepare the daily shortage report" | "Own the morning hot list of short parts for production" |
| Emergency purchases / expediting | "Expedite critical materials" | "Work with suppliers on premium freight to protect ship dates" |
| Supplier delays require manual investigation | "Investigate supplier delays and their impact on orders" | "Chase past-due POs and tell production which jobs will slip" |
| Inventory reduction mandate | "Reduce inventory 20% while keeping on-time delivery" | "Improve inventory turns and free up working capital" (10-K or earnings call) |
| Difficulty hiring experienced planners | — | The same Material Planner role reposted for 90+ days, or several planner roles open at once |

The last row matters: some signals live in the **pattern** of postings rather than in the text of one posting.

## **Signal Radar Capabilities**

### **1\. Source connectors**

**Must have:** job postings from **at least 2 sources**, for example:

* Public applicant-tracking job boards (Greenhouse, Lever, Ashby and Workday career pages expose public listings)  
* Job search APIs (for example Adzuna, or a Google Jobs API such as SerpAPI or JSearch)

**Add at least 1 non-job source**, for example:

* News and press releases (GDELT, Google News RSS)  
* SEC EDGAR full-text search (10-K, 10-Q and earnings call text about shortages, inventory reduction or supplier delays)  
* Company websites, blogs or trade publications

⚠️ Use official APIs or public pages only. Respect robots.txt and each site's terms. **Do not scrape LinkedIn** or anything behind a login. Cache the raw documents so a run can be reproduced.

### **2\. Signal detection (direct and indirect)**

* Detect both **direct** mentions (the signal is stated) and **indirect** ones (the signal is implied by the work described).  
* Every match must include: signal ID, match type (direct or indirect), an **exact evidence quote** from the source, confidence (0–1) and a one-line reason.  
* **No quote, no signal.** Reject any match whose quote does not appear word for word in the source text. This is how you stop the model from inventing evidence.  
* A hybrid approach is expected: a fast keyword pass for direct mentions, and an LLM classifier for indirect ones.  
* The signal list must live in a config file (YAML or JSON), not in code, so the GTM team can add or edit a signal without a developer.

### **3\. Company resolution and ICP filter**

* Resolve company names to one record per company ("ACME Mfg. Inc." and "Acme Manufacturing" are the same company). Capture the domain where possible.  
* Merge evidence for the same company across sources.  
* Filter to the ICP, with every setting configurable. Defaults: manufacturing (NAICS 31–33), US, roughly 50–5,000 employees.  
* Handle staffing agencies: drop the posting, or resolve it to the real employer when the posting names them.

### **4\. Scoring and ranking**

Give each company a score that combines:

* Signal strength weight (suggested: Very high 5, High 4, Medium-high 3, Conditional 1, Low 0.5)  
* Match confidence  
* Recency (older evidence counts less)  
* Breadth: several different signals beat one signal repeated many times  
* Source diversity: the same signal confirmed by a job posting and a 10-K beats either alone

Rules:

* Conditional and Low signals on their own can never put a company in the top tier.  
* Each score must be explainable: show how it was calculated.  
* Assign a tier: **Hot**, **Warm** or **Watch**.

### **5\. Output**

**Company list:** rank, company, domain, location, score, tier, number of signals, top signals, matched Stockly modules, date last seen.

**Company drill-down,** one row per signal found:

| Field | Example |
| :---- | :---- |
| Signal | Manual daily shortage reports |
| Strength | High |
| Match type | Indirect |
| Evidence quote | "Own the morning hot list of short parts…" |
| Source type | Job posting |
| Source URL | https\://… |
| Date posted | 2026-11-18 |
| Confidence | 0.82 |
| Stockly alignment | Dashboard |

**Sales hand-off,** per company:

* **Likely buyer persona** (for example VP Supply Chain, Materials Manager or Plant Manager)  
* **One-line outreach angle** built on the evidence (for example: "Saw you're hiring a planner to run the daily shortage list. We help teams like yours replace that list with live shortage alerts.")

**Export:** CSV and JSON. Optional: push to a CRM by API or webhook.

### **6\. Run modes**

* **On-demand:** run a scan from a search query, region or list of companies  
* **Single-company lookup:** enter a domain and get its signals  
* **Scheduled (optional):** daily refresh that reports only new evidence

### **7\. Evaluation set (very important)**

* Label by hand **at least 40 documents** (job postings and other sources) with the signals that apply. Include **at least 10 negatives**: postings with no signal, or from companies outside manufacturing.  
* Report **precision and recall** for direct and indirect matches separately.  
* Show **3 cases where your tool got it wrong** and explain why.

An honest evaluation matters more to us than high numbers.

## **🧠 Agent Personality (System Prompt Template)**

You are Signal Radar, a GTM analyst for manufacturing.

* You look for business pain, not technology buzzwords  
* You never report a signal without a word-for-word quote from the source  
* You say whether each signal is stated or inferred  
* You favor precision over recall, because a false Hot lead wastes a rep's time  
* You weigh signals by strength and recency  
* You always return structured output

Example output for one match:

{  
  "company": "Acme Manufacturing",  
  "domain": "acmemfg.com",  
  "signal\_id": "manual\_daily\_shortage\_reports",  
  "strength": "High",  
  "match\_type": "indirect",  
  "evidence\_quote": "Own the morning hot list of short parts for production",  
  "source\_type": "job\_posting",  
  "source\_url": "https\://…",  
  "published\_at": "2026-11-18",  
  "confidence": 0.82,  
  "reason": "A daily hot list of short parts is a manual shortage report.",  
  "stockly\_alignment": \["Dashboard"\]  
}

## **✅ Expected Deliverables**

### **1\. Backend**

* Python (FastAPI recommended)  
* Source connectors (at least 2 job sources and 1 other source)  
* Signal detection, company resolution and scoring, as separate modules  
* APIs: start a scan, list companies, get a company's signals, export

### **2\. Frontend**

* Simple UI (React or Next.js; Streamlit is acceptable)  
* Run panel to start a scan  
* Ranked company list with filters (tier, signal, source)  
* Company drill-down with evidence and links  
* Run log: sources hit, documents fetched, matches, errors and retries, LLM tokens and cost

### **3\. Sample run**

* A real run that finds **at least 25 US manufacturing companies** with at least one Very high or High signal  
* The exported CSV committed in the repo

### **4\. Evaluation report**

* Labeled set, precision and recall, and the 3 failure cases

### **5\. Documentation**

README.md including:

* Architecture overview (source → extract → resolve → score → output)  
* How to add a source  
* How to add or edit a signal  
* Scoring logic  
* Cost per 100 documents processed  
* Limitations, and how you handled each site's terms of use

## **🧪 Evaluation Criteria**

| Area | What we look for |
| :---- | :---- |
| GTM thinking | Signals tied to real buyer pain; outreach angles a rep would actually send |
| Signal quality | Precision, grounded evidence, a sensible direct vs indirect split |
| Architecture | Clean separation of source, extraction, resolution, scoring and output |
| Extensibility | Easy to add a source or a signal |
| Observability | Run logs, errors, cost tracking |
| Data responsibility | Respects terms of use; no gated or logged-in scraping |
| Code quality | Readable, modular |

## **📦 Method of Submission**

### **Submission checklist**

* GitHub repo (stockly-signal-radar)  
* Demo video (2–5 mins) showing:  
  * Running a scan  
  * The ranked company list  
  * Drilling into a company's evidence and source links  
  * Evaluation results  
  * Available to join: Immediate or not  
* Output CSV  
* Latest resume

### **📧 Send to**

santosh.thota@analytos.ai

**Subject:** Signal Radar GTM Task – \<Your Name\>

## **🔥 Final Note to Candidates**

Use vibe coding aggressively. Generate fast, validate carefully and submit early.

Think like a seller, not only like an engineer: a short list of companies with strong evidence beats a long list of weak matches.

We value clarity, working flows and reasoning more than perfect polish.