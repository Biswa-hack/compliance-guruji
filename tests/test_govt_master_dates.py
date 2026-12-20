"""Tests for 2026-27 Indian Govt Compliance Master and 3-date tracking (Mgmt, Statutory, Extended)."""

from __future__ import annotations

from datetime import date

from app.database import SessionLocal
from app.models import Compliance
from app.services.due_dates import generate_schedule_occurrences
from sqlalchemy import select


def _login(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_govt_compliance_master_has_all_three_date_types(client):
    sa_hdr = _login(client, "superadmin@complianceflow.io")
    rows = client.get("/api/super-admin/system-compliances", headers=sa_hdr).json()
    assert len(rows) >= 24

    by_code = {r["compliance_code"]: r for r in rows}

    # Check MCA Circular No. 05/2026 extensions (original statutory preserved + extended populated)
    aoc4 = by_code["ROC-AOC4"]
    assert aoc4["statutory_due_date"] == "2026-10-30"
    assert aoc4["extended_due_date"] == "2026-12-31"
    assert aoc4["management_due_date"] <= aoc4["extended_due_date"]
    assert "05/2026" in (aoc4["extension_circular_ref"] or "")

    mgt7 = by_code["ROC-MGT7"]
    assert mgt7["statutory_due_date"] == "2026-11-29"
    assert mgt7["extended_due_date"] == "2027-01-31"
    assert mgt7["management_due_date"] <= mgt7["extended_due_date"]

    # Check CBDT Circular No. 07/2026 extensions
    tax_audit = by_code["TAX-AUDIT-44AB"]
    assert tax_audit["statutory_due_date"] == "2026-09-30"
    assert tax_audit["extended_due_date"] == "2026-10-21"

    itr_audit = by_code["ITR-AUDIT"]
    assert itr_audit["statutory_due_date"] == "2026-10-31"
    assert itr_audit["extended_due_date"] == "2026-11-21"

    # Check non-extended standard item
    gstr3b = by_code["GST-GSTR3B"]
    assert gstr3b["extended_due_date"] is None
    assert gstr3b["management_due_date"] <= gstr3b["statutory_due_date"]

    # Check DIR-3 KYC 3-year cycle
    dir3 = by_code["ROC-DIR3KYC"]
    assert dir3["statutory_due_date"] == "2028-06-30"

    # Check sync endpoint works idempotently
    sync_res = client.post("/api/super-admin/system-compliances/sync-govt", headers=sa_hdr)
    assert sync_res.status_code == 200
    assert sync_res.json()["total_system_compliances"] == len(rows)


def test_tds_challan_march_rule_and_advance_tax_schedule(client):
    with SessionLocal() as db:
        tds = db.scalar(select(Compliance).where(Compliance.compliance_code == "TDS-CHALLAN"))
        adv = db.scalar(select(Compliance).where(Compliance.compliance_code == "ADV-TAX"))
        assert tds is not None and adv is not None

        tds_sched = generate_schedule_occurrences(tds, date(2027, 2, 1), 3, 3)
        tds_by_lbl = {lbl: stat for lbl, stat, _mgmt in tds_sched}
        assert tds_by_lbl["Feb-2027"] == date(2027, 3, 7)
        assert tds_by_lbl["Mar-2027"] == date(2027, 4, 30)

        adv_sched = generate_schedule_occurrences(adv, date(2026, 4, 1), 12, 5)
        adv_dates = {stat for _lbl, stat, _mgmt in adv_sched}
        assert date(2026, 6, 15) in adv_dates
        assert date(2026, 9, 15) in adv_dates
        assert date(2026, 12, 15) in adv_dates
        assert date(2027, 3, 15) in adv_dates
