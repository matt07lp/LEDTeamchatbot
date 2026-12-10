"""
agentcore_app.py - AgentCore Runtime entrypoint for the LED sales/rental pipeline.

Wraps the SAME pipeline used by WhatsApp and the web demo (no agent logic is
duplicated here):

    payload -> ejecutar_turno()  (Agent 1: Sales Assistant, LangChain + MCP tools)
            -> analizar_lead()   (Agent 2: Lead Analyst, only after a quotation/appointment)
            -> JSON response

Run locally (needs LLM_PROVIDER=bedrock + AWS credentials, or any other provider):
    python agentcore_app.py                  # starts the server on http://localhost:8080
    curl -X POST http://localhost:8080/invocations \
         -H "Content-Type: application/json" \
         -d '{"prompt": "Quiero rentar una pantalla LED", "session_id": "demo-1"}'

Deploy (as in Clase 9): agentcore configure -e agentcore_app.py  ->  agentcore launch

Payload:   {"prompt": "<customer text>", "session_id": "<optional customer id>"}
Response:  {"reply", "lead_id", "event", "analysis": {...} | null, "tools": [...], "usage": {tokens} | null}

Memory:  with LED_STORAGE=dynamodb the chat history of each session_id is stored in the
         led_conversations table (expires after CONVERSATION_TTL_DAYS), so it survives restarts.
Traces:  every turn writes ONE JSON log line (event "turn") with session, lead, tools, latency and
         score, and adds the same fields as attributes to the OpenTelemetry span when
         `opentelemetry-instrument` is active (AgentCore Runtime does this automatically).
         See observabilidad.md.

Not done here: the sales-team alert is returned in the response, not sent. WhatsApp sending
stays in whatsapp_webhook.py until that channel is connected.
"""
import json
import logging
import time

import whatsapp_webhook as wh
from lead_analyst import analizar_lead, construir_transcripcion
from trazas import traza_para_web
from uso import medir, resumen

logger = logging.getLogger("agentcore")


def _registrar_turno(usuario: str, resultado: dict, inicio: float) -> None:
    """One structured log line + OpenTelemetry span attributes for this turn.
    No customer text or contact data is logged: only ids, tool names and numbers."""
    analisis = resultado.get("analysis") or {}
    datos = {
        "event": "turn",
        "session_id": usuario,
        "lead_id": resultado.get("lead_id"),
        "actionable_event": resultado.get("event"),
        "tools": [t.get("tool") for t in resultado.get("tools", [])],
        "score": analisis.get("score"),
        "priority": analisis.get("priority"),
        "latency_ms": int((time.monotonic() - inicio) * 1000),
        "input_tokens": (resultado.get("usage") or {}).get("input_tokens"),
        "output_tokens": (resultado.get("usage") or {}).get("output_tokens"),
        "error": bool(resultado.get("error")),
    }
    logger.info(json.dumps(datos))
    try:  # no-op if OpenTelemetry is not installed / not active
        from opentelemetry import trace
        span = trace.get_current_span()
        for k, v in datos.items():
            if v is not None and k != "event":
                span.set_attribute(f"led.{k}", ",".join(v) if isinstance(v, list) else v)
    except Exception:
        pass


async def procesar_invocacion(payload: dict, session_id: str | None = None) -> dict:
    """Pure async function (no AgentCore import) so it can be tested without AWS."""
    inicio = time.monotonic()
    texto = str((payload or {}).get("prompt") or (payload or {}).get("message") or "").strip()
    if not texto:
        return {"error": "Missing 'prompt' in the payload."}
    usuario = str(payload.get("session_id") or session_id or "anonymous")

    with medir() as cb:
        turno = await wh.ejecutar_turno(usuario, texto)
        if turno["respuesta"] == wh.MSG_ERROR:
            logger.error("Agent turn failed for session %s", usuario)
        resultado = {
            "reply": turno["respuesta"],
            "lead_id": turno["lead_id"],
            "event": turno["evento"],
            "tools": traza_para_web(turno["nuevos"]),
            "analysis": None,
        }

        # Agent 2 (sequential step). A failure here never affects the customer's reply.
        if turno["evento"] and turno["lead_id"]:
            try:
                resultado["analysis"] = await analizar_lead(
                    turno["lead_id"], construir_transcripcion(turno["mensajes"]))
            except Exception:
                logger.exception("Lead analysis failed for %s", turno["lead_id"])
    resultado["usage"] = resumen(cb)
    _registrar_turno(usuario, {**resultado, "error": turno["respuesta"] == wh.MSG_ERROR}, inicio)
    return resultado


# ---------------------------------------------------------------------------
# AgentCore wrapper
# ---------------------------------------------------------------------------
try:
    from bedrock_agentcore.runtime import BedrockAgentCoreApp
except ImportError:  # lets the module be imported (and tested) without the SDK installed
    app = None
else:
    app = BedrockAgentCoreApp()

    @app.entrypoint
    async def invocar(payload, context=None):
        return await procesar_invocacion(payload, getattr(context, "session_id", None))


if __name__ == "__main__":
    if app is None:
        raise SystemExit("Falta el SDK. Instala:  python -m pip install bedrock-agentcore")
    app.run()
