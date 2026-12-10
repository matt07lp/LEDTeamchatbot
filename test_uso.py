import uso


class CB:
    usage_metadata = {"modelo-a": {"input_tokens": 1000, "output_tokens": 100},
                      "modelo-b": {"input_tokens": 500, "output_tokens": 50}}


def test_resumen_suma_todos_los_modelos():
    assert uso.resumen(CB()) == {"input_tokens": 1500, "output_tokens": 150}


def test_resumen_sin_datos_es_none():
    class Vacio:
        usage_metadata = {}
    assert uso.resumen(None) is None and uso.resumen(Vacio()) is None


def test_medir_sin_langchain_no_falla(monkeypatch):
    monkeypatch.setattr(uso, "get_usage_metadata_callback", None)
    with uso.medir() as cb:
        assert cb is None
