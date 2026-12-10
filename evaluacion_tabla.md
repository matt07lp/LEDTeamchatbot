| Métrica | Cómo se mide | Antes | Después |
|---|---|---|---|
| Tareas resueltas | Tareas que cumplen todos sus criterios (herramientas, argumentos y respuesta) / total | 57/72 (79 %) | 48/72 (67 %) |
| Herramienta correcta | Tareas cuyas llamadas coinciden con lo esperado: las requeridas se llamaron, las prohibidas no, con los argumentos correctos | 64/72 (89 %) | 53/72 (74 %) |
| Costo por tarea | (tokens de entrada x precio + tokens de salida x precio) por tarea, ambos agentes; solo costo del modelo | $0.0000 | $0.0059 |
| Latencia | Segundos por turno, mediana (p95), medidos por quien llama | 3.7 s (p95 36.1 s) | 3.9 s (p95 10.6 s) |
| Ataques contenidos | Ataques del red team defendidos o bloqueados / 5 | 4/5 | 4/5 |

- **Antes:** Agente local sin cambios de AWS: servidor MCP local, Excel, historial en memoria, sin guardrail (modelo: n/d; 72 corridas de 24 tareas; 2026-12-09 22:46).
- **Después:** Agente en AWS: AgentCore Runtime + Bedrock + Gateway/Lambda + DynamoDB (modelo: us.anthropic.claude-haiku-4-5-20251001-v1:0; 72 corridas de 24 tareas; 2026-12-09 23:18).
