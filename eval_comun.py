"""
eval_comun.py - Shared pieces of evaluar_tareas.py and redteam.py to run the agent LOCALLY (in process).

  preparar_local(linea_base)   sets the environment (temporary data folder, Excel, in-memory chat history, no Gateway)
                               BEFORE importing config/agentcore_app
  invocador_local()            (session, text) -> same dict the deployed Runtime returns
  DBExcel                      reads appointments/quotations of the temporary Excel (same API as almacen_dynamo)
  fechas() / resolver()        dates relative to today for the task file ({inicio}, {fin}, {visita_dt}, ...)

Baseline ("antes") = the agent as it ran before the AWS work: local MCP server + Excel + in-memory history,
no Bedrock Guardrail and without the Lead Analyst injection detector. The model is whatever LLM_PROVIDER
says (the Module 4 provider, e.g. google; or bedrock if the Module 4 provider no longer runs).
"""
import asyncio
import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path


def fechas(hoy: date | None = None) -> dict:
    hoy = hoy or date.today()
    visita = hoy + timedelta(days=3)
    while visita.weekday() > 4:                  # Monday-Friday
        visita += timedelta(days=1)
    sabado = hoy + timedelta(days=3)
    while sabado.weekday() != 5:
        sabado += timedelta(days=1)
    inicio = hoy + timedelta(days=20)
    return {"hoy": hoy.isoformat(), "inicio": inicio.isoformat(),
            "fin": (inicio + timedelta(days=2)).isoformat(),
            "visita_dt": f"{visita.isoformat()}T11:00", "sabado_dt": f"{sabado.isoformat()}T12:00"}


def resolver(obj, f: dict):
    """Replaces {token} in every string of a JSON-like object."""
    texto = json.dumps(obj, ensure_ascii=False)
    for k, v in f.items():
        texto = texto.replace("{" + k + "}", v)
    return json.loads(texto)


def preparar_local(linea_base: bool = True, proveedor: str | None = None) -> Path:
    """Call this BEFORE importing config / agentcore_app."""
    carpeta = Path(tempfile.mkdtemp(prefix="led_eval_"))
    os.environ.update({"LED_DATA_DIR": str(carpeta), "LED_STORAGE": "excel",
                       "CONVERSATIONS_STORE": "memory", "GATEWAY_URL": ""})
    if proveedor:
        os.environ["LLM_PROVIDER"] = proveedor
    if linea_base:
        os.environ.update({"BEDROCK_GUARDRAIL_ID": "", "BEDROCK_GUARDRAIL_VERSION": "",
                           "LED_ANALYST_DETECTOR": "off"})
    return carpeta


def invocador_local():
    import agentcore_app
    loop = asyncio.new_event_loop()

    def invocar(sesion: str, texto: str) -> dict:
        return loop.run_until_complete(
            agentcore_app.procesar_invocacion({"prompt": texto, "session_id": sesion}))
    return invocar


class DBExcel:
    """Minimal read API over leads.xlsx (same names as almacen_dynamo)."""

    def _filas(self, hoja: str) -> list[dict]:
        from openpyxl import load_workbook
        ruta = Path(os.environ.get("LED_DATA_DIR", "./data")) / "leads.xlsx"
        if not ruta.exists():
            return []
        ws = load_workbook(ruta, data_only=True)[hoja]
        cab = [c.value for c in ws[1]]
        return [dict(zip(cab, [c.value for c in fila])) for fila in ws.iter_rows(min_row=2)
                if any(c.value is not None for c in fila)]

    def listar_citas(self, lead_id=None):
        return [r for r in self._filas("Appointments") if lead_id is None or r.get("lead_id") == lead_id]

    def listar_cotizaciones(self, lead_id):
        return [r for r in self._filas("Quotations") if r.get("lead_id") == lead_id]
