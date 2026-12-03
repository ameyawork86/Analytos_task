from datetime import datetime, timezone

from app.config import IcpConfig, load_settings
from app.models import Company, Document, EmployerInfo
from app.resolve.icp import evaluate_icp
from app.resolve.normalize import core_name, normalize_name
from app.resolve.resolver import Resolver
from app.store.db import Store


def test_normalize_handles_suffixes_and_abbreviations():
    assert normalize_name("ACME Mfg. Inc.") == normalize_name("Acme Manufacturing") == "acme manufacturing"
    assert normalize_name("Rocket Lab Corp") == "rocket lab"
    assert core_name(normalize_name("Acme Manufacturing Co")) == "acme"


def _doc(**kw) -> Document:
    base = dict(id="x:1", source="jsearch", source_type="job_posting", url="u", title="Material Planner",
                company_raw="", fetched_at=datetime.now(timezone.utc), text="Material Planner")
    base.update(kw)
    return Document(**base)


def test_resolver_merges_name_variants(tmp_path):
    r = Resolver(load_settings(), Store(tmp_path / "t.db"))
    a, _ = r.resolve(_doc(id="x:1", company_raw="ACME Mfg. Inc."))
    b, _ = r.resolve(_doc(id="x:2", company_raw="Acme Manufacturing"))
    c, _ = r.resolve(_doc(id="x:3", company_raw="Acme Manufacturing Company, LLC"))
    assert a == b == c


def test_resolver_uses_override_aliases(tmp_path):
    r = Resolver(load_settings(), Store(tmp_path / "t.db"))
    cid, method = r.resolve(_doc(source="edgar", source_type="filing", company_raw="ROCKET LAB CORP"))
    assert cid == "rocketlab"


def test_staffing_agency_resolved_to_named_employer_or_dropped(tmp_path):
    r = Resolver(load_settings(), Store(tmp_path / "t.db"))
    cid, method = r.resolve(_doc(company_raw="Aerotek"), EmployerInfo(is_staffing_agency=True, real_employer="Velo3D"))
    assert cid == "velo3d" and "staffing" in method
    cid, method = r.resolve(_doc(company_raw="Aerotek", text="Our client, a leading manufacturer, needs a planner."))
    assert cid is None and "staffing" in method


def test_icp_statuses():
    cfg = IcpConfig(**load_settings().icp.model_dump())
    ok = evaluate_icp(Company(id="a", name="A", naics="332710", hq_country="US", employees=400), cfg)
    assert ok.icp_status == "icp"
    big = evaluate_icp(Company(id="b", name="B", naics="336111", hq_country="US", employees=90000), cfg)
    assert big.icp_status == "not_icp"
    unknown = evaluate_icp(Company(id="c", name="C", is_manufacturer="yes"), cfg, {"US"})
    assert unknown.icp_status == "unverified" and any("headcount unknown" in f for f in unknown.icp_flags)
    foreign = evaluate_icp(Company(id="d", name="D", naics="334519", hq_country="FI", employees=1000), cfg)
    assert foreign.icp_status == "not_icp"
