"""
preparar_despliegue.py - Builds the CLEAN folder that gets deployed to AgentCore Runtime.

    python preparar_despliegue.py

Creates ./deploy_agente/ with ONLY what the agent needs (no .env, no Excel files, no tests, no
local data) plus a slimmed requirements.txt, then prints the exact commands to run from there.
Settings travel as environment variables of the Runtime (--env), not as a .env file.
"""
import os
import shutil
from pathlib import Path

AQUI = Path(__file__).parent
DESTINO = AQUI / "deploy_agente"

ARCHIVOS = ["agentcore_app.py", "whatsapp_webhook.py", "lead_analyst.py", "trazas.py", "config.py",
            "zona.py", "almacen_dynamo.py", "gateway_auth.py", "07_mi_agente.py", "servidor_led.py", "uso.py"]

REQUIREMENTS = """\
bedrock-agentcore
boto3
langchain
langchain-aws
langchain-mcp-adapters
mcp
fastapi
httpx
openpyxl
python-dotenv
tzdata
aws-opentelemetry-distro>=0.18.0
opentelemetry-instrumentation-langchain
"""

# Variables copied from your .env to the Runtime (never secrets like WhatsApp tokens).
VARIABLES = ["LLM_PROVIDER", "BEDROCK_MODEL_ID", "ANALYST_MODEL", "AWS_REGION", "LED_STORAGE",
             "LED_TABLE_PREFIX", "LED_TZ", "GATEWAY_URL", "CONVERSATION_TTL_DAYS",
             "BEDROCK_GUARDRAIL_ID", "BEDROCK_GUARDRAIL_VERSION"]
FIJAS = {"LLM_PROVIDER": "bedrock", "LED_STORAGE": "dynamodb"}


def construir(destino: Path = DESTINO, origen: Path = AQUI) -> list[str]:
    # Keep what `agentcore configure` created (.bedrock_agentcore.yaml, .bedrock_agentcore/, Dockerfile):
    # deleting it would lose the link with the deployed agent. Only OUR files are replaced.
    destino.mkdir(parents=True, exist_ok=True)
    for viejo in destino.iterdir():
        if viejo.is_file() and (viejo.name in ARCHIVOS or viejo.name == "requirements.txt"):
            viejo.unlink()
    for nombre in ARCHIVOS:
        shutil.copy(origen / nombre, destino / nombre)
    (destino / "requirements.txt").write_text(REQUIREMENTS)
    return sorted(p.name for p in destino.iterdir())


def variables_runtime(entorno) -> dict:
    env = {k: str(entorno[k]).strip() for k in VARIABLES if str(entorno.get(k, "")).strip()}
    env.update(FIJAS)
    return env


def comando_launch(env: dict) -> str:
    return "agentcore launch " + " ".join(f"--env {k}={v}" for k, v in env.items())


def main():
    try:
        from dotenv import load_dotenv
        load_dotenv(AQUI / ".env")
    except ImportError:
        pass
    archivos = construir()
    env = variables_runtime(os.environ)
    print(f"Folder ready: {DESTINO}\n  files: {', '.join(archivos)}\n")
    if "GATEWAY_URL" not in env:
        print("WARNING: GATEWAY_URL is not in your .env. Run desplegar_gateway.py and add it,\n"
              "         or the deployed agent will look for a local MCP server that does not exist.\n")
    if "BEDROCK_MODEL_ID" not in env:
        print("WARNING: BEDROCK_MODEL_ID is not in your .env.\n")
    region = env.get("AWS_REGION", "us-east-2")
    print("Now run these commands:\n")
    print("  cd deploy_agente")
    print(f"  agentcore configure -e agentcore_app.py -n led_agent -r {region}")
    print("      (execution role: Enter = auto-create | ECR: Enter = auto-create |")
    print("       OAuth: no | memory: NO, we use DynamoDB)")
    print(f"  {comando_launch(env)}")
    print("  python ../permisos_runtime.py        # gives the new role access to DynamoDB + Gateway")
    print("  python ../probar_runtime.py \"Hola, quiero rentar una pantalla LED\"\n")


if __name__ == "__main__":
    main()
