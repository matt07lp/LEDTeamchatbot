"""
config.py - Configuracion central del agente.

Lee el archivo .env (misma carpeta) y expone:
  - PYTHON / SERVIDOR_MCP : para lanzar el servidor MCP como subproceso
  - llm_langchain()       : devuelve el modelo para LangChain
  - llm_llamaindex()      : devuelve el modelo para LlamaIndex

Proveedor gratuito elegido en .env con LLM_PROVIDER:
  "google" -> Gemini via Google AI Studio (API key gratuita)
  "ollama" -> modelo local con Ollama (sin internet, sin API key)
  "bedrock" -> Amazon Bedrock (AWS). Usa credenciales de AWS, no API key.
               En AgentCore Runtime las credenciales las da el rol IAM.
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Carga .env desde la carpeta de este archivo, sin importar desde donde se ejecute
load_dotenv(Path(__file__).parent / ".env")

# Mismo interprete de Python que corre el agente (evita "python" vs "python3")
PYTHON = sys.executable
SERVIDOR_MCP = "servidor_led.py"

PROVEEDOR = os.getenv("LLM_PROVIDER", "google").strip().lower()
GOOGLE_MODEL = os.getenv("GOOGLE_MODEL", "gemini-flash-latest")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
# Bedrock: usa el ID del PERFIL DE INFERENCIA (ej. "us.anthropic.claude-...") y no el
# del modelo base; asi lo exige Bedrock para la mayoria de los modelos actuales.
BEDROCK_MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "").strip()
AWS_REGION = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
# Guardrail de Bedrock (opcional). Se usa una VERSION numerada (inmutable), nunca el borrador.
# Lo crea y versiona crear_guardrail.py; si BEDROCK_GUARDRAIL_ID esta vacio, no se aplica.
BEDROCK_GUARDRAIL_ID = os.getenv("BEDROCK_GUARDRAIL_ID", "").strip()
BEDROCK_GUARDRAIL_VERSION = os.getenv("BEDROCK_GUARDRAIL_VERSION", "").strip()

# Temperatura opcional. Si la dejas vacia se usa el valor por defecto del modelo
# (recomendado para Gemini 3; para Ollama conviene algo bajo como 0).
_temp = os.getenv("LLM_TEMPERATURE", "").strip()
TEMPERATURA = float(_temp) if _temp else None


def _verificar_google() -> str:
    key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not key or key == "tu_api_key_aqui":
        raise RuntimeError(
            "Falta GOOGLE_API_KEY en el archivo .env. "
            "Creala gratis en https://aistudio.google.com/apikey"
        )
    return key


def _proveedor_invalido():
    raise ValueError(f"LLM_PROVIDER='{PROVEEDOR}' no valido. Usa 'google', 'ollama' o 'bedrock'.")


def _verificar_bedrock(modelo: str | None) -> str:
    mid = (modelo or BEDROCK_MODEL_ID).strip()
    if not mid:
        raise RuntimeError(
            "Falta BEDROCK_MODEL_ID en .env (ID del perfil de inferencia, "
            "ej. us.anthropic.claude-...). Lo ves en la consola de Bedrock > "
            "Cross-region inference.")
    return mid


def guardrail_config() -> dict | None:
    """`guardrail_config` para ChatBedrockConverse, o None si no hay guardrail configurado."""
    if not BEDROCK_GUARDRAIL_ID:
        return None
    if not BEDROCK_GUARDRAIL_VERSION:
        raise RuntimeError(
            "BEDROCK_GUARDRAIL_ID esta definido pero falta BEDROCK_GUARDRAIL_VERSION. "
            "Usa el numero de version que imprimio crear_guardrail.py (ej. 1).")
    return {"guardrailIdentifier": BEDROCK_GUARDRAIL_ID,
            "guardrailVersion": BEDROCK_GUARDRAIL_VERSION, "trace": "enabled"}


def llm_langchain(modelo: str | None = None):
    """Modelo de chat para LangChain. `modelo` permite usar otro modelo (ej. el analista)."""
    kwargs = {"temperature": TEMPERATURA} if TEMPERATURA is not None else {}
    if PROVEEDOR == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=modelo or GOOGLE_MODEL, google_api_key=_verificar_google(), **kwargs)
    if PROVEEDOR == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(model=modelo or OLLAMA_MODEL, base_url=OLLAMA_URL,
                          **({"temperature": TEMPERATURA if TEMPERATURA is not None else 0}))
    if PROVEEDOR == "bedrock":
        from langchain_aws import ChatBedrockConverse
        gr = guardrail_config()
        if gr:
            kwargs["guardrail_config"] = gr
        return ChatBedrockConverse(model=_verificar_bedrock(modelo),
                                   region_name=AWS_REGION, **kwargs)
    _proveedor_invalido()


GATEWAY_URL = os.getenv("GATEWAY_URL", "").strip()


def conexiones_mcp(servidores: dict[str, str]) -> dict:
    """Connections for MultiServerMCPClient.
    - GATEWAY_URL set  -> the tools live in AWS (AgentCore Gateway -> Lambda), calls are SigV4-signed.
    - otherwise        -> local MCP servers launched as subprocesses (stdio), as before."""
    if GATEWAY_URL:
        from gateway_auth import FirmaSigV4
        return {"gateway": {"transport": "streamable_http", "url": GATEWAY_URL,
                            "auth": FirmaSigV4(AWS_REGION)}}
    return {nombre: {"command": PYTHON, "args": [ruta], "transport": "stdio"}
            for nombre, ruta in servidores.items()}


def llm_llamaindex():
    """Modelo LLM para LlamaIndex."""
    if PROVEEDOR == "bedrock":
        raise NotImplementedError("Este proyecto usa LangChain en Bedrock (ChatBedrockConverse).")
    if PROVEEDOR == "google":
        from llama_index.llms.google_genai import GoogleGenAI
        return GoogleGenAI(model=GOOGLE_MODEL, api_key=_verificar_google())
    if PROVEEDOR == "ollama":
        from llama_index.llms.ollama import Ollama
        return Ollama(model=OLLAMA_MODEL, base_url=OLLAMA_URL,
                      request_timeout=180.0,
                      temperature=TEMPERATURA if TEMPERATURA is not None else 0)
    _proveedor_invalido()
