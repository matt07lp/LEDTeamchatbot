"""
web_lambda.py - Public web front end of the LED assistant, as ONE AWS Lambda (Function URL).

  GET  /                     the demo page (demo.html, bundled in the zip)
  POST /api/chat             {session_id, message} -> calls the deployed agent (AgentCore Runtime)
  GET  /api/score/{session}  lead analysis of that conversation: none | ready | failed
  POST /api/reset            {session_id} -> forgets the conversation

The page and the API share one origin, so no CORS is needed and the browser never holds AWS
credentials: only this Lambda's IAM role can call the Runtime. Same API as demo_server.py, so
demo.html works unchanged.

Safeguards for a public URL: message length cap, session id format check, a global requests-per-hour
cap (WEB_MAX_PER_HOUR, counted in DynamoDB) and a low reserved concurrency set by desplegar_web.py.
"""
import base64
import json
import logging
import os
import re
import time
from pathlib import Path

import almacen_dynamo as ad

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
HTML = Path(__file__).with_name("demo.html")
MAX_CHARS = 2000
_cliente = None


def _runtime():
    global _cliente
    if _cliente is None:
        import boto3
        _cliente = boto3.client("bedrock-agentcore", region_name=os.getenv("AWS_REGION", "us-east-2"))
    return _cliente


def _resp(status: int, cuerpo, tipo="application/json") -> dict:
    if not isinstance(cuerpo, (str, bytes)):
        cuerpo = json.dumps(cuerpo, ensure_ascii=False, default=str)
    return {"statusCode": status, "body": cuerpo if isinstance(cuerpo, str) else cuerpo.decode(),
            "headers": {"Content-Type": tipo + ("; charset=utf-8" if "text" in tipo or "json" in tipo else ""),
                        "Cache-Control": "no-store"}}


def _error(status: int, detalle: str) -> dict:
    return _resp(status, {"detail": detalle})


def _json(event) -> dict:
    cuerpo = event.get("body") or ""
    if event.get("isBase64Encoded"):
        cuerpo = base64.b64decode(cuerpo).decode()
    datos = json.loads(cuerpo or "{}")
    if not isinstance(datos, dict):
        raise ValueError("body must be a JSON object")
    return datos


def _sesion_runtime(sid: str) -> str:
    """Runtime session ids must have at least 33 characters; padding keeps the mapping 1:1."""
    return ("web-" + sid).ljust(33, "-")


# --- small per-conversation state (sid -> lead), kept in DynamoDB so any Lambda instance sees it ---
def _meta(sid: str) -> dict:
    try:
        crudo = ad.obtener_conversacion(f"webmeta#{sid}")
        return json.loads(crudo) if crudo else {}
    except Exception:
        logger.exception("Could not read session metadata")
        return {}


def _guardar_meta(sid: str, meta: dict) -> None:
    try:
        ad.guardar_conversacion(f"webmeta#{sid}", json.dumps(meta), dias=1)
    except Exception:
        logger.exception("Could not save session metadata")


def _resultado(lead_id: str) -> dict | None:
    """Same shape as lead_analyst.leer_resultado (what the page renders)."""
    fila = ad.obtener_score(lead_id)
    if not fila:
        return None
    try:
        fila["breakdown"] = json.loads(fila.pop("breakdown_json", None) or "{}")
    except ValueError:
        fila["breakdown"] = {}
    fila["reasons"] = [r for r in str(fila.get("reasons") or "").split(" | ") if r]
    fila["llm_ok"] = fila.get("llm_ok") == "yes"
    return fila


def _limite_excedido() -> bool:
    maximo = int(os.getenv("WEB_MAX_PER_HOUR", "300"))
    clave = "ratelimit#" + time.strftime("%Y%m%d%H", time.gmtime())
    try:
        return ad.contar_uso(clave) > maximo
    except Exception:
        logger.exception("Rate counter failed; allowing the request")
        return False


# ------------------------------------------------------------------------------ routes
def _chat(event) -> dict:
    try:
        datos = _json(event)
    except ValueError:
        return _error(400, "Invalid JSON")
    sid, texto = str(datos.get("session_id", "")), str(datos.get("message", "")).strip()
    if not SESSION_RE.match(sid):
        return _error(400, "Invalid session_id")
    if not texto or len(texto) > MAX_CHARS:
        return _error(400, "Message must have 1-2000 characters")
    if _limite_excedido():
        return _error(429, "Too many requests, try again later")
    try:
        r = _runtime().invoke_agent_runtime(
            agentRuntimeArn=os.environ["RUNTIME_ARN"], runtimeSessionId=_sesion_runtime(sid),
            payload=json.dumps({"prompt": texto, "session_id": f"web:{sid}"}).encode())
        agente = json.loads(r["response"].read().decode())
    except Exception:
        logger.exception("Runtime call failed")
        return _error(502, "The assistant is not available right now")
    if not isinstance(agente, dict) or "reply" not in agente:
        logger.error("Unexpected agent response: %s", str(agente)[:300])
        return _error(502, "The assistant is not available right now")

    meta = _meta(sid)
    if agente.get("lead_id"):
        meta["lead_id"] = agente["lead_id"]
    pendiente = bool(agente.get("event") and agente.get("lead_id"))
    if pendiente:
        meta["intentado"] = True
    if meta:
        _guardar_meta(sid, meta)
    return _resp(200, {"reply": agente["reply"], "lead_id": meta.get("lead_id"),
                       "analysis_pending": pendiente, "trace": agente.get("tools", [])})


def _score(sid: str) -> dict:
    if not SESSION_RE.match(sid):
        return _error(400, "Invalid session_id")
    meta = _meta(sid)
    if not meta.get("lead_id"):
        return _resp(200, {"status": "none"})
    try:
        resultado = _resultado(meta["lead_id"])
    except Exception:
        logger.exception("Could not read the score")
        resultado = None
    if resultado:
        return _resp(200, {"status": "ready", "result": resultado})
    return _resp(200, {"status": "failed" if meta.get("intentado") else "none"})


def _reset(event) -> dict:
    try:
        sid = str(_json(event).get("session_id", ""))
    except ValueError:
        return _error(400, "Invalid JSON")
    if not SESSION_RE.match(sid):
        return _error(400, "Invalid session_id")
    for clave in (f"web:{sid}", f"webmeta#{sid}"):
        try:
            ad.borrar_conversacion(clave)
        except Exception:
            logger.exception("Could not delete %s", clave)
    return _resp(200, {"status": "ok"})


def handler(event, context=None):
    http = (event.get("requestContext") or {}).get("http") or {}
    metodo, ruta = http.get("method", "GET"), event.get("rawPath", "/")
    if metodo == "GET" and ruta == "/":
        return _resp(200, HTML.read_text(encoding="utf-8"), "text/html")
    if metodo == "POST" and ruta == "/api/chat":
        return _chat(event)
    if metodo == "GET" and ruta.startswith("/api/score/"):
        return _score(ruta.removeprefix("/api/score/"))
    if metodo == "POST" and ruta == "/api/reset":
        return _reset(event)
    return _error(404, "Not found")
