"""
Tests for the conversation memory in DynamoDB (Conversaciones in whatsapp_webhook.py) and the
per-turn trace log of agentcore_app.py. Uses the fake DynamoDB from test_dynamo.py.

Run:  pytest test_memoria.py -v
"""
import asyncio
import json
import logging

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("langchain_core")

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

import almacen_dynamo as ad  # noqa: E402
import whatsapp_webhook as wh  # noqa: E402
from test_dynamo import FakeDB  # noqa: E402


@pytest.fixture
def mem(monkeypatch):
    monkeypatch.setenv("LED_STORAGE", "dynamodb")
    monkeypatch.delenv("CONVERSATIONS_STORE", raising=False)
    monkeypatch.setattr(ad, "_recurso", FakeDB())
    return wh.Conversaciones()


def historial():
    return [
        HumanMessage(content="Quiero rentar"),
        AIMessage(content="", tool_calls=[{"name": "evaluate_request", "args": {"intent": "rent"}, "id": "t1"}]),
        ToolMessage(content='{"lead_id": "L-1"}', name="evaluate_request", tool_call_id="t1"),
        AIMessage(content="Claro, dame las fechas"),
    ]


def test_history_roundtrip_keeps_tool_calls(mem):
    mem.set("5215500000000", historial())
    ids = [m.type for m in mem.get("5215500000000")]
    assert ids == ["human", "ai", "tool", "ai"]
    recuperado = mem.get("5215500000000")
    assert recuperado[1].tool_calls[0]["name"] == "evaluate_request"
    assert "L-1" in recuperado[2].content          # the lead_id survives between turns


def test_unknown_session_is_empty(mem):
    assert mem.get("nadie") == []


def test_sessions_are_isolated_and_stored_remotely(mem):
    mem.set("A", historial())
    assert mem.get("B") == []
    assert mem.datos == {}                          # nothing kept in the process
    item = ad._recurso.Table("led_conversations").items[("A", None)]
    assert item["ttl"] > 0                          # expires by itself


def test_second_instance_continues_the_conversation(mem):
    mem.set("A", historial())
    otra_instancia = wh.Conversaciones()            # e.g. a restarted container
    assert len(otra_instancia.get("A")) == 4


def test_borrar(mem):
    mem.set("A", historial())
    mem.borrar("A")
    assert mem.get("A") == []


def test_memory_mode_does_not_touch_dynamodb(monkeypatch):
    monkeypatch.setenv("LED_STORAGE", "dynamodb")
    monkeypatch.setenv("CONVERSATIONS_STORE", "memory")
    monkeypatch.setattr(ad, "_recurso", None)       # would crash if DynamoDB were used
    c = wh.Conversaciones()
    c.set("A", historial())
    assert len(c.get("A")) == 4


def test_save_failure_does_not_break_the_turn(mem, monkeypatch):
    def falla(*a, **k):
        raise RuntimeError("throttled")
    monkeypatch.setattr(ad, "guardar_conversacion", falla)
    mem.set("A", historial())                       # must not raise


def test_turn_log_has_ids_but_no_customer_data(monkeypatch, caplog):
    import agentcore_app as ac
    caplog.set_level(logging.INFO, logger="agentcore")
    ac._registrar_turno(
        "s1", {"lead_id": "L-1", "event": True, "tools": [{"tool": "evaluate_request"}],
               "analysis": {"score": 80, "priority": "HOT"}}, 0)
    linea = json.loads(caplog.records[-1].message)
    assert linea["event"] == "turn" and linea["session_id"] == "s1"
    assert linea["tools"] == ["evaluate_request"] and linea["priority"] == "HOT"
    assert not {"reply", "email", "phone", "name"} & set(linea)
