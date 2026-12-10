"""Tests for the deployment helpers (no AWS needed).  Run:  pytest test_despliegue.py -v"""
import ast
import json
from pathlib import Path

import permisos_runtime as pr
import preparar_despliegue as pd
import probar_runtime as pb

AQUI = Path(__file__).parent


def test_deploy_folder_has_only_code(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1")          # must never be copied
    for n in pd.ARCHIVOS:
        (tmp_path / n).write_text("# x")
    destino = tmp_path / "out"
    archivos = pd.construir(destino, tmp_path)
    assert ".env" not in archivos and "requirements.txt" in archivos
    assert set(pd.ARCHIVOS) <= set(archivos)


def test_deploy_files_exist_and_modules_are_all_included():
    """Every local module imported by the deployed files must be in ARCHIVOS."""
    locales = {p.stem for p in AQUI.glob("*.py")}
    incluidos = {Path(n).stem for n in pd.ARCHIVOS}
    for nombre in pd.ARCHIVOS:
        arbol = ast.parse((AQUI / nombre).read_text())
        for nodo in ast.walk(arbol):
            mods = ([a.name for a in nodo.names] if isinstance(nodo, ast.Import)
                    else [nodo.module] if isinstance(nodo, ast.ImportFrom) and nodo.module else [])
            for m in mods:
                raiz = m.split(".")[0]
                if raiz in locales and raiz not in incluidos:
                    # modules that are only imported lazily in code paths we do not deploy
                    assert raiz in {"evaluar_agente"}, f"{nombre} imports {raiz}, missing from ARCHIVOS"


def test_runtime_env_only_whitelisted_and_forced_values():
    env = pd.variables_runtime({"LLM_PROVIDER": "google", "LED_STORAGE": "excel",
                                "BEDROCK_MODEL_ID": "us.anthropic.x", "GATEWAY_URL": "https://g/mcp",
                                "WHATSAPP_ACCESS_TOKEN": "SECRET", "GOOGLE_API_KEY": "SECRET"})
    assert env["LLM_PROVIDER"] == "bedrock" and env["LED_STORAGE"] == "dynamodb"
    assert "WHATSAPP_ACCESS_TOKEN" not in env and "GOOGLE_API_KEY" not in env
    cmd = pd.comando_launch(env)
    assert "--env BEDROCK_MODEL_ID=us.anthropic.x" in cmd and "SECRET" not in cmd


def test_policy_scopes_resources():
    p = pr.politica("us-east-2", "123456789012", "led_", "arn:aws:bedrock-agentcore:us-east-2:123456789012:gateway/g1")
    por_sid = {s["Sid"]: s for s in p["Statement"]}
    assert por_sid["LedTables"]["Resource"].endswith(":table/led_*")
    assert por_sid["LedGateway"]["Action"] == "bedrock-agentcore:InvokeGateway"
    assert por_sid["LedGateway"]["Resource"].endswith("gateway/g1")
    assert "dynamodb:DeleteItem" in por_sid["LedTables"]["Action"]   # conversations are deleted by reset


def test_role_and_arn_are_read_from_yaml(tmp_path):
    y = tmp_path / ".bedrock_agentcore.yaml"
    y.write_text("agents:\n  led_agent:\n    aws:\n      execution_role: arn:aws:iam::123456789012:role/service-role/AmazonBedrockAgentCoreSDKRuntime-us-east-2-abc\n"
                 "    bedrock_agentcore:\n      agent_arn: arn:aws:bedrock-agentcore:us-east-2:123456789012:runtime/led_agent-XYZ\n")
    assert pr.rol_desde_yaml(y) == "AmazonBedrockAgentCoreSDKRuntime-us-east-2-abc"
    assert pb.arn_desde_yaml(y).endswith("runtime/led_agent-XYZ")
    assert pr.rol_desde_yaml(tmp_path / "nada.yaml") is None


def test_web_policy_is_minimal_and_zip_has_the_page():
    import io
    import zipfile

    import desplegar_web as dw
    arn = "arn:aws:bedrock-agentcore:us-east-2:123456789012:runtime/led_agent-X"
    p = dw.politica("us-east-2", "123456789012", arn)
    por_sid = {s["Sid"]: s for s in p["Statement"]}
    assert por_sid["CallTheAgent"]["Resource"][0] == arn
    assert por_sid["ReadScores"]["Action"] == "dynamodb:GetItem"
    assert "dynamodb:Scan" not in json.dumps(p)                       # the public Lambda cannot scan tables
    assert set(zipfile.ZipFile(io.BytesIO(dw.zip_bytes())).namelist()) == set(dw.ARCHIVOS)
