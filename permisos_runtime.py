"""
permisos_runtime.py - Adds the permissions the deployed agent needs to its execution role.

    cd deploy_agente && python ../permisos_runtime.py          # reads the role from .bedrock_agentcore.yaml
    python permisos_runtime.py --rol NombreDelRol             # or give the role name yourself

Adds ONE inline policy ("led-agente") with:
  - DynamoDB on the led_* tables (data, scores and conversation memory)
  - bedrock-agentcore:InvokeGateway on the LED gateway (the tools)
  - Bedrock model invocation through inference profiles
Safe to run again (it replaces the same policy).
"""
import argparse
import json
import os
import re
from pathlib import Path


REGION = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-2"
PREFIJO = os.getenv("LED_TABLE_PREFIX", "led_")


def politica(region: str, cuenta: str, prefijo: str = "led_", gateway_arn: str | None = None) -> dict:
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "LedTables", "Effect": "Allow",
         "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem",
                    "dynamodb:DeleteItem", "dynamodb:Query", "dynamodb:Scan"],
         "Resource": f"arn:aws:dynamodb:{region}:{cuenta}:table/{prefijo}*"},
        {"Sid": "LedGateway", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeGateway",
         "Resource": gateway_arn or f"arn:aws:bedrock-agentcore:{region}:{cuenta}:gateway/*"},
        {"Sid": "BedrockModels", "Effect": "Allow",
         "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
         "Resource": ["arn:aws:bedrock:*::foundation-model/*",
                      f"arn:aws:bedrock:*:{cuenta}:inference-profile/*"]},
        {"Sid": "BedrockGuardrail", "Effect": "Allow", "Action": "bedrock:ApplyGuardrail",
         "Resource": f"arn:aws:bedrock:{region}:{cuenta}:guardrail/*"},
    ]}


def rol_desde_yaml(ruta: Path) -> str | None:
    """Role NAME from `.bedrock_agentcore.yaml` (line `execution_role: arn:aws:iam::...:role/Name`)."""
    if not ruta.exists():
        return None
    m = re.search(r"execution_role:\s*['\"]?arn:aws:iam::\d+:role/(?:[^/\s'\"]+/)*([^/\s'\"]+)", ruta.read_text())
    return m.group(1) if m else None


def main():
    import boto3
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--rol", help="execution role NAME (default: read from .bedrock_agentcore.yaml)")
    ap.add_argument("--region", default=REGION)
    a = ap.parse_args()
    rol = a.rol or rol_desde_yaml(Path(".bedrock_agentcore.yaml"))
    if not rol:
        raise SystemExit("Could not find the role. Run this inside deploy_agente/ after "
                         "`agentcore launch`, or pass --rol <role name>.")
    cuenta = boto3.client("sts").get_caller_identity()["Account"]
    gateway_arn = None
    try:
        ctl = boto3.client("bedrock-agentcore-control", region_name=a.region)
        g = next((g for g in ctl.list_gateways().get("items", []) if g["name"] == "led-gateway"), None)
        if g:
            gateway_arn = ctl.get_gateway(gatewayIdentifier=g["gatewayId"]).get("gatewayArn")
    except Exception as e:
        print(f"  (could not look up the gateway, using a wildcard: {e})")
    boto3.client("iam").put_role_policy(RoleName=rol, PolicyName="led-agente",
                                        PolicyDocument=json.dumps(politica(a.region, cuenta, PREFIJO, gateway_arn)))
    print(f"Policy 'led-agente' attached to role {rol}\n  gateway: {gateway_arn or 'any in the account'}")


if __name__ == "__main__":
    main()
