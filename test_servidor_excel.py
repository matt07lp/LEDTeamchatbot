"""
Regression test: the MCP tools still read and write the Excel files (default storage).

Run:  pytest test_servidor_excel.py -v
"""
from datetime import timedelta

import pytest
from openpyxl import load_workbook


@pytest.fixture
def srv(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.delenv("LED_STORAGE", raising=False)
    import servidor_led as s
    monkeypatch.setattr(s, "DATA_DIR", tmp_path)
    monkeypatch.setattr(s, "LEADS_FILE", tmp_path / "leads.xlsx")
    monkeypatch.setattr(s, "PRICING_FILE", tmp_path / "pricing.xlsx")
    return s


def test_rental_quote_is_written_to_excel(srv):
    from zona import hoy
    lid = srv.evaluate_request(intent="rent", confidence=0.95, summary="renta")["lead_id"]
    d = (hoy() + timedelta(days=3)).isoformat()
    q = srv.handle_rental_request(
        lead_id=lid, start_date=d, end_date=d, location="Mexico City", screen_type="outdoor",
        width_m=4, height_m=3, name="Ana", email="a@x.com", phone="55", company="Acme")
    assert q["status"] == "quotation_created" and q["total"] == 730.8
    wb = load_workbook(srv.LEADS_FILE)
    assert wb["Quotations"].max_row == 2
    estado = {c.value: row for row in wb["Leads"].iter_rows(min_row=2) for c in row[:1]}
    assert [c.value for c in estado[lid]][9] == "rental_quoted"


def test_unsupported_has_support_contact(srv):
    r = srv.evaluate_request(intent="other", confidence=1, summary="reparacion")
    assert r["status"] == "unsupported" and r["support_contact"]["phone"]
