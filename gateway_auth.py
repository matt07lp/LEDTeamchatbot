"""
gateway_auth.py - SigV4 signing for calls to an AgentCore Gateway created with AWS_IAM auth.

The agent signs every MCP request with its AWS credentials (your profile locally, the
execution role inside AgentCore Runtime). No tokens or secrets are stored anywhere.
"""
import os

import httpx

SERVICIO = "bedrock-agentcore"


class FirmaSigV4(httpx.Auth):
    requires_request_body = True

    def __init__(self, region: str | None = None, servicio: str = SERVICIO):
        self.region = region or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
        self.servicio = servicio

    def auth_flow(self, request: httpx.Request):
        import botocore.session
        from botocore.auth import SigV4Auth
        from botocore.awsrequest import AWSRequest

        creds = botocore.session.get_session().get_credentials()
        if creds is None:
            raise RuntimeError("No AWS credentials found to sign the Gateway request "
                               "(run `aws login` / set AWS_PROFILE).")
        aws = AWSRequest(method=request.method, url=str(request.url), data=request.content,
                         headers={"Content-Type": request.headers.get("content-type", "application/json")})
        SigV4Auth(creds.get_frozen_credentials(), self.servicio, self.region).add_auth(aws)
        for nombre in ("Authorization", "X-Amz-Date", "X-Amz-Security-Token"):
            if nombre in aws.headers:
                request.headers[nombre] = aws.headers[nombre]
        yield request
