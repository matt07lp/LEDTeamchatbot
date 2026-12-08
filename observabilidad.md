# Traces and logs of the LED agent (Step 5)

## 1. One-time setup per AWS account: CloudWatch Transaction Search
CloudWatch console -> Application Signals (APM) -> **Transaction search** -> **Enable Transaction Search**
-> tick "ingest spans as structured logs" -> Save. Wait until it shows *Enabled*; spans can take about
10 minutes to become searchable.

## 2. What the code already does
- `requirements.txt` includes `aws-opentelemetry-distro` and `opentelemetry-instrumentation-langchain`.
  The first sends the traces to CloudWatch; the second makes LangChain emit spans (model calls, tool calls).
- Agents deployed on AgentCore Runtime are instrumented with OpenTelemetry automatically.
- `agentcore_app.py` writes one JSON log line per turn (`"event": "turn"`) with session, lead, tool names,
  latency, score and priority. It never logs the customer's text, name, email or phone. The same fields are
  added to the trace as `led.*` attributes.

## 3. Where to look (after deploying in step 6)
- **Traces:** CloudWatch -> Gen AI Observability -> Bedrock AgentCore -> your agent -> Sessions / Traces.
  Open one trace to see the model calls and each tool call (`led___evaluate_request`, ...) with timings.
- **Per-turn log line:** CloudWatch -> Logs Insights, log group of the runtime
  (`/aws/bedrock-agentcore/runtimes/<agent-id>-DEFAULT`):

      fields @timestamp, @message
      | filter @message like /"event": "turn"/
      | sort @timestamp desc
      | limit 50

## 4. Running locally with traces (optional)
    opentelemetry-instrument python agentcore_app.py
Without that command nothing changes: the tracing code is a no-op.

## 5. Permissions the Runtime's execution role will need (step 6)
- DynamoDB: GetItem, PutItem, UpdateItem, DeleteItem, Query, Scan on `led_*` tables
  (including `led_conversations`)
- `bedrock-agentcore:InvokeGateway` on the gateway
- Bedrock model invocation (inference profile) and CloudWatch Logs / X-Ray (the AgentCore toolkit
  adds these when it creates the role)

## 6. Conversation memory
`led_conversations` (key `session_id`) stores the full message history, including tool calls, so the agent
keeps the `lead_id` between turns. Items expire `CONVERSATION_TTL_DAYS` (default 7) days after the last
message. Create the table (and its TTL) with `python cargar_dynamodb.py --crear`; it is safe to rerun.
