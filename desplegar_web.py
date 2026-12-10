"""
desplegar_web.py - Publishes the web front end on a public HTTPS URL (Lambda Function URL).

    python desplegar_web.py                 # create / update; prints the public URL
    python desplegar_web.py --arn <ARN>     # runtime ARN (default: deploy_agente/.bedrock_agentcore.yaml)
    python desplegar_web.py --borrar        # remove everything created here

Creates: IAM role led-web-role, Lambda led-web (web_lambda.py + demo.html) and its Function URL.
Needs the agent already deployed (agentcore launch) and the tables created (cargar_dynamodb.py --crear).
Safe to run again: it updates the existing function.

Public means ANYONE with the link can chat with the agent (and create leads in your tables), so it is
capped: WEB_MAX_PER_HOUR requests per hour (default 300) and a low reserved concurrency. Delete it with
--borrar after your presentation, and consider an AWS Budgets alert.
"""
import argparse
import io
import json
import os
import time
import zipfile
from pathlib import Path

AQUI = Path(__file__).parent
FUNCION, ROL = "led-web", "led-web-role"
ARCHIVOS = ["web_lambda.py", "almacen_dynamo.py", "demo.html"]
BASICA = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"


def zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre in ARCHIVOS:
            z.write(AQUI / nombre, nombre)
    return buf.getvalue()


def politica(region: str, cuenta: str, runtime_arn: str, prefijo: str = "led_") -> dict:
    tabla = lambda n: f"arn:aws:dynamodb:{region}:{cuenta}:table/{prefijo}{n}"
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "CallTheAgent", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeAgentRuntime",
         "Resource": [runtime_arn, runtime_arn + "/runtime-endpoint/*"]},
        {"Sid": "SessionState", "Effect": "Allow",
         "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"],
         "Resource": tabla("conversations")},
        {"Sid": "ReadScores", "Effect": "Allow", "Action": "dynamodb:GetItem", "Resource": tabla("scores")},
    ]}


def _arn(arg: str | None) -> str:
    if arg:
        return arg
    from probar_runtime import arn_desde_yaml
    for ruta in ("deploy_agente/.bedrock_agentcore.yaml", ".bedrock_agentcore.yaml"):
        arn = arn_desde_yaml(AQUI / ruta) or arn_desde_yaml(Path(ruta))
        if arn:
            return arn
    raise SystemExit("Runtime ARN not found. Pass --arn or run `agentcore launch` first.")


def main():
    import boto3
    from botocore.exceptions import ClientError
    try:
        from dotenv import load_dotenv
        load_dotenv(AQUI / ".env")
    except ImportError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--arn")
    ap.add_argument("--borrar", action="store_true")
    a = ap.parse_args()

    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-2"
    prefijo = os.getenv("LED_TABLE_PREFIX", "led_")
    iam, lam = boto3.client("iam"), boto3.client("lambda", region_name=region)
    cuenta = boto3.client("sts").get_caller_identity()["Account"]
    print(f"Account {cuenta}, region {region}")

    if a.borrar:
        for paso, texto in ((lambda: lam.delete_function_url_config(FunctionName=FUNCION), "function URL"),
                            (lambda: lam.delete_function(FunctionName=FUNCION), "lambda")):
            try:
                paso(); print(f"  {texto} deleted")
            except ClientError:
                pass
        try:
            iam.detach_role_policy(RoleName=ROL, PolicyArn=BASICA)
            iam.delete_role_policy(RoleName=ROL, PolicyName="led-web")
            iam.delete_role(RoleName=ROL); print("  role deleted")
        except ClientError:
            pass
        print("Done. The agent, Gateway and tables were NOT deleted.")
        return

    runtime_arn = _arn(a.arn)
    trust = json.dumps({"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]})
    try:
        rol_arn = iam.get_role(RoleName=ROL)["Role"]["Arn"]
    except iam.exceptions.NoSuchEntityException:
        rol_arn = iam.create_role(RoleName=ROL, AssumeRolePolicyDocument=trust)["Role"]["Arn"]
        print("  role created")
    iam.attach_role_policy(RoleName=ROL, PolicyArn=BASICA)
    iam.put_role_policy(RoleName=ROL, PolicyName="led-web",
                        PolicyDocument=json.dumps(politica(region, cuenta, runtime_arn, prefijo)))
    time.sleep(10)   # IAM propagation

    entorno = {"Variables": {"RUNTIME_ARN": runtime_arn, "LED_STORAGE": "dynamodb", "LED_TABLE_PREFIX": prefijo,
                             "WEB_MAX_PER_HOUR": os.getenv("WEB_MAX_PER_HOUR", "300")}}
    codigo = zip_bytes()
    try:
        lam.get_function(FunctionName=FUNCION)
        lam.update_function_code(FunctionName=FUNCION, ZipFile=codigo)
        lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCION)
        lam.update_function_configuration(FunctionName=FUNCION, Environment=entorno, Timeout=90)
        print("  lambda updated")
    except lam.exceptions.ResourceNotFoundException:
        for intento in range(6):
            try:
                lam.create_function(FunctionName=FUNCION, Runtime="python3.13", Role=rol_arn,
                                    Handler="web_lambda.handler", Code={"ZipFile": codigo},
                                    Timeout=90, MemorySize=256, Environment=entorno)
                break
            except lam.exceptions.InvalidParameterValueException:
                if intento == 5:
                    raise
                time.sleep(5)
        lam.get_waiter("function_active_v2").wait(FunctionName=FUNCION)
        print("  lambda created")

    try:   # cap the cost of a public endpoint; may fail on new accounts with a low concurrency quota
        lam.put_function_concurrency(FunctionName=FUNCION, ReservedConcurrentExecutions=5)
    except ClientError as e:
        print(f"  (could not reserve concurrency, continuing: {e.response['Error']['Message'][:90]})")

    try:
        url = lam.get_function_url_config(FunctionName=FUNCION)["FunctionUrl"]
    except lam.exceptions.ResourceNotFoundException:
        url = lam.create_function_url_config(FunctionName=FUNCION, AuthType="NONE")["FunctionUrl"]
    # A public Function URL needs BOTH permissions (AWS requirement since late 2025).
    for sid, accion, extra in (("public-url", "lambda:InvokeFunctionUrl", {"FunctionUrlAuthType": "NONE"}),
                               ("public-invoke", "lambda:InvokeFunction", {"InvokedViaFunctionUrl": True})):
        try:
            lam.add_permission(FunctionName=FUNCION, StatementId=sid, Action=accion, Principal="*", **extra)
        except lam.exceptions.ResourceConflictException:
            pass
        except TypeError:
            print("  Your boto3 is old: run  python -m pip install -U boto3  and run this script again.")
            raise
    print(f"\nDone. Public URL (share this link):\n\n  {url}\n")
    print("Delete it after the presentation with:  python desplegar_web.py --borrar")


if __name__ == "__main__":
    main()
