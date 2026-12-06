"""pytest setup: tests use Excel by default, even if your .env has LED_STORAGE=dynamodb
(test_dynamo.py sets it explicitly), so a test run never touches your real AWS tables."""
import pytest


@pytest.fixture(autouse=True)
def _almacenamiento_excel(monkeypatch):
    monkeypatch.setenv("LED_STORAGE", "excel")
