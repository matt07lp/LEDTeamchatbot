"""
Tests for web_lambda.py (public front end). Fake DynamoDB (test_dynamo.py) and a fake AgentCore
Runtime client: no AWS needed.   Run:  pytest test_web_lambda.py -v
"""
import base64
import json
import time

import pytest

import almacen_dynamo as ad
import web_lambda as wl
from test_dynamo import FakeDB

SID = "abcdefgh12345678"


class FakeBody:
    def __init__(self, datos): self._d = datos
    def read(self): return json.dumps(self._d).encode()


class FakeRuntime:
    def __init__(self, respuesta=None, error=None):
        self.llamadas, self.respuesta, self.error = [], respuesta, error

    def invoke_agent_runtime(self, **kw):
        self.llamadas.append(kw)
        if self.error:
            raise self.error
        return {"response": FakeBody(self.respuesta)}


def evento(metodo, ruta, cuerpo=None, b64=False):
    body = json.dumps(cuerpo) if cuerpo is not None else None
    if b64 and body:
        body = base64.b64encode(body.encode()).decode()
    return {"requestContext": {"http": {"method": metodo}}, "rawPath": ruta,
            "body": body, "isBase64Encoded": b64}


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(ad, "_recurso", FakeDB())
    monkeypatch.setenv("RUNTIME_ARN", "arn:aws:bedrock-agentcore:us-east-2:1:runtime/led_agent-X")
    rt = FakeRuntime({"reply": "Hola", "lead_id": "L-AAAA1111", "event": False, "tools": [{"tool": "evaluate_request", "args": {}, "result": {}}], "analysis": None})
    monkeypatch.setattr(wl, "_cliente", rt)
    return rt


def cuerpo(r):
    return json.loads(r["body"])


def test_serves_the_page(web):
    r = wl.handler(evento("GET", "/"))
    assert r["statusCode"] == 200 and "text/html" in r["headers"]["Content-Type"] and "<html" in r["body"].lower()


def test_chat_calls_runtime_with_padded_session_and_maps_response(web):
    r = wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))
    d = cuerpo(r)
    assert r["statusCode"] == 200 and d["reply"] == "Hola" and d["lead_id"] == "L-AAAA1111"
    assert d["analysis_pending"] is False and d["trace"][0]["tool"] == "evaluate_request"
    llamada = web.llamadas[0]
    assert len(llamada["runtimeSessionId"]) >= 33
    assert json.loads(llamada["payload"]) == {"prompt": "Hola", "session_id": f"web:{SID}"}


def test_base64_body_is_accepted(web):
    r = wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}, b64=True))
    assert r["statusCode"] == 200


@pytest.mark.parametrize("cuerpo_", [{"session_id": "x", "message": "hi"}, {"session_id": SID, "message": "  "},
                                      {"session_id": SID, "message": "a" * 2001}, {"message": "hi"}])
def test_chat_validation(web, cuerpo_):
    assert wl.handler(evento("POST", "/api/chat", cuerpo_))["statusCode"] == 400
    assert web.llamadas == []


def test_bad_json_is_400(web):
    e = evento("POST", "/api/chat"); e["body"] = "{not json"
    assert wl.handler(e)["statusCode"] == 400


def test_runtime_failure_is_502_without_details(web, monkeypatch):
    monkeypatch.setattr(wl, "_cliente", FakeRuntime(error=RuntimeError("secret internal detail")))
    r = wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))
    assert r["statusCode"] == 502 and "secret" not in r["body"]


def test_error_reply_from_agent_is_502(web, monkeypatch):
    monkeypatch.setattr(wl, "_cliente", FakeRuntime({"error": "Missing prompt"}))
    assert wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))["statusCode"] == 502


def test_score_flow_after_a_quotation(web, monkeypatch):
    monkeypatch.setattr(wl, "_cliente", FakeRuntime({"reply": "Cotización lista", "lead_id": "L-BBBB2222", "event": True, "tools": [], "analysis": {"score": 80}}))
    assert cuerpo(wl.handler(evento("GET", f"/api/score/{SID}")))["status"] == "none"
    d = cuerpo(wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "cotiza"})))
    assert d["analysis_pending"] is True
    # Agent 2 already saved the score (synchronously, inside the Runtime call)
    ad.guardar_score({"lead_id": "L-BBBB2222", "score": 80, "priority": "HOT", "reasons": "a | b",
                      "breakdown_json": json.dumps({"urgency": 25}), "llm_ok": "yes", "notified": "no"})
    s = cuerpo(wl.handler(evento("GET", f"/api/score/{SID}")))
    assert s["status"] == "ready" and s["result"]["priority"] == "HOT"
    assert s["result"]["reasons"] == ["a", "b"] and s["result"]["breakdown"] == {"urgency": 25} and s["result"]["llm_ok"] is True


def test_score_failed_when_analysis_missing(web, monkeypatch):
    monkeypatch.setattr(wl, "_cliente", FakeRuntime({"reply": "ok", "lead_id": "L-CCCC3333", "event": True, "tools": [], "analysis": None}))
    wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "cotiza"}))
    assert cuerpo(wl.handler(evento("GET", f"/api/score/{SID}")))["status"] == "failed"


def test_lead_id_is_remembered_across_turns(web, monkeypatch):
    wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))
    monkeypatch.setattr(wl, "_cliente", FakeRuntime({"reply": "ok", "lead_id": None, "event": False, "tools": []}))
    d = cuerpo(wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "otra"})))
    assert d["lead_id"] == "L-AAAA1111"


def test_reset_forgets_conversation_and_lead(web):
    wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))
    ad.guardar_conversacion(f"web:{SID}", "[]")
    assert wl.handler(evento("POST", "/api/reset", {"session_id": SID}))["statusCode"] == 200
    assert ad.obtener_conversacion(f"web:{SID}") is None
    assert cuerpo(wl.handler(evento("GET", f"/api/score/{SID}")))["status"] == "none"


def test_hourly_cap_returns_429_and_skips_runtime(web, monkeypatch):
    monkeypatch.setenv("WEB_MAX_PER_HOUR", "2")
    codigos = [wl.handler(evento("POST", "/api/chat", {"session_id": SID, "message": "Hola"}))["statusCode"] for _ in range(3)]
    assert codigos == [200, 200, 429] and len(web.llamadas) == 2


def test_unknown_route_404(web):
    assert wl.handler(evento("GET", "/admin"))["statusCode"] == 404
    assert wl.handler(evento("DELETE", "/api/chat"))["statusCode"] == 404


def test_score_shape_matches_the_local_demo(web, monkeypatch):
    """The page reads the same fields from the local demo (lead_analyst.leer_resultado) and from here."""
    import lead_analyst as la
    fila = {"lead_id": "L-DDDD4444", "score": 40, "priority": "WARM", "reasons": "x | y",
            "breakdown_json": json.dumps({"budget": 10}), "llm_ok": "no", "notified": "no"}
    ad.guardar_score(dict(fila))
    monkeypatch.setenv("LED_STORAGE", "dynamodb")
    assert wl._resultado("L-DDDD4444") == la.leer_resultado("L-DDDD4444")
