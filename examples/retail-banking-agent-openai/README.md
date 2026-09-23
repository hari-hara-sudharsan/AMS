# Retail Banking Agent — AEP Integration (raw AsyncOpenAI)

Operational retail-banking workload for AEP using raw `AsyncOpenAI`.

| Agent | Trigger | Rule |
|---|---|---|
| LoanApplicationAgent | Long underwriting policy and application facts | prompt_compress |
| FraudTriageAgent | Frontier model with high outcomes | model_downgrade |
| WealthAdvisoryAgent | Second frontier-model signal | model_downgrade |
| BankingFAQAgent | Repeated paraphrased banking questions | enable_cache |
| StatementSummaryAgent | Low-priority batch queue tags | batch_candidate |
| KycRefreshAgent | Batch tags plus omitted segment | batch_candidate, governance_gap |
| DisputeResolutionAgent | Multi-call self-critique loop | runaway_risk |
| Legacy sanctions and rate-monitoring calls | Project-only metadata | untagged_spend |

## Run

```powershell
cd examples\retail-banking-agent-openai
uv run python run_workload.py
```

## Environment variables

- `AEP_GATEWAY_URL` or `LITELLM_URL`
- `LITELLM_MASTER_KEY`
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`
- `LANGFUSE_WAIT_SECS`

The runner uses `project="retail-banking"` and default tag `team="digital-banking"`, then sends workloads for `dev`, `test`, and `prod`.

## Threshold override variables

`PROMPT_COMPRESS_MIN_OBS`, `MODEL_DOWNGRADE_MIN_OBS`, `BATCH_MIN_COUNT`, `CACHE_MIN_VOLUME`, `RUNAWAY_TAIL_RATIO_T`, and `RUNAWAY_P99_ITER_N` are set to low local values when absent.

## Dashboard expectations

After telemetry is indexed and the action-item scheduler runs, the dashboard should show recommendations for prompt compression, model routing, semantic cache, batch processing, under-attributed spend, governance gap, and tail-risk control across the retail-banking project.
