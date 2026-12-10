"""
uso.py - Token usage of one agent turn (all model calls inside the `with`: Sales Assistant + Lead Analyst).

    with medir() as cb:
        ... await agent ...
    resumen(cb)  ->  {"input_tokens": 1234, "output_tokens": 210}   (or None if it cannot be measured)

Uses LangChain's usage callback (langchain-core >= 0.3.49). If it is missing or the model does not
report usage, the result is None: the agent keeps working, only the cost metric is lost.
"""
from contextlib import contextmanager

try:
    from langchain_core.callbacks import get_usage_metadata_callback
except ImportError:                      # old langchain-core
    get_usage_metadata_callback = None


@contextmanager
def medir():
    if get_usage_metadata_callback is None:
        yield None
        return
    with get_usage_metadata_callback() as cb:
        yield cb


def resumen(cb) -> dict | None:
    if cb is None:
        return None
    try:
        modelos = cb.usage_metadata.values()
        entrada = sum(int(u.get("input_tokens", 0)) for u in modelos)
        salida = sum(int(u.get("output_tokens", 0)) for u in modelos)
    except Exception:
        return None
    if entrada == 0 and salida == 0:
        return None
    return {"input_tokens": entrada, "output_tokens": salida}
