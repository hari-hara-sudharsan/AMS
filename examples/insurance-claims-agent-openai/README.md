# Insurance Claims Agent — AEP Integration (raw AsyncOpenAI)

Operational claims-intake workload for AEP using raw `AsyncOpenAI`.

| Agent | Trigger | Rule |
|---|---|---|
| PolicyIntakeAgent | Long FNOL and coverage guidelines | prompt_compress |
| ClaimTriageAgent | Frontier model with high outcomes | model_downgrade |
| CoverageAnalysisAgent | Second frontier-model signal | model_downgrade |
| PolicyFAQAgent | Repeated paraphrased coverage questions | enable_cache |
| ClaimsBacklogAgent | Low-priority batch queue tags | batch_candidate |
| SubrogationReviewAgent | Batch tags plus omitted segment | batch_candidate, governance_gap |
| FraudReviewAgent | Multi-call self-critique loop | runaway_risk |
| Legacy compliance and reserve calls | Project-only metadata | untagged_spend |

## Run

```powershell
cd examples\insurance-claims-agent
uv run python run_workload.py
```

## Environment variables

- `AEP_GATEWAY_URL` or `LITELLM_URL`
- `LITELLM_MASTER_KEY`
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`
- `LANGFUSE_WAIT_SECS`

The runner uses `project="claims-intake"` and default tag `team="claims-ops"`, then sends workloads for `dev`, `test`, and `prod`.

## Threshold override variables

`PROMPT_COMPRESS_MIN_OBS`, `MODEL_DOWNGRADE_MIN_OBS`, `BATCH_MIN_COUNT`, `CACHE_MIN_VOLUME`, `RUNAWAY_TAIL_RATIO_T`, and `RUNAWAY_P99_ITER_N` are set to low local values when absent.

## Dashboard expectations

After telemetry is indexed and the action-item scheduler runs, the dashboard should show recommendations for prompt compression, model routing, semantic cache, batch processing, under-attributed spend, governance gap, and tail-risk control across the claims-intake project.
