"""
almacen_dynamo.py - DynamoDB storage for the LED agents (replaces the Excel files in AWS).

Selected with the env var  LED_STORAGE=dynamodb  (default is "excel", unchanged).

Tables (names = LED_TABLE_PREFIX + name, default prefix "led_"):
  led_leads          PK lead_id
  led_appointments   PK lead_id, SK appointment_id
  led_quotations     PK lead_id, SK quote_id
  led_scores         PK lead_id                      (Lead Analyst results)
  led_conversations  PK session_id                    (chat history per customer, expires with TTL)
  led_pricing        PK sheet, SK row_id             (price lists, Settings AND scoring rules:
                                                      sheets Purchase, Rental, Delivery, Settings,
                                                      Weights, DealSize, Thresholds)

Other env vars: AWS_REGION, DYNAMODB_ENDPOINT (e.g. http://localhost:8000 for DynamoDB Local).
boto3 is imported lazily, so Excel mode does not need it. In AgentCore Runtime the
credentials come from the execution role (it needs dynamodb:GetItem/PutItem/UpdateItem/
Query/Scan/DeleteItem on these tables).

Expressions are plain strings on purpose: no boto3.dynamodb.conditions import is needed.
"""
import json
import os
from decimal import Decimal
from pathlib import Path

try:  # read .env (AWS_PROFILE, AWS_REGION, LED_STORAGE...) also in the MCP server subprocess,
    from dotenv import load_dotenv  # which does not inherit your shell's variables
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

TABLAS = {  # name -> (partition key, sort key)
    "leads": ("lead_id", None),
    "appointments": ("lead_id", "appointment_id"),
    "quotations": ("lead_id", "quote_id"),
    "scores": ("lead_id", None),
    "pricing": ("sheet", "row_id"),
    "conversations": ("session_id", None),
}
_recurso = None  # tests inject a fake here


def activo() -> bool:
    return os.getenv("LED_STORAGE", "excel").strip().lower() == "dynamodb"


def nombre_tabla(tabla: str) -> str:
    return os.getenv("LED_TABLE_PREFIX", "led_") + tabla


def _db():
    global _recurso
    if _recurso is None:
        import boto3
        kw = {"region_name": os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"}
        if os.getenv("DYNAMODB_ENDPOINT"):
            kw["endpoint_url"] = os.environ["DYNAMODB_ENDPOINT"]
        _recurso = boto3.resource("dynamodb", **kw)
    return _recurso


def _t(tabla: str):
    return _db().Table(nombre_tabla(tabla))


# --- type conversion (DynamoDB has no float / None) -------------------------------
def a_dynamo(d: dict) -> dict:
    limpio = {k: v for k, v in d.items() if v is not None}
    return json.loads(json.dumps(limpio, default=str), parse_float=Decimal)


def de_dynamo(x):
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral_value() else float(x)
    if isinstance(x, dict):
        return {k: de_dynamo(v) for k, v in x.items()}
    if isinstance(x, list):
        return [de_dynamo(v) for v in x]
    return x


def _todo(tabla: str, **kw) -> list[dict]:
    """query/scan with pagination."""
    t, items = _t(tabla), []
    metodo = t.query if "KeyConditionExpression" in kw else t.scan
    while True:
        r = metodo(**kw)
        items += r.get("Items", [])
        if not r.get("LastEvaluatedKey"):
            return [de_dynamo(i) for i in items]
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def _pk_de(lead_id: str, ):
    return {"KeyConditionExpression": "lead_id = :l", "ExpressionAttributeValues": {":l": lead_id}}


# --- leads ------------------------------------------------------------------------
def crear_lead(d: dict) -> None:
    _t("leads").put_item(Item=a_dynamo(d))


def obtener_lead(lead_id: str) -> dict | None:
    r = _t("leads").get_item(Key={"lead_id": lead_id})
    return de_dynamo(r["Item"]) if r.get("Item") else None


def actualizar_lead(lead_id: str, **campos) -> None:
    campos = a_dynamo(campos)
    nombres = {f"#k{i}": k for i, k in enumerate(campos)}
    valores = {f":v{i}": v for i, v in enumerate(campos.values())}
    expr = "SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(campos)))
    _t("leads").update_item(Key={"lead_id": lead_id}, UpdateExpression=expr,
                            ExpressionAttributeNames=nombres, ExpressionAttributeValues=valores)


# --- appointments / quotations -----------------------------------------------------
def agregar_cita(d: dict) -> None:
    _t("appointments").put_item(Item=a_dynamo(d))


def listar_citas(lead_id: str | None = None) -> list[dict]:
    # No lead_id = every appointment (used to detect a taken showroom slot). A scan is fine
    # for a few thousand rows; add a GSI on (type, datetime) if this grows.
    return _todo("appointments", **_pk_de(lead_id)) if lead_id else _todo("appointments")


def agregar_cotizacion(d: dict) -> None:
    _t("quotations").put_item(Item=a_dynamo(d))


def listar_cotizaciones(lead_id: str) -> list[dict]:
    return _todo("quotations", **_pk_de(lead_id))


# --- pricing / settings / scoring rules -------------------------------------------------
def filas_hoja(hoja: str) -> list[dict]:
    items = _todo("pricing", KeyConditionExpression="#s = :s",
                  ExpressionAttributeNames={"#s": "sheet"},
                  ExpressionAttributeValues={":s": hoja})
    items.sort(key=lambda i: str(i.get("row_id")))
    return [{k: v for k, v in i.items() if k not in ("sheet", "row_id")} for i in items]


def reemplazar_hoja(hoja: str, filas: list[dict]) -> None:
    """Replace a whole sheet (used by cargar_dynamodb.py)."""
    t = _t("pricing")
    for i in _todo("pricing", KeyConditionExpression="#s = :s",
                   ExpressionAttributeNames={"#s": "sheet"},
                   ExpressionAttributeValues={":s": hoja}):
        t.delete_item(Key={"sheet": hoja, "row_id": i["row_id"]})
    for n, fila in enumerate(filas, 1):
        t.put_item(Item=a_dynamo({**fila, "sheet": hoja, "row_id": f"{n:04d}"}))


def ajustes() -> dict:
    return {r["key"]: r["value"] for r in filas_hoja("Settings")}


# --- lead scores ------------------------------------------------------------------------
def obtener_score(lead_id: str) -> dict | None:
    r = _t("scores").get_item(Key={"lead_id": lead_id})
    return de_dynamo(r["Item"]) if r.get("Item") else None


def guardar_score(fila: dict) -> None:
    _t("scores").put_item(Item=a_dynamo(fila))


def marcar_notificado(lead_id: str) -> None:
    _t("scores").update_item(
        Key={"lead_id": lead_id}, UpdateExpression="SET notified = :y",
        ConditionExpression="attribute_exists(lead_id)",
        ExpressionAttributeValues={":y": "yes"})


# --- conversation memory ---------------------------------------------------------------------
def obtener_conversacion(session_id: str) -> str | None:
    """The saved history as a JSON string (see Conversaciones in whatsapp_webhook.py)."""
    r = _t("conversations").get_item(Key={"session_id": session_id})
    return r["Item"]["messages"] if r.get("Item") else None


def guardar_conversacion(session_id: str, mensajes_json: str, dias: int = 7) -> None:
    """Upsert. DynamoDB deletes the item by itself `dias` days after the last message (TTL)."""
    import time
    _t("conversations").put_item(Item={
        "session_id": session_id, "messages": mensajes_json,
        "ttl": int(time.time()) + dias * 86400})


def borrar_conversacion(session_id: str) -> None:
    _t("conversations").delete_item(Key={"session_id": session_id})


def contar_uso(clave: str, segundos_ttl: int = 7200) -> int:
    """Atomic counter (used to cap requests per hour on the public web endpoint).
    Returns the new count. The item expires by itself thanks to the table's TTL."""
    import time
    r = _t("conversations").update_item(
        Key={"session_id": clave},
        UpdateExpression="ADD hits :uno SET #t = :ttl",
        ExpressionAttributeNames={"#t": "ttl"},
        ExpressionAttributeValues={":uno": 1, ":ttl": int(time.time()) + segundos_ttl},
        ReturnValues="UPDATED_NEW")
    return int(de_dynamo(r["Attributes"])["hits"])


# --- table creation (cargar_dynamodb.py / tests with DynamoDB Local) -------------------------
def crear_tablas() -> list[str]:
    db, creadas = _db(), []
    existentes = {t.name for t in db.tables.all()}
    for tabla, (pk, sk) in TABLAS.items():
        nombre = nombre_tabla(tabla)
        if nombre in existentes:
            continue
        claves = [{"AttributeName": pk, "KeyType": "HASH"}]
        attrs = [{"AttributeName": pk, "AttributeType": "S"}]
        if sk:
            claves.append({"AttributeName": sk, "KeyType": "RANGE"})
            attrs.append({"AttributeName": sk, "AttributeType": "S"})
        db.create_table(TableName=nombre, KeySchema=claves, AttributeDefinitions=attrs,
                        BillingMode="PAY_PER_REQUEST")
        db.Table(nombre).wait_until_exists()
        creadas.append(nombre)
    try:  # automatic expiry of old conversations (attribute "ttl")
        db.meta.client.update_time_to_live(
            TableName=nombre_tabla("conversations"),
            TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttl"})
    except Exception as e:  # already enabled, or DynamoDB Local without TTL support
        if "already" not in str(e).lower() and "TimeToLive" not in str(e):
            raise
    return creadas
