"""Signal Radar UI. Talks to the FastAPI backend (RADAR_API_URL, default http://127.0.0.1:8000).

Run:  streamlit run ui/streamlit_app.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st

API = os.environ.get("RADAR_API_URL", "http://127.0.0.1:8000").rstrip("/")
ROOT = Path(__file__).resolve().parent.parent
TIER_COLORS = {"Hot": "🔴", "Warm": "🟠", "Watch": "⚪"}

st.set_page_config(page_title="Stockly Signal Radar", page_icon="📡", layout="wide")


def api(method: str, path: str, raw: bool = False, **kw):
    try:
        r = httpx.request(method, f"{API}{path}", timeout=kw.pop("timeout", 30), **kw)
    except httpx.HTTPError as e:
        st.error(f"Cannot reach the API at {API}: {e}. Start it with `uvicorn app.api.main:app`.")
        st.stop()
    if r.status_code >= 400:
        st.error(f"API {r.status_code}: {r.text[:300]}")
        return None
    if raw:
        return r.content
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


@st.cache_data(ttl=60)
def signal_catalogue():
    return api("GET", "/signals") or []


# ---------------------------------------------------------------- sidebar
st.sidebar.title("📡 Signal Radar")
st.sidebar.caption("Buying signals for Stockly, with verbatim evidence.")
page = st.sidebar.radio("Page", ["Companies", "Company drill-down", "Run a scan", "Run log", "Evaluation"],
                        key="page")
health = api("GET", "/health")
if health:
    st.sidebar.caption(f"API ok · config {health['config_hash']} · {health['signals']} signals")


# ---------------------------------------------------------------- companies
def companies_page():
    st.header("Ranked companies")
    cat = signal_catalogue()
    names = {s["id"]: f"{s['name']} ({s['strength']})" for s in cat}
    c1, c2, c3, c4, c5 = st.columns([1.2, 2.5, 1.4, 1, 1])
    tiers = c1.multiselect("Tier", ["Hot", "Warm", "Watch"], default=["Hot", "Warm"])
    sigs = c2.multiselect("Signal", list(names), format_func=lambda x: names[x])
    srcs = c3.multiselect("Source", ["job_posting", "filing", "news"])
    min_score = c4.number_input("Min score", 0.0, 100.0, 0.0, 0.5)
    non_icp = c5.toggle("Show non-ICP", value=False)
    params = [("min_score", min_score), ("include_non_icp", str(non_icp).lower())]
    params += [("tier", t) for t in tiers] + [("signal_id", s) for s in sigs] + [("source_type", s) for s in srcs]
    rows = api("GET", "/companies", params=params) or []
    if not rows:
        st.info("No companies match. Run a scan or loosen the filters.")
        return
    df = pd.DataFrame(rows)
    df.insert(0, " ", df["tier"].map(TIER_COLORS))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Companies", len(df))
    m2.metric("Hot", int((df.tier == "Hot").sum()))
    m3.metric("Warm", int((df.tier == "Warm").sum()))
    m4.metric("ICP verified", int((df.icp_status == "icp").sum()))
    cols = [" ", "rank", "company", "domain", "location", "score", "tier", "num_signals", "top_signals",
            "stockly_modules", "last_seen", "icp_status", "sources"]
    ev = st.dataframe(
        df[cols], hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={"score": st.column_config.NumberColumn(format="%.2f"),
                       "top_signals": st.column_config.TextColumn(width="large")},
    )
    sel = ev.selection.rows if ev and ev.selection else []
    if sel:
        st.session_state["company_id"] = df.iloc[sel[0]]["company_id"]
        st.success(f"Selected {df.iloc[sel[0]]['company']}. Open **Company drill-down** in the sidebar.")
    d1, d2, _ = st.columns([1, 1, 4])
    q = "&".join(f"{k}={v}" for k, v in params)
    d1.download_button("Export CSV", api("GET", f"/export?format=csv&{q}", raw=True) or b"", "signal_radar_companies.csv", "text/csv")
    d2.download_button("Export JSON", api("GET", f"/export?format=json&kind=companies&{q}", raw=True) or b"",
                       "signal_radar_companies.json", "application/json")
    d3, _ = st.columns([1, 5])
    d3.download_button("Export evidence CSV", api("GET", f"/export?format=csv&kind=signals&{q}", raw=True) or b"",
                       "signal_radar_signals.csv", "text/csv")


# ---------------------------------------------------------------- drill-down
def drilldown_page():
    st.header("Company drill-down")
    rows = api("GET", "/companies", params=[("include_non_icp", "true")]) or []
    if not rows:
        st.info("No scored companies yet.")
        return
    options = {r["company_id"]: f"{TIER_COLORS[r['tier']]} {r['company']} · {r['score']:.1f}" for r in rows}
    current = st.session_state.get("company_id")
    ids = list(options)
    cid = st.selectbox("Company", ids, index=ids.index(current) if current in ids else 0, format_func=lambda x: options[x])
    data = api("GET", f"/companies/{cid}")
    if not data:
        return
    co, sc, signals = data["company"], data["score"], data["signals"]
    st.subheader(f"{co['name']}  {('· ' + co['domain']) if co['domain'] else ''}")
    a, b, c, d = st.columns(4)
    a.metric("Tier", sc["tier"] if sc else "-")
    b.metric("Score", f"{sc['score']:.2f}" if sc else "-", help="Sum over distinct signals of weight × confidence × recency × source boost")
    c.metric("Signals", len(sc["breakdown"]) if sc else 0)
    d.metric("ICP", co["icp_status"])
    st.caption(f"{co['location']} · employees: {co['employees'] or 'unknown'} · "
               f"{('NAICS ' + co['naics']) if co['naics'] else ('SIC ' + co['sic']) if co['sic'] else 'industry code unknown'}"
               f" · firmographics: {co['firmographics_source'] or 'n/a'}")
    if co["icp_flags"]:
        st.caption("ICP notes: " + "; ".join(co["icp_flags"]))

    if sc:
        st.markdown("#### Sales hand-off")
        st.markdown(f"**Likely buyer:** {sc['persona']}")
        st.code(sc["outreach"], language=None)
        st.caption(f"Outreach written by: {sc['outreach_method'] or 'n/a'}")

        st.markdown("#### How the score was calculated")
        bd = pd.DataFrame(sc["breakdown"])
        bd = bd[["signal_name", "strength", "weight", "confidence", "age_days", "decay", "source_types", "source_boost",
                 "signal_score", "counts_for_hot"]]
        bd["source_types"] = bd["source_types"].map(", ".join)
        st.dataframe(bd, hide_index=True, width="stretch")
        st.caption("signal score = weight × confidence × 2^(−age/half-life) × source boost (best evidence per signal). "
                   f"Total = {sc['score']:.2f}; Hot threshold uses only Very high/High/Medium-high signals "
                   f"({sc['hot_eligible_score']:.2f}).")

    st.markdown("#### Evidence")
    if not signals:
        st.info("No signals.")
        return
    ev = pd.DataFrame(signals)
    show = ev[["signal", "strength", "match_type", "evidence_quote", "source_type", "source_url", "date_posted",
               "confidence", "stockly_alignment", "detector", "reason", "counted_in_score"]]
    st.dataframe(show, hide_index=True, width="stretch",
                 column_config={"source_url": st.column_config.LinkColumn("source", display_text="open"),
                                "evidence_quote": st.column_config.TextColumn(width="large"),
                                "reason": st.column_config.TextColumn(width="medium")})


# ---------------------------------------------------------------- run a scan
def scan_page():
    st.header("Run a scan")
    t1, t2 = st.tabs(["On-demand scan", "Single-company lookup"])
    with t1:
        with st.form("scan"):
            c1, c2 = st.columns(2)
            query = c1.text_input("Search query (optional)", placeholder="material planner")
            region = c2.text_input("Region (optional)", placeholder="midwest, TX, Ohio")
            companies = st.text_input("Companies or domains (optional, comma-separated)", placeholder="Formlabs, velo3d.com")
            c3, c4, c5 = st.columns(3)
            sources = c3.multiselect("Sources (default: all enabled)", ["greenhouse", "lever", "ashby", "edgar", "jsearch", "adzuna", "gnews"])
            max_docs = c4.number_input("Max documents (0 = no cap)", 0, 5000, 0, 50)
            offline = c5.checkbox("Offline (replay cached raw data)")
            go = st.form_submit_button("Start scan", type="primary")
        if go:
            body = {"query": query, "region": region, "sources": sources, "offline": offline,
                    "companies": [c.strip() for c in companies.split(",") if c.strip()],
                    "max_docs": int(max_docs) or None}
            res = api("POST", "/scans", json=body)
            if res:
                st.session_state["run_id"] = res["run_id"]
                watch_run(res["run_id"])
    with t2:
        dom = st.text_input("Company domain", placeholder="formlabs.com")
        refresh = st.checkbox("Fetch fresh data even if already known")
        if st.button("Look up", disabled=not dom):
            with st.spinner("Scanning this company..."):
                res = api("GET", "/lookup", params={"domain": dom, "refresh": str(refresh).lower()}, timeout=900)
            if res:
                if not res["companies"]:
                    st.warning("No signals found for that domain in the configured sources.")
                for item in res["companies"]:
                    co, sc = item["company"], item["score"]
                    st.subheader(f"{co['name']} · {sc['tier'] if sc else 'no score'} · {sc['score']:.2f}" if sc else co["name"])
                    if item["signals"]:
                        st.dataframe(pd.DataFrame(item["signals"])[["signal", "strength", "match_type", "evidence_quote",
                                                                    "source_url", "date_posted", "confidence"]],
                                     hide_index=True, width="stretch",
                                     column_config={"source_url": st.column_config.LinkColumn("source", display_text="open")})


def watch_run(run_id: str):
    box = st.status(f"Run {run_id} started", expanded=True)
    last = 0
    while True:
        data = api("GET", f"/scans/{run_id}")
        if not data:
            break
        for e in data["events"][last:]:
            box.write(f"`{e['source']}` {e['event']} {e['detail'][:160]}")
        last = len(data["events"])
        s = data["stats"]
        if s["status"] != "running":
            box.update(label=f"Run {run_id}: {s['status']} · {s['matches']} matches · ${s['cost_usd']:.2f}",
                       state="complete" if s["status"] == "done" else "error")
            break
        time.sleep(2)


# ---------------------------------------------------------------- run log
def runlog_page():
    st.header("Run log")
    runs = api("GET", "/scans", params={"limit": 30}) or []
    if not runs:
        st.info("No runs yet.")
        return
    ids = [r["run_id"] for r in runs]
    default = ids.index(st.session_state["run_id"]) if st.session_state.get("run_id") in ids else 0
    rid = st.selectbox("Run", ids, index=default,
                       format_func=lambda x: next(f"{r['run_id']} · {r['mode']} · {r['status']}" for r in runs if r["run_id"] == x))
    data = api("GET", f"/scans/{rid}")
    s = data["stats"]
    st.caption(f"LLM: {s['llm_mode']} · config {s['config_hash']} · params {s['params']}")
    cols = st.columns(6)
    for col, (label, key) in zip(cols, [("Docs fetched", "docs_fetched"), ("Docs kept", "docs_relevant"),
                                        ("Matches", "matches"), ("Rejected quotes", "rejections"),
                                        ("Errors", "errors"), ("Retries", "retries")]):
        col.metric(label, s[key])
    cols = st.columns(6)
    for col, (label, val) in zip(cols, [("Sources hit", ", ".join(s["sources_hit"])), ("HTTP requests", s["http_requests"]),
                                        ("LLM calls", s["llm_calls"]), ("Input tokens", f"{s['input_tokens']:,}"),
                                        ("Output tokens", f"{s['output_tokens']:,}"), ("LLM cost", f"${s['cost_usd']:.2f}")]):
        col.metric(label, val)
    ev = pd.DataFrame(data["events"])
    if not ev.empty:
        lvl = st.multiselect("Levels", ["info", "warn", "error"], default=["info", "warn", "error"])
        st.dataframe(ev[ev.level.isin(lvl)][["ts", "level", "source", "event", "detail"]], hide_index=True,
                     width="stretch")


# ---------------------------------------------------------------- evaluation
def eval_page():
    st.header("Evaluation")
    report = ROOT / "eval" / "report.md"
    if report.exists():
        st.markdown(report.read_text(encoding="utf-8"))
    else:
        st.info("Run `python -m eval.run_eval` to produce eval/report.md.")


{"Companies": companies_page, "Company drill-down": drilldown_page, "Run a scan": scan_page,
 "Run log": runlog_page, "Evaluation": eval_page}[page]()
