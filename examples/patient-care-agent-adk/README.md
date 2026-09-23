# Patient Care Agent — AEP Integration (Google ADK)

Google ADK patient-care workload for AEP. All clinical content is fictional and is not medical advice.

## Agents and action-item signals

| Agent | AEP feature | Signal |
|---|---|---|
| patient-intake-agent | patient-intake | prompt_compress from a 16,500-character intake protocol |
| discharge-summary-agent | discharge-summary | model_downgrade on `tier-high` with high outcomes |
| med-reconciliation-agent | med-reconciliation | second model_downgrade signal |
| symptom-faq-agent | symptom-faq | enable_cache through paraphrased repeated questions |
| coding-backlog-agent | coding-backlog | batch_candidate with `latency_tier=batch`, `priority=low` |
| referral-letter-agent | referral-letter | second batch_candidate plus missing `user_segment` governance gap |
| lab-result-agent | lab-result | runaway_risk via one task boundary and 2/3/4 deterministic revisions |
| chart audit and formulary check | none | untagged_spend through bare OpenAI calls with only `ae.project` |

## ADK notes

Verified from ADK docs because `google-adk` was not installed locally: `from google.adk.models.lite_llm import LiteLlm`, passed to `google.adk.agents.LlmAgent`; LiteLLM model strings use `openai/<model>`. This project sets `api_base` and `api_key` on `LiteLlm`. Programmatic execution uses `google.adk.runners.Runner`, `google.adk.sessions.InMemorySessionService`, and `google.genai.types.Content`.

Dynamic metadata uses AEP's shipped `ae.adk.instrument_model()` seam over `LiteLlm.llm_client.acompletion`, inside explicit `async with ae.task(...)` boundaries. `AepLiteLlm` is intentionally thin; the SDK wrapper reads the active task context at call time.

Lab-result p50/p99: outpatient runs 3 calls, inpatient 4, urgent-care 5 inside one task. In production scenario mix `[4, 3, 5]`, p50 is 4 and p99 is near 5, exceeding the configured `RUNAWAY_P99_ITER_N=2` workload override.

## Run

```powershell
uv run python run_workload.py
```

The runner loops through `dev`, `test`, and `prod`; production runs all three encounters, while the other environments run one lighter encounter.

## Environment variables

- `AEP_GATEWAY_URL` or `LITELLM_URL`
- `LITELLM_MASTER_KEY` (fallback `sk-patient-care`)
- `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`
- Optional threshold overrides: `PROMPT_COMPRESS_MIN_OBS`, `MODEL_DOWNGRADE_MIN_OBS`, `BATCH_MIN_COUNT`, `CACHE_MIN_VOLUME`, `RUNAWAY_TAIL_RATIO_T`, `RUNAWAY_P99_ITER_N`, `LANGFUSE_WAIT_SECS`
