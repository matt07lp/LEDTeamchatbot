"""
Tests for agentcore_app.procesar_invocacion. Reuse the fake agent from test_webhook.py:
no LLM, AWS credentials, MCP server or Excel file needed.

Run:  pytest test_agentcore.py -v
"""
import asyncio

import agentcore_app as ac
import whatsapp_webhook as wh
from test_webhook import ctx, FakeAgent, FakeAgentConEvento, resultado  # noqa: F401


def run(coro):
    return asyncio.run(coro)


def test_missing_prompt_returns_error(ctx):
    assert "error" in run(ac.procesar_invocacion({}))


def test_reply_without_event_skips_analyst(ctx, monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("analyst must not run")
    monkeypatch.setattr(ac, "analizar_lead", boom)
    r = run(ac.procesar_invocacion({"prompt": "Hola"}, "s1"))
    assert r["reply"] == "Echo: Hola" and r["event"] is False and r["analysis"] is None


def test_session_id_from_payload_wins(ctx):
    _, agente = ctx
    run(ac.procesar_invocacion({"prompt": "Hola", "session_id": "A"}, "ctx-session"))
    assert "A" in wh.store.datos and "ctx-session" not in wh.store.datos


def test_memory_is_kept_per_session(ctx):
    _, agente = ctx
    run(ac.procesar_invocacion({"prompt": "uno"}, "s1"))
    run(ac.procesar_invocacion({"prompt": "dos"}, "s1"))
    run(ac.procesar_invocacion({"prompt": "otro"}, "s2"))
    assert agente.llamadas == [1, 3, 1]


def test_event_runs_analyst_and_returns_result(ctx, monkeypatch):
    _, _ = ctx
    wh.app.state.agente = FakeAgentConEvento()
    visto = {}

    async def fake(lead_id, transcripcion, llm=None):
        visto["lead_id"] = lead_id
        return {"lead_id": lead_id, "score": 80, "priority": "HOT", "should_notify": True}
    monkeypatch.setattr(ac, "analizar_lead", fake)
    r = run(ac.procesar_invocacion({"prompt": "Cotiza"}, "s1"))
    assert r["event"] and r["analysis"]["priority"] == "HOT" and visto["lead_id"] == r["lead_id"]


def test_analyst_failure_does_not_break_reply(ctx, monkeypatch):
    wh.app.state.agente = FakeAgentConEvento()

    async def fail(*a, **k):
        raise RuntimeError("bedrock throttled")
    monkeypatch.setattr(ac, "analizar_lead", fail)
    r = run(ac.procesar_invocacion({"prompt": "Cotiza"}, "s1"))
    assert r["reply"] and r["analysis"] is None
