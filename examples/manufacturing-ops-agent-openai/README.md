# Manufacturing Operations Agent — AEP Integration (LangGraph)

LangGraph workflow for plant incident response, quality inspection, downtime analysis, maintenance planning, and shift handoff.

```mermaid
graph LR
  intake --> quality_inspection --> downtime_analysis --> production_scheduler --> maintenance_plan --> shift_report
```

| Agent | AEP signal | Rule |
|---|---|---|
| maintenance-planner-agent | 16k-character SOP prompt | prompt_compress |
| downtime-analysis-agent | frontier model with high outcome | model_downgrade |
| production-scheduler-agent | second frontier-model feature | model_downgrade |
| safety-faq-agent | paraphrased repeated safety questions | enable_cache |
| shift-report-agent | `latency_tier=batch`, low priority | batch_candidate |
| compliance-log-agent | batch tags and omitted user segment | batch_candidate, governance_gap |
| quality-inspection-agent | segment-driven revision loop | runaway_risk |
| sensor and energy audit helpers | incomplete tags on bare OpenAI calls | untagged_spend |

## Metadata gotcha

LangChain `config={"metadata": ...}` stays inside LangChain callbacks and does not reach the LiteLLM proxy. Each node sends tags with `extra_body={"metadata": _meta()}`, where `_meta()` reads the active `ae.task()` context and calls `ae._baggage.build_metadata`.

## Run

```powershell
cd C:\Users\2504787\Desktop\projects\agent-economics-platform\examples\manufacturing-ops-agent
uv run python run_workload.py
```

Required routing variables can come from the repo root `.env` or `services\gateway\.env`: `AEP_GATEWAY_URL` or `LITELLM_URL`, `LITELLM_MASTER_KEY`, and optional Langfuse keys. The runner sets low local thresholds for `PROMPT_COMPRESS_MIN_OBS`, `MODEL_DOWNGRADE_MIN_OBS`, `BATCH_MIN_COUNT`, `CACHE_MIN_VOLUME`, `RUNAWAY_TAIL_RATIO_T`, and `RUNAWAY_P99_ITER_N` unless already provided.
