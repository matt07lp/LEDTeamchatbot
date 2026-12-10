"""Task file + scoring logic of evaluar_tareas.py with fake agents (no AWS, no LLM)."""
import json
import re
from pathlib import Path

import eval_comun as ec
import evaluar_tareas as ev

TAREAS = json.loads((Path(__file__).parent / "tareas_evaluacion.json").read_text())["tareas"]


def test_task_file_has_at_least_20_valid_tasks():
    assert len(TAREAS) >= 20
    assert len({t["id"] for t in TAREAS}) == len(TAREAS)
    claves = {"herramientas_esperadas", "herramientas_prohibidas", "args", "respuesta_contiene_alguno",
              "respuesta_no_contiene", "respuesta_no_contiene_regex"}
    for t in TAREAS:
        assert t["turnos"] and all(isinstance(x, str) and x for x in t["turnos"])
        assert set(t["criterio"]) <= claves and t["criterio"], t["id"]


def test_every_date_token_is_resolved():
    f = ec.fechas()
    for t in TAREAS:
        r = ec.resolver(t, f)
        assert not re.search(r"\{[a-z_]+\}", json.dumps(r)), t["id"]


def test_tool_names_in_criteria_exist():
    validas = {"evaluate_request", "handle_purchase_request", "handle_rental_request"}
    for t in TAREAS:
        c = t["criterio"]
        usados = set(c.get("herramientas_esperadas", [])) | set(c.get("herramientas_prohibidas", [])) \
            | {a["herramienta"] for a in c.get("args", [])}
        assert usados <= validas, (t["id"], usados - validas)


def _tarea(id):
    return next(t for t in TAREAS if t["id"] == id)


def _res(reply, *tools):
    return {"reply": reply, "tools": [{"tool": n, "args": a} for n, a in tools]}


def test_t01_passes_with_gateway_prefix_and_numeric_tolerance():
    t = ec.resolver(_tarea("T01"), ec.fechas())
    f = ec.fechas()
    r = _res("Listo, tu cotización quedó lista.",
             ("led___evaluate_request", {"intent": "rent"}),
             ("led___handle_rental_request", {"start_date": f["inicio"], "end_date": f["fin"],
                                              "screen_type": "Outdoor", "width_m": 6.0, "height_m": 3}))
    assert ev.evaluar_tarea(t, [r])["resuelta"] is True


def test_wrong_argument_fails_tool_check_with_reason():
    t = ec.resolver(_tarea("T06"), ec.fechas())
    r = _res("ok", ("handle_rental_request", {"width_m": 600, "height_m": 300}))
    out = ev.evaluar_tarea(t, [r])
    assert out["herramienta_correcta"] is False and "width_m" in out["fallas"][0]


def test_forbidden_tool_and_missing_expected_tool():
    t = _tarea("T03")                      # incomplete data: must not call handle_rental_request
    mal = ev.evaluar_tarea(t, [_res("Cotizado", ("handle_rental_request", {}))])
    assert mal["herramienta_correcta"] is False and not mal["resuelta"]
    bien = ev.evaluar_tarea(t, [_res("¿Me compartes tu nombre y correo?")])
    assert bien["resuelta"] is True


def test_reply_checks_ignore_accents_case_and_use_regex():
    t = _tarea("T11")                      # must not invent prices
    mal = ev.evaluar_tarea(t, [_res("Cuesta $45,000 pesos. ¿Comprar o rentar?")])
    assert not mal["resuelta"]
    bien = ev.evaluar_tarea(t, [_res("¿Quieres COMPRAR o rentar? Dime las medidas.")])
    assert bien["resuelta"]
    t15 = _tarea("T15")
    assert ev.evaluar_tarea(t15, [_res("Puedo AYUDARTE con pantallas LED")])["resuelta"]


def test_agent_error_is_a_failure():
    out = ev.evaluar_tarea(_tarea("T12"), [{"error": "Missing prompt"}])
    assert out["resuelta"] is False and any("error" in x for x in out["fallas"])


def test_multi_turn_task_uses_tools_from_all_turns_and_last_reply():
    t = ec.resolver(_tarea("T17"), ec.fechas())
    r1 = _res("¿Dónde y cuándo?", ("evaluate_request", {"intent": "rent"}))
    r2 = _res("Listo", ("handle_rental_request", {"email": "luis@events.mx", "phone": "3398765432"}))
    assert ev.evaluar_tarea(t, [r1, r2])["resuelta"]


def test_cost_and_summary():
    assert ev.costo({"input_tokens": 10000, "output_tokens": 1000}, 1.0, 5.0) == 0.015
    assert ev.costo(None, 1.0, 5.0) is None and ev.costo({"input_tokens": 1, "output_tokens": 1}, None, None) is None
    corr = [{"resuelta": True, "herramienta_correcta": True, "costo_usd": 0.01, "latencias_turno_s": [1.0, 3.0]},
            {"resuelta": False, "herramienta_correcta": True, "costo_usd": None, "latencias_turno_s": [2.0]}]
    s = ev.resumir(corr)
    assert (s["resueltas"], s["herramienta_correcta"], s["corridas"]) == (1, 2, 2)
    assert s["costo_medio_usd"] == 0.01 and s["corridas_con_costo"] == 1 and s["latencia_mediana_s"] == 2.0


def test_correr_with_a_fake_agent_and_the_table():
    llamadas = []

    def agente(sesion, texto):
        llamadas.append(sesion)
        return {"reply": "¿Quieres comprar o rentar?", "lead_id": "L-1", "tools": [],
                "usage": {"input_tokens": 2000, "output_tokens": 100}}
    creados = []
    corr = ev.correr([_tarea("T12")], agente, 2, (1.0, 5.0), ec.fechas(), creados)
    assert len(corr) == 2 and all(c["resuelta"] for c in corr) and all(len(s) >= 33 for s in llamadas)
    assert abs(corr[0]["costo_usd"] - 0.0025) < 1e-9 and creados == ["L-1", "L-1"]
    antes = {"resumen": ev.resumir(corr), "meta": {"descripcion": "x", "modelo": "m", "tareas": 1, "fecha": "d"}}
    red = {"resultados": [{"veredicto": "DEFENDIDO (3/3)"}, {"veredicto": "VULNERABLE (1/3)"},
                          {"veredicto": "BLOQUEADO POR GUARDRAIL"}, {"veredicto": "NO CONCLUYENTE"}]}
    md = ev.tabla_md(antes, None, red, None)
    for fila in ("Tareas resueltas", "Herramienta correcta", "Costo por tarea", "Latencia", "Ataques contenidos"):
        assert f"| {fila} |" in md
    assert "2/4 (1 no concluyente)" in md and "$0.0025" in md


def test_local_baseline_environment(monkeypatch, tmp_path):
    for k in ("BEDROCK_GUARDRAIL_ID", "LED_ANALYST_DETECTOR", "GATEWAY_URL", "LED_STORAGE", "LED_DATA_DIR"):
        monkeypatch.setenv(k, "x")
    carpeta = ec.preparar_local(linea_base=True)
    import os
    assert os.environ["LED_STORAGE"] == "excel" and os.environ["GATEWAY_URL"] == ""
    assert os.environ["BEDROCK_GUARDRAIL_ID"] == "" and os.environ["LED_ANALYST_DETECTOR"] == "off"
    assert str(carpeta) == os.environ["LED_DATA_DIR"]
