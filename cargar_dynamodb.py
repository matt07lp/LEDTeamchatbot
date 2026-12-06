"""
cargar_dynamodb.py - One-time setup of the DynamoDB tables from your Excel files.

  python cargar_dynamodb.py --crear                 # create tables (if missing) + load prices/rules
  python cargar_dynamodb.py --crear --migrar-leads  # ...and copy the rows of leads.xlsx / lead_scores.xlsx

Reads from the data folder (LED_DATA_DIR or --datos, default ./data):
  pricing.xlsx        -> sheets Purchase, Rental, Delivery, Settings
  scoring_rules.xlsx  -> sheets Weights, DealSize, Thresholds
Anything missing falls back to the placeholder defaults in servidor_led.py / lead_analyst.py.
Loading REPLACES those sheets in DynamoDB, so edit prices in Excel and run it again to update them.

Uses your AWS credentials (AWS_PROFILE / aws configure) and AWS_REGION.
Local test:  DYNAMODB_ENDPOINT=http://localhost:8000 python cargar_dynamodb.py --crear
"""
import argparse
import os
from datetime import time
from pathlib import Path

from openpyxl import load_workbook

import almacen_dynamo as ad


def _valor(v):
    return v.strftime("%H:%M") if isinstance(v, time) else v


def _filas_excel(ruta: Path, hoja: str) -> list[dict] | None:
    if not ruta.exists():
        return None
    wb = load_workbook(ruta, data_only=True)
    if hoja not in wb.sheetnames:
        return None
    ws = wb[hoja]
    cab = [c.value for c in ws[1]]
    filas = [{k: _valor(c.value) for k, c in zip(cab, fila) if k}
             for fila in ws.iter_rows(min_row=2) if any(c.value is not None for c in fila)]
    return filas or None


def _defaults(tabla: dict, hoja: str) -> list[dict]:
    cab, datos = tabla[hoja]
    return [dict(zip(cab, d)) for d in datos]


def cargar_precios_y_reglas(datos: Path) -> dict[str, int]:
    import lead_analyst as la
    import servidor_led as srv
    cargadas = {}
    for hoja in ("Purchase", "Rental", "Delivery", "Settings"):
        filas = _filas_excel(datos / "pricing.xlsx", hoja) or _defaults(srv.PRICING_DEFAULTS, hoja)
        if hoja == "Settings":
            claves = {f["key"] for f in filas}
            filas += [dict(zip(("key", "value"), r)) for r in srv.AJUSTES_SOPORTE
                      if r[0] not in claves]
        ad.reemplazar_hoja(hoja, filas)
        cargadas[hoja] = len(filas)
    for hoja in ("Weights", "DealSize", "Thresholds"):
        filas = (_filas_excel(datos / "scoring_rules.xlsx", hoja)
                 or _defaults(la.REGLAS_DEFAULT, hoja))
        ad.reemplazar_hoja(hoja, filas)
        cargadas[hoja] = len(filas)
    return cargadas


def migrar_leads(datos: Path) -> dict[str, int]:
    """Copy existing rows (useful to keep the leads you created while testing)."""
    cuenta = {"Leads": 0, "Appointments": 0, "Quotations": 0, "LeadScores": 0}
    destino = {"Leads": ad.crear_lead, "Appointments": ad.agregar_cita,
               "Quotations": ad.agregar_cotizacion}
    for hoja, f in destino.items():
        for fila in _filas_excel(datos / "leads.xlsx", hoja) or []:
            f(fila)
            cuenta[hoja] += 1
    for fila in _filas_excel(datos / "lead_scores.xlsx", "LeadScores") or []:
        ad.guardar_score(fila)
        cuenta["LeadScores"] += 1
    return cuenta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--crear", action="store_true", help="create the tables if they do not exist")
    ap.add_argument("--migrar-leads", action="store_true", help="also copy leads/appointments/quotations/scores")
    ap.add_argument("--datos", default=os.getenv("LED_DATA_DIR", "./data"), help="folder with the Excel files")
    a = ap.parse_args()
    datos = Path(a.datos)

    if a.crear:
        print("Tables created:", ad.crear_tablas() or "none (they already existed)")
    print("Loaded rows:", cargar_precios_y_reglas(datos))
    if a.migrar_leads:
        print("Migrated rows:", migrar_leads(datos))
    print("Done. Use it with  LED_STORAGE=dynamodb  (tables prefix:", ad.nombre_tabla("") + ")")


if __name__ == "__main__":
    main()
