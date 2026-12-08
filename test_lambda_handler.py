"""
Tests for lambda_handler.py and tool_schema.json (AgentCore Gateway target). They use the fake
DynamoDB from test_dynamo.py: no AWS account needed.

Run:  pytest test_lambda_handler.py -v
"""
import inspect
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_dynamo import db  # noqa: F401  (fixture: fake DynamoDB + loaded prices)

ESQUEMA = json.loads((Path(__file__).parent / "tool_schema.json").read_text())


def ctx(nombre):
    return SimpleNamespace(client_context=SimpleNamespace(
        custom={"bedrockAgentCoreToolName": nombre}))


@pytest.fixture
def lam(db):
    import lambda_handler
    return lambda_handler


def test_schema_matches_function_signatures(lam):
    """The schema the Gateway shows the LLM must match what the functions accept."""
    assert {t["name"] for t in ESQUEMA} == set(lam.TOOLS)
    for t in ESQUEMA:
        params = inspect.signature(lam.TOOLS[t["name"]]).parameters
        requeridos = [n for n, p in params.items() if p.default is inspect.Parameter.empty]
        esquema = t["inputSchema"]
        assert set(esquema["properties"]) == set(params), t["name"]
        assert sorted(esquema["required"]) == sorted(requeridos), t["name"]


@pytest.mark.parametrize("prefijo", ["led___", "led__", "mi-target___", ""])
def test_tool_name_with_or_without_target_prefix(lam, prefijo):
    r = lam.lambda_handler({"intent": "other", "confidence": 1, "summary": "reparacion"},
                           ctx(prefijo + "evaluate_request"))
    assert r["status"] == "unsupported" and r["support_contact"]["phone"]


def test_full_rental_through_the_handler(lam):
    from zona import hoy
    lid = lam.lambda_handler({"intent": "rent", "confidence": 0.95, "summary": "renta"},
                             ctx("led___evaluate_request"))["lead_id"]
    d = (hoy() + timedelta(days=4)).isoformat()
    r = lam.lambda_handler(
        {"lead_id": lid, "start_date": d, "end_date": d, "location": "Mexico City",
         "screen_type": "outdoor", "width_m": 4, "height_m": 3, "name": "Ana",
         "email": "a@x.com", "phone": "55", "company": "Acme", "quantity": 1},
        ctx("led___handle_rental_request"))
    assert r["status"] == "quotation_created" and r["total"] == 730.8
    json.dumps(r)   # the response must be JSON-serializable for the Gateway


def test_unknown_tool_and_missing_context(lam):
    assert "error" in lam.lambda_handler({}, ctx("led___drop_tables"))
    assert "error" in lam.lambda_handler({}, SimpleNamespace(client_context=None))


def test_unexpected_arguments_are_ignored(lam):
    r = lam.lambda_handler({"intent": "other", "confidence": 1, "summary": "x", "evil": "1"},
                           ctx("led___evaluate_request"))
    assert r["status"] == "unsupported"
