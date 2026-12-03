"""SQLite store. One file (data/radar.db), plain SQL, no ORM."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.config import DATA_DIR
from app.models import Company, CompanyScore, Document, Match, Rejection, RunStats

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY, source TEXT, source_type TEXT, url TEXT, title TEXT,
  company_raw TEXT, company_key TEXT, company_domain TEXT, location TEXT, country TEXT,
  published_at TEXT, fetched_at TEXT, text TEXT, llm_text TEXT, raw_path TEXT, meta TEXT,
  company_id TEXT, content_hash TEXT, classified_hash TEXT, first_seen_run TEXT
);
CREATE INDEX IF NOT EXISTS ix_doc_company ON documents(company_id);
CREATE TABLE IF NOT EXISTS companies (
  id TEXT PRIMARY KEY, name TEXT, domain TEXT, location TEXT, hq_country TEXT, naics TEXT, sic TEXT,
  employees INTEGER, is_manufacturer TEXT, icp_status TEXT, icp_flags TEXT, firmographics_source TEXT
);
CREATE TABLE IF NOT EXISTS company_aliases (
  alias_normalized TEXT PRIMARY KEY, company_id TEXT, method TEXT, score REAL
);
CREATE TABLE IF NOT EXISTS matches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT, signal_id TEXT, match_type TEXT,
  quote TEXT, quote_start INTEGER, confidence REAL, reason TEXT, detector TEXT, verified INTEGER,
  first_seen_run TEXT
);
CREATE INDEX IF NOT EXISTS ix_match_doc ON matches(document_id);
CREATE TABLE IF NOT EXISTS rejections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, document_id TEXT, signal_id TEXT,
  quote TEXT, reason TEXT, detector TEXT
);
CREATE TABLE IF NOT EXISTS employer_info (
  document_id TEXT PRIMARY KEY, name TEXT, is_staffing_agency INTEGER, real_employer TEXT, is_manufacturer TEXT
);
CREATE TABLE IF NOT EXISTS company_scores (
  company_id TEXT PRIMARY KEY, run_id TEXT, score REAL, hot_eligible_score REAL, tier TEXT,
  breakdown TEXT, persona TEXT, outreach TEXT, outreach_method TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, stats TEXT, started_at TEXT);
CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, level TEXT, source TEXT, event TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_run ON run_events(run_id);
"""


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else DATA_DIR / "radar.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    # ---------- documents ----------
    def upsert_document(self, d: Document, content_hash: str, run_id: str) -> bool:
        """Insert or update. Returns True when the content is new or changed."""
        with self.tx() as c:
            row = c.execute("SELECT content_hash FROM documents WHERE id=?", (d.id,)).fetchone()
            changed = row is None or row["content_hash"] != content_hash
            c.execute(
                """INSERT INTO documents (id, source, source_type, url, title, company_raw, company_key,
                   company_domain, location, country, published_at, fetched_at, text, llm_text, raw_path, meta,
                   content_hash, first_seen_run)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET url=excluded.url, title=excluded.title,
                   company_raw=excluded.company_raw, company_key=excluded.company_key,
                   company_domain=excluded.company_domain, location=excluded.location, country=excluded.country,
                   published_at=excluded.published_at, fetched_at=excluded.fetched_at, text=excluded.text,
                   llm_text=excluded.llm_text, raw_path=excluded.raw_path, meta=excluded.meta,
                   content_hash=excluded.content_hash""",
                (d.id, d.source, d.source_type, d.url, d.title, d.company_raw, d.company_key, d.company_domain,
                 d.location, d.country, _iso(d.published_at), _iso(d.fetched_at), d.text, d.llm_text, d.raw_path,
                 json.dumps(d.meta), content_hash, run_id),
            )
            return changed

    def _doc(self, r: sqlite3.Row) -> Document:
        return Document(
            id=r["id"], source=r["source"], source_type=r["source_type"], url=r["url"], title=r["title"],
            company_raw=r["company_raw"], company_key=r["company_key"] or "", company_domain=r["company_domain"] or "",
            location=r["location"] or "", country=r["country"] or "", published_at=_dt(r["published_at"]),
            fetched_at=_dt(r["fetched_at"]), text=r["text"], llm_text=r["llm_text"] or "", raw_path=r["raw_path"] or "",
            meta=json.loads(r["meta"] or "{}"),
        )

    def get_document(self, doc_id: str) -> Document | None:
        rows = self.query("SELECT * FROM documents WHERE id=?", (doc_id,))
        return self._doc(rows[0]) if rows else None

    def documents(self, ids: list[str] | None = None) -> list[Document]:
        if ids is None:
            return [self._doc(r) for r in self.query("SELECT * FROM documents")]
        out = []
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            q = ",".join("?" * len(chunk))
            out += [self._doc(r) for r in self.query(f"SELECT * FROM documents WHERE id IN ({q})", tuple(chunk))]
        return out

    def classified_hash(self, doc_id: str) -> str | None:
        rows = self.query("SELECT classified_hash FROM documents WHERE id=?", (doc_id,))
        return rows[0]["classified_hash"] if rows else None

    def set_document_company(self, doc_id: str, company_id: str | None) -> None:
        with self.tx() as c:
            c.execute("UPDATE documents SET company_id=? WHERE id=?", (company_id, doc_id))

    # ---------- matches ----------
    def replace_matches(self, doc_id: str, matches: list[Match], classified_hash: str, run_id: str) -> None:
        with self.tx() as c:
            prev = {
                (r["signal_id"], r["quote"]): r["first_seen_run"]
                for r in c.execute("SELECT signal_id, quote, first_seen_run FROM matches WHERE document_id=?", (doc_id,))
            }
            c.execute("DELETE FROM matches WHERE document_id=?", (doc_id,))
            for m in matches:
                c.execute(
                    """INSERT INTO matches (document_id, signal_id, match_type, quote, quote_start, confidence, reason,
                       detector, verified, first_seen_run) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (m.document_id, m.signal_id, m.match_type, m.quote, m.quote_start, m.confidence, m.reason,
                     m.detector, int(m.verified), prev.get((m.signal_id, m.quote), run_id)),
                )
            c.execute("UPDATE documents SET classified_hash=? WHERE id=?", (classified_hash, doc_id))

    def replace_pattern_matches(self, matches: list[Match], run_id: str) -> None:
        with self.tx() as c:
            prev = {(r["document_id"], r["signal_id"]): r["first_seen_run"]
                    for r in c.execute("SELECT document_id, signal_id, first_seen_run FROM matches WHERE detector='pattern'")}
            c.execute("DELETE FROM matches WHERE detector='pattern'")
            for m in matches:
                c.execute(
                    """INSERT INTO matches (document_id, signal_id, match_type, quote, quote_start, confidence, reason,
                       detector, verified, first_seen_run) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (m.document_id, m.signal_id, m.match_type, m.quote, m.quote_start, m.confidence, m.reason,
                     m.detector, int(m.verified), prev.get((m.document_id, m.signal_id), run_id)),
                )

    def matches(self, doc_ids: list[str] | None = None) -> list[dict]:
        sql = "SELECT * FROM matches"
        if doc_ids is not None:
            q = ",".join("?" * len(doc_ids)) or "''"
            return [dict(r) for r in self.query(f"{sql} WHERE document_id IN ({q})", tuple(doc_ids))]
        return [dict(r) for r in self.query(sql)]

    def add_rejections(self, run_id: str, rejections: list[Rejection]) -> None:
        with self.tx() as c:
            for r in rejections:
                c.execute(
                    "INSERT INTO rejections (run_id, document_id, signal_id, quote, reason, detector) VALUES (?,?,?,?,?,?)",
                    (run_id, r.document_id, r.signal_id, r.quote, r.reason, r.detector),
                )

    def set_employer_info(self, doc_id: str, info: dict) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO employer_info (document_id, name, is_staffing_agency, real_employer, is_manufacturer)
                   VALUES (?,?,?,?,?)""",
                (doc_id, info.get("name", ""), int(bool(info.get("is_staffing_agency"))), info.get("real_employer", ""),
                 info.get("is_manufacturer", "unclear")),
            )

    def employer_info(self) -> dict[str, dict]:
        return {r["document_id"]: dict(r) for r in self.query("SELECT * FROM employer_info")}

    # ---------- companies ----------
    def upsert_company(self, co: Company) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO companies (id, name, domain, location, hq_country, naics, sic, employees,
                   is_manufacturer, icp_status, icp_flags, firmographics_source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (co.id, co.name, co.domain, co.location, co.hq_country, co.naics, co.sic, co.employees,
                 co.is_manufacturer, co.icp_status, json.dumps(co.icp_flags), co.firmographics_source),
            )

    def companies(self) -> list[Company]:
        out = []
        for r in self.query("SELECT * FROM companies"):
            d = dict(r)
            d["icp_flags"] = json.loads(d["icp_flags"] or "[]")
            out.append(Company(**d))
        return out

    def get_company(self, company_id: str) -> Company | None:
        rows = self.query("SELECT * FROM companies WHERE id=?", (company_id,))
        if not rows:
            return None
        d = dict(rows[0])
        d["icp_flags"] = json.loads(d["icp_flags"] or "[]")
        return Company(**d)

    def set_alias(self, alias: str, company_id: str, method: str, score: float) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO company_aliases (alias_normalized, company_id, method, score) VALUES (?,?,?,?)",
                (alias, company_id, method, score),
            )

    def aliases(self) -> dict[str, str]:
        return {r["alias_normalized"]: r["company_id"] for r in self.query("SELECT * FROM company_aliases")}

    # ---------- scores ----------
    def save_scores(self, run_id: str, scores: list[CompanyScore]) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM company_scores")
            for s in scores:
                c.execute(
                    """INSERT INTO company_scores (company_id, run_id, score, hot_eligible_score, tier, breakdown, persona,
                       outreach, outreach_method, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (s.company_id, run_id, s.score, s.hot_eligible_score, s.tier,
                     json.dumps([b.model_dump() for b in s.breakdown]), s.persona, s.outreach, s.outreach_method,
                     _iso(s.last_seen)),
                )

    def scores(self) -> list[CompanyScore]:
        out = []
        for r in self.query("SELECT * FROM company_scores"):
            out.append(
                CompanyScore(
                    company_id=r["company_id"], score=r["score"], hot_eligible_score=r["hot_eligible_score"], tier=r["tier"],
                    breakdown=json.loads(r["breakdown"]), persona=r["persona"] or "", outreach=r["outreach"] or "",
                    outreach_method=r["outreach_method"] or "", last_seen=_dt(r["last_seen"]),
                )
            )
        return out

    # ---------- runs ----------
    def save_run(self, stats: RunStats) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO runs (run_id, stats, started_at) VALUES (?,?,?)",
                (stats.run_id, stats.model_dump_json(), _iso(stats.started_at)),
            )

    def runs(self, limit: int = 50) -> list[RunStats]:
        return [RunStats.model_validate_json(r["stats"])
                for r in self.query("SELECT stats FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))]

    def get_run(self, run_id: str) -> RunStats | None:
        rows = self.query("SELECT stats FROM runs WHERE run_id=?", (run_id,))
        return RunStats.model_validate_json(rows[0]["stats"]) if rows else None

    def add_event(self, run_id: str, level: str, source: str, event: str, detail: str = "") -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO run_events (run_id, ts, level, source, event, detail) VALUES (?,?,?,?,?,?)",
                (run_id, datetime.now(timezone.utc).isoformat(), level, source, event, detail[:2000]),
            )

    def events(self, run_id: str) -> list[dict]:
        return [dict(r) for r in self.query("SELECT * FROM run_events WHERE run_id=? ORDER BY id", (run_id,))]
