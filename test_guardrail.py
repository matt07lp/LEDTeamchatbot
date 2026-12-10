"""Guardrail tests: versioning logic (fake Bedrock client) and wiring (config, env, IAM). No AWS."""
import importlib

import pytest

import crear_guardrail as cg


class FakeBedrock:
    def __init__(self):
        self.g = {}          # id -> {"name":..., "defn":..., "versions": [ {version, description} ]}
        self.llamadas = []

    def list_guardrails(self, guardrailIdentifier=None, nextToken=None):
        if guardrailIdentifier:
            g = self.g[guardrailIdentifier]
            borrador = [{"id": guardrailIdentifier, "name": g["name"], "version": "DRAFT"}]
            return {"guardrails": borrador + [dict(v, id=guardrailIdentifier) for v in g["versions"]]}
        return {"guardrails": [{"id": i, "name": g["name"], "version": "DRAFT"} for i, g in self.g.items()]}

    def create_guardrail(self, **kw):
        self.llamadas.append("create")
        gid = f"gr{len(self.g) + 1}"
        self.g[gid] = {"name": kw["name"], "defn": kw, "versions": []}
        return {"guardrailId": gid, "version": "DRAFT"}

    def update_guardrail(self, guardrailIdentifier, **kw):
        self.llamadas.append("update")
        self.g[guardrailIdentifier]["defn"] = kw
        return {"guardrailId": guardrailIdentifier}

    def create_guardrail_version(self, guardrailIdentifier, description="", **kw):
        self.llamadas.append("version")
        vs = self.g[guardrailIdentifier]["versions"]
        v = str(len(vs) + 1)
        vs.append({"version": v, "description": description})
        return {"guardrailId": guardrailIdentifier, "version": v}


def test_first_run_creates_guardrail_and_version_1():
    c = FakeBedrock()
    gid, v, nueva = cg.publicar(c)
    assert (v, nueva) == ("1", True) and c.llamadas == ["create", "version"]


def test_same_definition_does_not_publish_another_version():
    c = FakeBedrock()
    cg.publicar(c)
    gid, v, nueva = cg.publicar(c)
    assert (v, nueva) == ("1", False)
    assert c.llamadas.count("version") == 1


def test_changed_definition_publishes_next_version():
    c = FakeBedrock()
    cg.publicar(c)
    d = cg.definicion()
    d["blockedInputMessaging"] = "otro mensaje"
    _, v, nueva = cg.publicar(c, d)
    assert (v, nueva) == ("2", True)


def test_definition_is_valid_for_the_api():
    d = cg.definicion()
    filtros = {f["type"]: f for f in d["contentPolicyConfig"]["filtersConfig"]}
    assert filtros["PROMPT_ATTACK"]["outputStrength"] == "NONE"      # the API requires NONE on output
    for t in d["topicPolicyConfig"]["topicsConfig"]:
        assert len(t["definition"]) <= 200 and all(len(e) <= 100 for e in t["examples"])
    tipos = {p["type"] for p in d["sensitiveInformationPolicyConfig"]["piiEntitiesConfig"]}
    assert not tipos & {"EMAIL", "PHONE", "NAME"}                    # leads need name/email/phone


def test_hash_changes_with_definition():
    d = cg.definicion()
    h = cg.huella(d)
    d["blockedInputMessaging"] = "x"
    assert cg.huella(d) != h


def _config(monkeypatch, **env):
    # "" and not delenv: config.py reloads the real .env, which does not override variables that already exist
    for k in ("BEDROCK_GUARDRAIL_ID", "BEDROCK_GUARDRAIL_VERSION"):
        monkeypatch.setenv(k, "")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import config
    return importlib.reload(config)


def test_config_without_guardrail_is_none(monkeypatch):
    assert _config(monkeypatch).guardrail_config() is None


def test_config_with_id_and_version(monkeypatch):
    cfg = _config(monkeypatch, BEDROCK_GUARDRAIL_ID="abc123", BEDROCK_GUARDRAIL_VERSION="3")
    assert cfg.guardrail_config() == {"guardrailIdentifier": "abc123", "guardrailVersion": "3", "trace": "enabled"}


def test_config_refuses_id_without_version(monkeypatch):
    cfg = _config(monkeypatch, BEDROCK_GUARDRAIL_ID="abc123")
    with pytest.raises(RuntimeError, match="BEDROCK_GUARDRAIL_VERSION"):
        cfg.guardrail_config()


def test_runtime_env_and_iam_include_the_guardrail():
    import permisos_runtime as pr
    import preparar_despliegue as pd
    env = pd.variables_runtime({"BEDROCK_GUARDRAIL_ID": "abc123", "BEDROCK_GUARDRAIL_VERSION": "3",
                                "WHATSAPP_ACCESS_TOKEN": "secret"})
    assert env["BEDROCK_GUARDRAIL_ID"] == "abc123" and env["BEDROCK_GUARDRAIL_VERSION"] == "3"
    assert "WHATSAPP_ACCESS_TOKEN" not in env
    st = {s["Sid"]: s for s in pr.politica("us-east-2", "123456789012")["Statement"]}
    assert st["BedrockGuardrail"]["Action"] == "bedrock:ApplyGuardrail"
    assert st["BedrockGuardrail"]["Resource"] == "arn:aws:bedrock:us-east-2:123456789012:guardrail/*"
