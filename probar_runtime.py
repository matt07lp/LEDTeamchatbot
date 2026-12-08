"""
probar_runtime.py - Sends a message to the DEPLOYED agent (AgentCore Runtime).

    python probar_runtime.py "Hola, quiero rentar una pantalla LED"      # one message
    python probar_runtime.py                                              # interactive chat
    python probar_runtime.py --sesion cliente-001 "Del 15 al 17 de enero..."   # same customer, next turn

The agent ARN is read from deploy_agente/.bedrock_agentcore.yaml (or pass --arn).
The session id is the customer id: the same id continues the same conversation (memory is in DynamoDB).
"""
import argparse
import json
import os
import re
import uuid
from pathlib import Path


REGION = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-2"


def arn_desde_yaml(ruta: Path) -> str | None:
    if not ruta.exists():
        return None
    m = re.search(r"agent_arn:\s*['\"]?(arn:aws:bedrock-agentcore:[^\s'\"]+)", ruta.read_text())
    return m.group(1) if m else None


def invocar(cliente, arn: str, sesion: str, texto: str) -> dict:
    r = cliente.invoke_agent_runtime(
        agentRuntimeArn=arn,
        runtimeSessionId=sesion,             # must be at least 33 characters
        payload=json.dumps({"prompt": texto, "session_id": sesion}).encode())
    cuerpo = r["response"].read().decode()
    try:
        return json.loads(cuerpo)
    except json.JSONDecodeError:
        return {"raw": cuerpo}


def mostrar(res: dict) -> None:
    if "reply" not in res:
        print(json.dumps(res, indent=2, ensure_ascii=False)[:1500])
        return
    for t in res.get("tools", []):
        print(f"  [tool] {t['tool']}({json.dumps(t['args'], ensure_ascii=False)})")
    print(f"Agent: {res['reply']}")
    if res.get("analysis"):
        a = res["analysis"]
        print(f"  [lead {res['lead_id']}] score {a.get('score')} - {a.get('priority')}")


def main():
    import boto3
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("mensaje", nargs="?")
    ap.add_argument("--sesion", help="customer/session id (>= 33 chars, otherwise it is padded)")
    ap.add_argument("--arn")
    ap.add_argument("--region", default=REGION)
    a = ap.parse_args()
    arn = a.arn or arn_desde_yaml(Path("deploy_agente/.bedrock_agentcore.yaml")) \
        or arn_desde_yaml(Path(".bedrock_agentcore.yaml"))
    if not arn:
        raise SystemExit("Agent ARN not found. Pass --arn or run after `agentcore launch`.")
    sesion = (a.sesion or "demo").ljust(33, "-") if a.sesion else f"demo-{uuid.uuid4().hex}"
    cliente = boto3.client("bedrock-agentcore", region_name=a.region)
    print(f"Session: {sesion}\n")
    if a.mensaje:
        mostrar(invocar(cliente, arn, sesion, a.mensaje))
        return
    while True:
        try:
            texto = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if texto:
            mostrar(invocar(cliente, arn, sesion, texto))


if __name__ == "__main__":
    main()
