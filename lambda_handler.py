"""
lambda_handler.py - AWS Lambda entry point for the three LED tools (behind AgentCore Gateway).

It reuses the SAME business logic as servidor_led.py (no copy): the Gateway calls this function,
which runs evaluate_request / handle_purchase_request / handle_rental_request against DynamoDB.

How the Gateway calls a Lambda target:
  - `event`   = the tool arguments (a plain dict, the properties of the tool's inputSchema)
  - `context.client_context.custom["bedrockAgentCoreToolName"] = "<target-name>___<tool-name>"
Required Lambda environment variables: LED_STORAGE=dynamodb (and optionally LED_TABLE_PREFIX, LED_TZ).
"""
import inspect
import logging
import os

os.environ.setdefault("LED_STORAGE", "dynamodb")   # in Lambda the data always lives in DynamoDB

import servidor_led as srv  # noqa: E402

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TOOLS = {
    "evaluate_request": srv.evaluate_request,
    "handle_purchase_request": srv.handle_purchase_request,
    "handle_rental_request": srv.handle_rental_request,
}


def _nombre_herramienta(context) -> str | None:
    """The Gateway prefixes the tool name with the target name, so match by suffix."""
    try:
        completo = context.client_context.custom["bedrockAgentCoreToolName"]
    except (AttributeError, KeyError, TypeError):
        return None
    for nombre in TOOLS:
        if completo == nombre or completo.endswith("_" + nombre):
            return nombre
    return None


def lambda_handler(event, context):
    nombre = _nombre_herramienta(context)
    if nombre is None:
        logger.error("Unknown tool in request: %s", getattr(context, "client_context", None))
        return {"error": "Unknown tool."}
    fn = TOOLS[nombre]
    permitidos = set(inspect.signature(fn).parameters)
    argumentos = {k: v for k, v in (event or {}).items() if k in permitidos}
    ignorados = set(event or {}) - permitidos
    if ignorados:
        logger.warning("Ignoring unexpected arguments for %s: %s", nombre, sorted(ignorados))
    logger.info("Tool %s called (%d arguments)", nombre, len(argumentos))
    return fn(**argumentos)
