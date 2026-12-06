"""
zona.py - "Today" and "now" in the business time zone.

A cloud container runs in UTC, so after 18:00 in Mexico City `date.today()` would already be
TOMORROW and the agent would reject valid dates ("that date is in the past") or accept
showroom slots that already passed. Everything that needs the date uses these helpers.

Env var LED_TZ (default America/Mexico_City). Values are NAIVE datetimes in that zone, so
they compare directly with the naive ISO strings stored in the data.
"""
import os
from datetime import date, datetime

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


def _zona():
    nombre = os.getenv("LED_TZ", "America/Mexico_City").strip()
    if ZoneInfo is None or not nombre:
        return None
    try:
        return ZoneInfo(nombre)
    except Exception:  # tzdata missing in a slim image -> fall back to the machine's clock
        return None


def ahora() -> datetime:
    z = _zona()
    return datetime.now(z).replace(tzinfo=None) if z else datetime.now()


def hoy() -> date:
    return ahora().date()
