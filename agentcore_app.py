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
Response:  {"reply", "lead_id", "event", "analysis": {...} | null, "tools": [...]}

Known limits of this step (solved in later steps):
  - Conversation memory is in-process (one Runtime session = one microVM). Step 5 moves it
    to AgentCore Memory / DynamoDB.
  - The MCP tools still start as a local subprocess and write Excel files inside the
    container (ephemeral). Steps 3-4 move data to DynamoDB and the tools to Lambda/Gateway.
  - The sales-team alert is returned in the response, not sent. WhatsApp sending stays
    in whatsapp_webhook.py until that channel is connected.
"""
import logging

import whatsapp_webhook as wh
from lead_analyst import analizar_lead, construir_transcripcion
from trazas import traza_para_web

logger = logging.getLogger("agentcore")


async def procesar_invocacion(payload: dict, session_id: str | None = None) -> dict:
    """Pure async function (no AgentCore import) so it can be tested without AWS."""
    texto = str((payload or {}).get("prompt") or (payload or {}).get("message") or "").strip()
    if not texto:
        return {"error": "Missing 'prompt' in the payload."}
    usuario = str(payload.get("session_id") or session_id or "anonymous")

    turno = await wh.ejecutar_turno(usuario, texto)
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
