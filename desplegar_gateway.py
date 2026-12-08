"""
desplegar_gateway.py - Creates (or updates) in YOUR AWS account:
    Lambda function  led-tools          (the 3 tools, reading/writing DynamoDB)
    IAM roles        led-tools-lambda-role, led-gateway-role
    AgentCore Gateway led-gateway       (MCP endpoint, IAM/SigV4 inbound auth)
    Gateway target   led                (the Lambda + tool_schema.json)

    python desplegar_gateway.py            # create / update everything, prints GATEWAY_URL
    python desplegar_gateway.py --borrar   # delete everything created here (not the DynamoDB tables)

It is safe to run again: existing pieces are updated, not duplicated. Run cargar_dynamodb.py first
(the tables must exist). Uses your AWS credentials and AWS_REGION from .env.
"""
import argparse
import json
import os
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

REGION = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
PREFIJO = os.getenv("LED_TABLE_PREFIX", "led_")
FUNCION, ROL_LAMBDA, ROL_GATEWAY = "led-tools", "led-tools-lambda-role", "led-gateway-role"
GATEWAY, TARGET = "led-gateway", "led"
AQUI = Path(__file__).parent

iam = boto3.client("iam")
lam = boto3.client("lambda", region_name=REGION)
ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
cuenta = boto3.client("sts").get_caller_identity()["Account"]


def log(msg):
    print(f"  {msg}")


def _confianza(servicio: str) -> str:
    return json.dumps({"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": servicio}, "Action": "sts:AssumeRole"}]})


def asegurar_rol(nombre: str, servicio: str, politica: dict, gestionada: str | None = None) -> str:
    try:
        arn = iam.get_role(RoleName=nombre)["Role"]["Arn"]
        log(f"role {nombre}: already exists")
    except iam.exceptions.NoSuchEntityException:
        arn = iam.create_role(RoleName=nombre, AssumeRolePolicyDocument=_confianza(servicio),
                              Description="LED agent")["Role"]["Arn"]
        log(f"role {nombre}: created")
        time.sleep(10)   # IAM propagation
    if gestionada:
        iam.attach_role_policy(RoleName=nombre, PolicyArn=gestionada)
    iam.put_role_policy(RoleName=nombre, PolicyName="led-permisos", PolicyDocument=json.dumps(politica))
    time.sleep(10)   # let the new permissions propagate before another service uses the role
    return arn


def desplegar_lambda(rol_arn: str) -> str:
    from construir_lambda import construir
    zip_bytes = construir().read_bytes()
    entorno = {"Variables": {"LED_STORAGE": "dynamodb", "LED_TABLE_PREFIX": PREFIJO,
                             "LED_TZ": os.getenv("LED_TZ", "America/Mexico_City")}}
    try:
        lam.get_function(FunctionName=FUNCION)
        lam.update_function_code(FunctionName=FUNCION, ZipFile=zip_bytes)
        lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCION)
        lam.update_function_configuration(FunctionName=FUNCION, Environment=entorno, Timeout=30)
        log(f"lambda {FUNCION}: code updated")
    except lam.exceptions.ResourceNotFoundException:
        for intento in range(6):   # the new role may not be assumable yet
            try:
                lam.create_function(FunctionName=FUNCION, Runtime="python3.13", Role=rol_arn,
                                    Handler="lambda_handler.lambda_handler", Code={"ZipFile": zip_bytes},
                                    Timeout=30, MemorySize=256, Environment=entorno)
                break
            except lam.exceptions.InvalidParameterValueException:
                if intento == 5:
                    raise
                time.sleep(5)
        lam.get_waiter("function_active_v2").wait(FunctionName=FUNCION)
        log(f"lambda {FUNCION}: created")
    return lam.get_function(FunctionName=FUNCION)["Configuration"]["FunctionArn"]


def _buscar_gateway() -> dict | None:
    for g in ctl.list_gateways().get("items", []):
        if g["name"] == GATEWAY:
            return g
    return None


def _esperar(obtener, ok="READY"):
    for _ in range(60):
        r = obtener()
        if r["status"] == ok:
            return r
        if "FAILED" in r["status"]:
            raise RuntimeError(f"Failed: {r.get('statusReasons') or r}")
        time.sleep(5)
    raise TimeoutError("Timed out waiting for the Gateway.")


def desplegar_gateway(lambda_arn: str, rol_gateway_arn: str) -> str:
    g = _buscar_gateway()
    if g:
        gid = g["gatewayId"]
        log(f"gateway {GATEWAY}: already exists")
    else:
        gid = ctl.create_gateway(name=GATEWAY, roleArn=rol_gateway_arn, protocolType="MCP",
                                 authorizerType="AWS_IAM",
                                 description="LED sales & rental tools")["gatewayId"]
        log(f"gateway {GATEWAY}: created")
    info = _esperar(lambda: ctl.get_gateway(gatewayIdentifier=gid))

    esquema = json.loads((AQUI / "tool_schema.json").read_text())
    config = {"mcp": {"lambda": {"lambdaArn": lambda_arn, "toolSchema": {"inlinePayload": esquema}}}}
    cred = [{"credentialProviderType": "GATEWAY_IAM_ROLE"}]
    existente = next((t for t in ctl.list_gateway_targets(gatewayIdentifier=gid).get("items", [])
                      if t["name"] == TARGET), None)

    def _con_reintentos(llamada):
        # IAM is eventually consistent: right after creating the role the Gateway may still
        # report "lacks permission to invoke Lambda". Retry for up to 2 minutes.
        for intento in range(12):
            try:
                return llamada()
            except ctl.exceptions.ValidationException as e:
                if "lacks permission" not in str(e) or intento == 11:
                    raise
                log("waiting for IAM permissions to propagate...")
                time.sleep(10)

    if existente:
        tid = existente["targetId"]
        _con_reintentos(lambda: ctl.update_gateway_target(
            gatewayIdentifier=gid, targetId=tid, name=TARGET, targetConfiguration=config,
            credentialProviderConfigurations=cred))
        log(f"target {TARGET}: updated")
    else:
        tid = _con_reintentos(lambda: ctl.create_gateway_target(
            gatewayIdentifier=gid, name=TARGET, targetConfiguration=config,
            credentialProviderConfigurations=cred))["targetId"]
        log(f"target {TARGET}: created")
    _esperar(lambda: ctl.get_gateway_target(gatewayIdentifier=gid, targetId=tid))
    return info["gatewayUrl"]


def crear():
    print(f"Account {cuenta}, region {REGION}")
    tablas = f"arn:aws:dynamodb:{REGION}:{cuenta}:table/{PREFIJO}*"
    rol_lambda = asegurar_rol(
        ROL_LAMBDA, "lambda.amazonaws.com",
        {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Resource": tablas, "Action": [
            "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
            "dynamodb:Query", "dynamodb:Scan"]}]},
        gestionada="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole")
    lambda_arn = desplegar_lambda(rol_lambda)
    rol_gateway = asegurar_rol(
        ROL_GATEWAY, "bedrock-agentcore.amazonaws.com",
        {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "lambda:InvokeFunction",
                                                 "Resource": lambda_arn}]})
    url = desplegar_gateway(lambda_arn, rol_gateway)
    print("\nDone. Add this line to your .env and restart the agent:\n")
    print(f"GATEWAY_URL={url}\n")
    print("(Your IAM user/role needs bedrock-agentcore:InvokeGateway on this gateway to call it.)")


def borrar():
    print(f"Deleting from account {cuenta}, region {REGION}")
    g = _buscar_gateway()
    if g:
        for t in ctl.list_gateway_targets(gatewayIdentifier=g["gatewayId"]).get("items", []):
            ctl.delete_gateway_target(gatewayIdentifier=g["gatewayId"], targetId=t["targetId"])
        time.sleep(10)
        ctl.delete_gateway(gatewayIdentifier=g["gatewayId"])
        log("gateway deleted")
    for paso in (lambda: lam.delete_function(FunctionName=FUNCION),):
        try:
            paso(); log("lambda deleted")
        except ClientError:
            pass
    for rol, gest in ((ROL_LAMBDA, "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"),
                      (ROL_GATEWAY, None)):
        try:
            if gest:
                iam.detach_role_policy(RoleName=rol, PolicyArn=gest)
            iam.delete_role_policy(RoleName=rol, PolicyName="led-permisos")
            iam.delete_role(RoleName=rol)
            log(f"role {rol} deleted")
        except ClientError:
            pass
    print("Done. The DynamoDB tables were NOT deleted.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--borrar", action="store_true", help="delete what this script created")
    borrar() if ap.parse_args().borrar else crear()
