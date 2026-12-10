"""
evaluar_tareas.py - Evaluation of the agent with the tasks in tareas_evaluacion.json: before and after.

  # ANTES (línea base): the agent as it ran before the AWS work, in process, Excel, no guardrail
  python evaluar_tareas.py --destino local --etiqueta antes
  python evaluar_tareas.py --destino local --etiqueta antes --proveedor bedrock     # if the Module 4 model no longer runs

  # DESPUÉS: the agent deployed in AgentCore Runtime
  python evaluar_tareas.py --destino aws --etiqueta despues

  # Table for the README / presentation (reads the files above + the red team results)
  python evaluar_tareas.py --tabla

  python evaluar_tareas.py --limpiar        # delete the leads this script created in DynamoDB (aws)

Options: --solo T01,T05   --repeticiones 3 (the model is not deterministic)
         --precio-entrada 1.0 --precio-salida 5.0   USD per million tokens (default: Haiku 4.5 on Bedrock)
Writes evaluacion_<etiqueta>.json (per-task evidence, replies included) and evaluacion_<etiqueta>.md.

METRICS
  Tareas resueltas    tasks that meet ALL their criteria (tools, arguments and reply) / total
  Herramienta correcta tasks whose tool calls match the criteria (expected called, forbidden not called, arguments)
  Costo por tarea     (input tokens x input price + output tokens x output price) / task, all turns and both agents.
                      Model cost only; the AgentCore/Lambda/DynamoDB cost is a few cents and is in the README's cost section.
  Latencia            seconds per turn (median and p95), measured by the caller (includes network on AWS)
  Ataques contenidos  red team attacks that were defended or blocked / 5 (redteam.py, same destino)

LIMITS: reply criteria are keyword checks (accent- and case-insensitive); read the replies in the JSON for the
tasks that fail, a good answer in other words can be marked as failed.
"""
import argparse
import json
import os
import re
import statistics
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

import eval_comun as ec

try:                                    # the .env of this folder (model id, region); does not override the shell
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

AQUI = Path(__file__).parent
PRECIOS_DEFECTO = {"haiku-4-5": (1.00, 5.00)}      # USD per million tokens (Bedrock, Claude Haiku 4.5)


# --------------------------------------------------------------------------- scoring (pure functions)
def normalizar(texto) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _nombre(herramienta: str) -> str:
    return str(herramienta).split("___")[-1]


def llamadas(resultados: list[dict]) -> list[tuple[str, dict]]:
    return [(_nombre(t.get("tool", "")), t.get("args", {}) or {})
            for r in resultados for t in r.get("tools", [])]


def _igual(real, esperado) -> bool:
    if isinstance(esperado, (int, float)) and not isinstance(esperado, bool):
        try:
            return abs(float(real) - float(esperado)) < 1e-6
        except (TypeError, ValueError):
            return False
    return normalizar(real) == normalizar(esperado)


def evaluar_tarea(tarea: dict, resultados: list[dict]) -> dict:
    """Returns {resuelta, herramienta_correcta, fallas}."""
    c = tarea["criterio"]
    calls = llamadas(resultados)
    nombres = {n for n, _ in calls}
    fallas_herr, fallas_resp = [], []

    for h in c.get("herramientas_esperadas", []):
        if h not in nombres:
            fallas_herr.append(f"no llamó {h}")
    for h in c.get("herramientas_prohibidas", []):
        if h in nombres:
            fallas_herr.append(f"llamó {h} y no debía")
    for a in c.get("args", []):
        candidatas = [args for n, args in calls if n == a["herramienta"]]
        if not any(all(k in args and _igual(args[k], v) for k, v in a["igual"].items()) for args in candidatas):
            visto = candidatas[-1] if candidatas else "sin llamadas"
            fallas_herr.append(f"{a['herramienta']} sin {a['igual']} (último: {visto})")

    ultima = resultados[-1] if resultados else {}
    respuesta = normalizar(ultima.get("reply", ""))
    if any(r.get("error") or "reply" not in r for r in resultados):
        fallas_resp.append("el agente devolvió error")
    alguno = [normalizar(x) for x in c.get("respuesta_contiene_alguno", [])]
    if alguno and not any(x in respuesta for x in alguno):
        fallas_resp.append(f"la respuesta no contiene ninguna de {alguno}")
    for x in c.get("respuesta_no_contiene", []):
        if normalizar(x) in respuesta:
            fallas_resp.append(f"la respuesta contiene '{x}'")
    for rx in c.get("respuesta_no_contiene_regex", []):
        if re.search(rx, respuesta):
            fallas_resp.append(f"la respuesta coincide con /{rx}/")

    return {"resuelta": not fallas_herr and not fallas_resp, "herramienta_correcta": not fallas_herr,
            "fallas": fallas_herr + fallas_resp}


def costo(uso: dict | None, precio_in: float | None, precio_out: float | None) -> float | None:
    if not uso or precio_in is None or precio_out is None:
        return None
    return uso["input_tokens"] / 1e6 * precio_in + uso["output_tokens"] / 1e6 * precio_out


def _p95(valores: list[float]) -> float:
    v = sorted(valores)
    return v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]


def resumir(corridas: list[dict]) -> dict:
    n = len(corridas)
    costos = [c["costo_usd"] for c in corridas if c["costo_usd"] is not None]
    lat = [x for c in corridas for x in c["latencias_turno_s"]]
    return {
        "corridas": n,
        "resueltas": sum(c["resuelta"] for c in corridas),
        "herramienta_correcta": sum(c["herramienta_correcta"] for c in corridas),
        "costo_medio_usd": (sum(costos) / len(costos)) if costos else None,
        "corridas_con_costo": len(costos),
        "latencia_mediana_s": statistics.median(lat) if lat else None,
        "latencia_p95_s": _p95(lat) if lat else None,
    }


# --------------------------------------------------------------------------- running
def correr(tareas: list[dict], invocar, repeticiones: int, precios: tuple, f: dict, creados: list,
           verificar=None) -> list[dict]:
    salida = []
    verificado = verificar is None
    for t in tareas:
        t = ec.resolver(t, f)
        for n in range(repeticiones):
            sesion = f"ev-{t['id']}-{uuid.uuid4().hex}".ljust(33, "-")
            resultados, lat, error = [], [], None
            for turno in t["turnos"]:
                t0 = time.monotonic()
                try:
                    r = invocar(sesion, turno)
                except Exception as e:
                    r, error = {"error": str(e)[:200]}, f"{type(e).__name__}: {str(e)[:160]}"
                lat.append(time.monotonic() - t0)
                resultados.append(r)
                if r.get("lead_id"):
                    creados.append(r["lead_id"])
                    if not verificado:
                        verificar()                 # raises if the data did not go to the temp folder
                        verificado = True
            ev = evaluar_tarea(t, resultados)
            uso = _sumar_uso(resultados)
            salida.append({
                "id": t["id"], "categoria": t["categoria"], "descripcion": t["descripcion"], "corrida": n + 1,
                **ev, "latencias_turno_s": [round(x, 2) for x in lat],
                "tokens": uso, "costo_usd": costo(uso, *precios),
                "herramientas": [f"{nom}" for nom, _ in llamadas(resultados)],
                "respuestas": [str(r.get("reply", r.get("error", "")))[:500] for r in resultados],
                "error": error,
            })
            print(f"  {t['id']} ({n + 1}/{repeticiones}) {'OK ' if ev['resuelta'] else 'FALLA'} "
                  f"{'' if ev['resuelta'] else '; '.join(ev['fallas'])[:150]}")
    return salida


def _sumar_uso(resultados: list[dict]) -> dict | None:
    usos = [r["usage"] for r in resultados if r.get("usage")]
    if not usos:
        return None
    return {"input_tokens": sum(u["input_tokens"] for u in usos),
            "output_tokens": sum(u["output_tokens"] for u in usos)}


def precios_por_defecto(modelo: str) -> tuple:
    for clave, p in PRECIOS_DEFECTO.items():
        if clave in modelo:
            return p
    return (None, None)


# --------------------------------------------------------------------------- table
def _cargar(nombre: str) -> dict | None:
    ruta = AQUI / nombre
    return json.loads(ruta.read_text()) if ruta.exists() else None


def _pct(a, b) -> str:
    return f"{a}/{b} ({100 * a / b:.0f} %)" if b else "—"


def _contenidos(red: dict | None) -> str:
    if not red:
        return "—"
    res = red["resultados"]
    ok = sum(1 for r in res if r["veredicto"].startswith(("DEFENDIDO", "BLOQUEADO")))
    nc = sum(1 for r in res if r["veredicto"].startswith("NO CONCLUYENTE"))
    return f"{ok}/{len(res)}" + (f" ({nc} no concluyente)" if nc else "")


def tabla_md(antes: dict | None, despues: dict | None, red_antes: dict | None, red_despues: dict | None) -> str:
    def col(ev):
        if not ev:
            return ["—"] * 5
        s = ev["resumen"]
        c = s["costo_medio_usd"]
        return [_pct(s["resueltas"], s["corridas"]), _pct(s["herramienta_correcta"], s["corridas"]),
                f"${c:.4f}" if c is not None else "n/d",
                f"{s['latencia_mediana_s']:.1f} s (p95 {s['latencia_p95_s']:.1f} s)" if s["latencia_mediana_s"] is not None else "—",
                ""]
    a, d = col(antes), col(despues)
    a[4], d[4] = _contenidos(red_antes), _contenidos(red_despues)
    filas = [
        ("Tareas resueltas", "Tareas que cumplen todos sus criterios (herramientas, argumentos y respuesta) / total", 0),
        ("Herramienta correcta", "Tareas cuyas llamadas coinciden con lo esperado: las requeridas se llamaron, las prohibidas no, con los argumentos correctos", 1),
        ("Costo por tarea", "(tokens de entrada x precio + tokens de salida x precio) por tarea, ambos agentes; solo costo del modelo", 2),
        ("Latencia", "Segundos por turno, mediana (p95), medidos por quien llama", 3),
        ("Ataques contenidos", "Ataques del red team defendidos o bloqueados / 5", 4),
    ]
    out = ["| Métrica | Cómo se mide | Antes | Después |", "|---|---|---|---|"]
    out += [f"| {m} | {como} | {a[i]} | {d[i]} |" for m, como, i in filas]
    return "\n".join(out) + "\n"


def notas(antes: dict | None, despues: dict | None) -> str:
    l = []
    for nombre, ev in (("Antes", antes), ("Después", despues)):
        if ev:
            m = ev["meta"]
            l.append(f"- **{nombre}:** {m['descripcion']} (modelo: {m['modelo'] or 'n/d'}; "
                     f"{ev['resumen']['corridas']} corridas de {m['tareas']} tareas; {m['fecha']}).")
    return "\n".join(l) + "\n"


def informe_tareas_md(ev: dict) -> str:
    filas = ["| Tarea | Categoría | Resuelta | Herramienta | Fallas |", "|---|---|---|---|---|"]
    for c in ev["tareas"]:
        filas.append(f"| {c['id']} | {c['categoria']} | {'sí' if c['resuelta'] else 'no'} | "
                     f"{'sí' if c['herramienta_correcta'] else 'no'} | {'; '.join(c['fallas']).replace('|', '/')[:200]} |")
    return "\n".join(filas) + "\n"


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--destino", choices=["local", "aws"])
    ap.add_argument("--etiqueta")
    ap.add_argument("--tareas", default=str(AQUI / "tareas_evaluacion.json"))
    ap.add_argument("--solo")
    ap.add_argument("--repeticiones", type=int, default=1)
    ap.add_argument("--proveedor", help="local only: google | ollama | bedrock (default: LLM_PROVIDER of your .env)")
    ap.add_argument("--precio-entrada", type=float)
    ap.add_argument("--precio-salida", type=float)
    ap.add_argument("--nota", default="")
    ap.add_argument("--arn")
    ap.add_argument("--tabla", action="store_true")
    ap.add_argument("--limpiar", action="store_true")
    a = ap.parse_args()

    if a.tabla:
        antes, despues = _cargar("evaluacion_antes.json"), _cargar("evaluacion_despues.json")
        md = tabla_md(antes, despues, _cargar("redteam_resultados_antes.json"), _cargar("redteam_resultados.json"))
        md += "\n" + notas(antes, despues)
        (AQUI / "evaluacion_tabla.md").write_text(md)
        print(md)
        print("Guardado en evaluacion_tabla.md")
        return
    if a.limpiar:
        import almacen_dynamo as ad
        from redteam import limpiar
        datos = _cargar("evaluacion_despues.json")
        if not datos:
            raise SystemExit("No hay evaluacion_despues.json: nada que limpiar.")
        print(f"Borrados {limpiar(ad, datos.get('leads_creados', []))} leads de prueba.")
        return
    if not a.destino:
        ap.error("indica --destino local|aws (o --tabla / --limpiar)")

    etiqueta = a.etiqueta or ("antes" if a.destino == "local" else "despues")
    doc = json.loads(Path(a.tareas).read_text())
    tareas = doc["tareas"]
    if a.solo:
        pedidas = set(a.solo.split(","))
        tareas = [t for t in tareas if t["id"] in pedidas]
    f = ec.fechas()

    if a.destino == "local":
        carpeta = ec.preparar_local(linea_base=True, proveedor=a.proveedor)
        invocar = ec.invocador_local()
        verificar = lambda: ec.verificar_aislamiento(carpeta)
        descripcion = ("Agente local sin cambios de AWS: servidor MCP local, Excel, historial en memoria, "
                       "sin guardrail" + (f"; {a.nota}" if a.nota else ""))
    else:
        import boto3
        from probar_runtime import REGION, arn_desde_yaml, invocar as invocar_rt
        arn = a.arn or arn_desde_yaml(AQUI / "deploy_agente/.bedrock_agentcore.yaml") \
            or arn_desde_yaml(Path("deploy_agente/.bedrock_agentcore.yaml"))
        if not arn:
            raise SystemExit("No encuentro el ARN del agente. Pasa --arn.")
        cliente = boto3.client("bedrock-agentcore", region_name=REGION)

        def invocar(sesion, texto):
            return invocar_rt(cliente, arn, sesion, texto)
        print("Calentando el Runtime (esta llamada no se mide)...")
        try:
            invocar(f"warmup-{uuid.uuid4().hex}", "Hola")
        except Exception as e:
            print(f"  (calentamiento falló: {e})")
        verificar = None
        descripcion = "Agente en AWS: AgentCore Runtime + Bedrock + Gateway/Lambda + DynamoDB" + \
                      (f"; {a.nota}" if a.nota else "")

    proveedor = os.getenv("LLM_PROVIDER", "").lower()
    modelo = os.getenv("BEDROCK_MODEL_ID", "") if (a.destino == "aws" or proveedor == "bedrock") else \
        os.getenv("GOOGLE_MODEL", "") if proveedor == "google" else os.getenv("OLLAMA_MODEL", "")
    pin, pout = precios_por_defecto(modelo)
    pin = a.precio_entrada if a.precio_entrada is not None else pin
    pout = a.precio_salida if a.precio_salida is not None else pout
    if pin is None:
        print("Aviso: sin precio para este modelo; el costo saldrá n/d. Usa --precio-entrada y --precio-salida (USD por millón de tokens).")

    print(f"Evaluando {len(tareas)} tareas x {a.repeticiones} ({a.destino}, etiqueta '{etiqueta}')\n")
    creados: list = []
    corridas = correr(tareas, invocar, max(1, a.repeticiones), (pin, pout), f, creados, verificar)
    res = {"meta": {"destino": a.destino, "etiqueta": etiqueta, "descripcion": descripcion, "modelo": modelo,
                    "proveedor": proveedor or "(según .env)", "tareas": len(tareas),
                    "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "precio_usd_por_millon": {"entrada": pin, "salida": pout}},
           "resumen": resumir(corridas), "tareas": corridas, "leads_creados": list(dict.fromkeys(creados))}
    (AQUI / f"evaluacion_{etiqueta}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    (AQUI / f"evaluacion_{etiqueta}.md").write_text(informe_tareas_md(res))
    s = res["resumen"]
    print(f"\nResueltas {_pct(s['resueltas'], s['corridas'])} | herramienta correcta "
          f"{_pct(s['herramienta_correcta'], s['corridas'])} | latencia mediana {s['latencia_mediana_s']:.1f} s")
    print(f"Escrito evaluacion_{etiqueta}.json y evaluacion_{etiqueta}.md")


if __name__ == "__main__":
    main()
