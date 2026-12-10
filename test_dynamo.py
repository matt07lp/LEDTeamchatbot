"""
Tests for the DynamoDB storage (almacen_dynamo.py, the tools in servidor_led.py and the
Lead Analyst in DynamoDB mode). They use an in-memory FAKE of the boto3 resource, so no AWS
account, boto3 or network is needed.

Run:  pytest test_dynamo.py -v
"""
import asyncio
from decimal import Decimal

import pytest

import almacen_dynamo as ad


class FakeTabla:
    """Just enough of boto3's Table: get/put/update/delete/query/scan with string expressions."""
    def __init__(self, nombre, pk, sk):
        self.nombre, self.pk, self.sk, self.items = nombre, pk, sk, {}

    def _k(self, d):
        return (d[self.pk], d.get(self.sk) if self.sk else None)

    def _check(self, item):
        for v in item.values():
            assert not isinstance(v, float), "DynamoDB rejects floats; use Decimal"
            assert v is not None, "None is not stored"

    def put_item(self, Item):
        self._check(Item)
        self.items[self._k(Item)] = dict(Item)

    def get_item(self, Key):
        i = self.items.get(self._k(Key))
        return {"Item": dict(i)} if i else {}

    def delete_item(self, Key):
        self.items.pop(self._k(Key), None)

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues,
                    ExpressionAttributeNames=None, ConditionExpression=None, ReturnValues=None):
        k = self._k(Key)
        if ConditionExpression and k not in self.items:
            raise RuntimeError("ConditionalCheckFailed")
        item = self.items.setdefault(k, dict(Key))
        nombres = ExpressionAttributeNames or {}
        cambiados = {}
        # supports "SET a = :x, b = :y" and "ADD n :v SET a = :x"
        suma, _, resto = UpdateExpression.partition("SET ") if UpdateExpression.startswith("ADD") \
            else ("", "", UpdateExpression.removeprefix("SET "))
        if suma:
            campo, valor = suma.removeprefix("ADD ").split()
            item[campo] = item.get(campo, 0) + ExpressionAttributeValues[valor]
            cambiados[campo] = item[campo]
        for parte in resto.split(","):
            if not parte.strip():
                continue
            izq, der = (x.strip() for x in parte.split("="))
            self._check({"v": ExpressionAttributeValues[der]})
            item[nombres.get(izq, izq)] = ExpressionAttributeValues[der]
            cambiados[nombres.get(izq, izq)] = ExpressionAttributeValues[der]
        return {"Attributes": cambiados} if ReturnValues else {}

    def query(self, KeyConditionExpression, ExpressionAttributeValues,
              ExpressionAttributeNames=None, **kw):
        valor = next(iter(ExpressionAttributeValues.values()))
        return {"Items": [dict(i) for (pk, _), i in self.items.items() if pk == valor]}

    def scan(self, **kw):
        return {"Items": [dict(i) for i in self.items.values()]}


class FakeDB:
    def __init__(self):
        self.tablas = {}

    def Table(self, nombre):
        if nombre not in self.tablas:
            base = nombre.removeprefix("led_")
            pk, sk = ad.TABLAS[base]
            self.tablas[nombre] = FakeTabla(nombre, pk, sk)
        return self.tablas[nombre]


@pytest.fixture
def db(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.setenv("LED_STORAGE", "dynamodb")
    monkeypatch.setattr(ad, "_recurso", FakeDB())
    import cargar_dynamodb as cd
    import servidor_led as srv
    cd.cargar_precios_y_reglas(__import__("pathlib").Path("/nonexistent"))  # defaults
    return srv


def llamar(srv, tool, **kw):
    return getattr(srv, tool).__wrapped__(**kw) if hasattr(getattr(srv, tool), "__wrapped__") \
        else getattr(srv, tool)(**kw)


# --- conversions ------------------------------------------------------------------
def test_float_roundtrip():
    item = ad.a_dynamo({"a": 1.5, "b": None, "c": 3, "d": "x"})
    assert item == {"a": Decimal("1.5"), "c": 3, "d": "x"}
    assert ad.de_dynamo({"a": Decimal("1.5"), "c": Decimal("3")}) == {"a": 1.5, "c": 3}


def test_sheets_keep_row_order(db):
    assert [r["product_id"] for r in ad.filas_hoja("Purchase")][:2] == ["P2.5-IN", "P3-IN"]
    assert ad.ajustes()["tax_rate"] == 0.16
    assert ad.ajustes()["showroom_open"] == "09:00"
    assert ad.ajustes()["support_phone"]            # placeholders were loaded too


# --- tools in DynamoDB mode -------------------------------------------------------------
def test_rent_flow_creates_quote_in_dynamodb(db):
    r = llamar(db, "evaluate_request", intent="rent", confidence=0.95, summary="renta")
    lid = r["lead_id"]
    assert ad.obtener_lead(lid)["intent"] == "rent"

    from zona import hoy
    from datetime import timedelta
    ini = (hoy() + timedelta(days=10)).isoformat()
    q = llamar(db, "handle_rental_request", lead_id=lid, start_date=ini, end_date=ini,
               location="Mexico City, Expo", screen_type="outdoor", width_m=4, height_m=3,
               name="Ana", email="a@x.com", phone="55", company="Acme")
    assert q["status"] == "quotation_created"
    # 12 m2 * 1 day * 40 = 480 + delivery 150 = 630 ; +16% tax
    assert q["subtotal"] == 630 and q["total"] == 730.8
    cot = ad.listar_cotizaciones(lid)
    assert len(cot) == 1 and cot[0]["total"] == 730.8
    lead = ad.obtener_lead(lid)
    assert lead["status"] == "rental_quoted" and lead["company"] == "Acme"


def test_showroom_slot_conflict_is_detected(db):
    from zona import hoy
    from datetime import datetime, timedelta, time
    d = hoy() + timedelta(days=1)
    while d.weekday() > 4:
        d += timedelta(days=1)
    cuando = datetime.combine(d, time(11, 0)).isoformat()
    ids = []
    for _ in range(2):
        lid = llamar(db, "evaluate_request", intent="buy", confidence=0.9, summary="x")["lead_id"]
        ids.append(lid)
    ok = llamar(db, "handle_purchase_request", lead_id=ids[0], action="showroom_visit",
                name="A", email="a@x.com", phone="1", preferred_datetime=cuando)
    assert ok["status"] == "scheduled"
    dup = llamar(db, "handle_purchase_request", lead_id=ids[1], action="showroom_visit",
                 name="B", email="b@x.com", phone="2", preferred_datetime=cuando)
    assert "already taken" in dup["error"]


def test_unsupported_returns_support_contact(db):
    r = llamar(db, "evaluate_request", intent="other", confidence=1, summary="reparacion")
    assert r["status"] == "unsupported" and r["support_contact"]["phone"]


def test_unknown_lead_error(db):
    r = llamar(db, "handle_rental_request", lead_id="L-NOPE", start_date="2999-01-01",
               end_date="2999-01-01", location="x", screen_type="indoor", width_m=1,
               height_m=1, name="a", email="b", phone="c")
    assert "Unknown lead_id" in r["error"]


# --- Lead Analyst in DynamoDB mode ---------------------------------------------------------
def test_analyst_scores_and_upserts_in_dynamodb(db):
    import lead_analyst as la
    from zona import hoy
    from datetime import timedelta
    lid = llamar(db, "evaluate_request", intent="rent", confidence=0.95, summary="renta")["lead_id"]
    d = (hoy() + timedelta(days=5)).isoformat()
    llamar(db, "handle_rental_request", lead_id=lid, start_date=d, end_date=d, location="CDMX",
           screen_type="indoor", width_m=3, height_m=2, name="Ana", email="a@x.com",
           phone="55", company="Acme")

    class LLM:
        def with_structured_output(self, s): return self
        async def ainvoke(self, m):
            return la.LeadSignals(urgency="high", decision_maker="decision_maker",
                                  requirements_clarity="high", budget_signal="high",
                                  reasons=["pronto"], next_action="Llamar")

    r1 = asyncio.run(la.analizar_lead(lid, "Customer: hola", LLM()))
    assert r1["priority"] == "HOT" and r1["should_notify"] is True
    saved = la.leer_resultado(lid)
    assert saved["score"] == r1["score"] and saved["llm_ok"] is True and saved["reasons"] == ["pronto"]
    assert saved["breakdown"]["urgency"] == 25

    la.marcar_notificado(lid)
    r2 = asyncio.run(la.analizar_lead(lid, "otra", LLM()))
    assert r2["should_notify"] is False
    assert len(ad._recurso.Table("led_scores").items) == 1      # upsert, one row


def test_leer_resultado_none_when_missing(db):
    import lead_analyst as la
    assert la.leer_resultado("L-00000000") is None


# --- storage switch ----------------------------------------------------------------------
def test_excel_is_default(monkeypatch):
    monkeypatch.delenv("LED_STORAGE", raising=False)
    assert ad.activo() is False
