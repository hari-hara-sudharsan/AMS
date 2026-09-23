'use client';

/**
 * Per-lever optimization insight: the 'why this action item exists' panel.
 *
 * Extracted from ActionItemModal (ADR-0010 Phase 4). Receives everything it
 * needs via the `item` prop -- no context.
 */
import { BATCH_API_DISCOUNT, costPerCall, fmtCost, inputCostPerToken, modelLabel } from '@/lib/modelPricing';
import { type ActionItemDetailResponse } from '@/lib/types';
import { INTERNAL_KEYS, annualCallVolume, effectiveSavingsBand, pct, tokenStr } from '../lib/payload';
import type { CompressPreview } from '../types';
import { PayloadTable } from './PayloadTable';
import { PromptPreview } from './PromptPreview';
import { StatCard } from './StatCard';

export function OptimizationInsight({ item }: { item: ActionItemDetailResponse }) {
  const p = (item.payload ?? {}) as Record<string, unknown>;
  const scope = (item.scope ?? {}) as Record<string, string>;
  const feature = scope.feature ?? scope.agent_name ?? 'this feature';
  const num = (v: unknown): number | null => (typeof v === 'number' ? v : null);

  // ── Batch Candidate ──
  if (item.kind === 'batch_candidate') {
    const count = num(p.count);
    const usecase = typeof p.usecase === 'string' ? p.usecase : null;

    // Model and token data — may not be present in all batch_candidate items
    // (the rule currently does not store them); fall back gracefully.
    const rawModel = typeof p.current_model === 'string' ? p.current_model
      : typeof p.model === 'string' ? p.model : null;
    const rawInput = num(p.mean_input_tokens) ?? 0;
    const rawOutput = num(p.mean_output_tokens) ?? 0;
    const effectiveModel = rawModel;
    const meanInput = rawInput > 10 ? rawInput : 800;
    const meanOutput = rawOutput > 10 ? rawOutput : 300;
    const currentCostPerCall = costPerCall(effectiveModel, meanInput, meanOutput);
    const batchCostPerCall = currentCostPerCall != null ? currentCostPerCall * BATCH_API_DISCOUNT : null;
    const annualVolume = annualCallVolume(p);
    const currentCostYr = currentCostPerCall != null ? currentCostPerCall * annualVolume : null;
    const batchCostYr = batchCostPerCall != null ? batchCostPerCall * annualVolume : null;
    const savingsPerYr = (currentCostYr != null && batchCostYr != null)
      ? currentCostYr - batchCostYr : null;
    // Flag whether token/model data came from payload or is estimated
    const isEstimated = !rawModel || rawInput <= 10 || rawOutput <= 10;

    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          Calls to <span className="font-semibold">&ldquo;{feature}&rdquo;</span> are non-time-sensitive and can be
          deferred to a <span className="font-semibold text-slate-800">batch API endpoint</span> — typically
          50% cheaper than synchronous calls with no quality difference.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {count != null && (
            <StatCard label="Batchable calls detected" value={count.toLocaleString()} sub="in evaluation window" />
          )}
          {usecase != null && (
            <StatCard label="Use case" value={usecase} sub="identified workload" />
          )}
        </div>
        {/* Before / After pricing — hidden when the model is unknown to the pricing registry */}
        {currentCostYr != null && batchCostYr != null ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {/* BEFORE column */}
            <div className="flex flex-col gap-2">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Before</span>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Model</p>
                <p className="text-sm font-bold text-slate-800 leading-tight">{modelLabel(effectiveModel)}</p>
                <p className="text-[11px] text-slate-400 mt-0.5">synchronous{isEstimated ? ' · est.' : ''}</p>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Cost / year</p>
                <p className="text-sm font-bold text-slate-800 leading-tight">{fmtCost(currentCostYr)}</p>
                {isEstimated && <p className="text-[10px] text-slate-400 mt-0.5">estimated ({meanInput}/{meanOutput} tok)</p>}
              </div>
            </div>
            {/* AFTER column */}
            <div className="flex flex-col gap-2">
              <span className="text-[10px] font-bold text-emerald-500 uppercase tracking-widest">After</span>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
                <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Model</p>
                <p className="text-sm font-bold text-emerald-700 leading-tight">{modelLabel(effectiveModel)}</p>
                <p className="text-[11px] text-slate-400 mt-0.5">batch endpoint</p>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
                <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Cost / year</p>
                <p className="text-sm font-bold text-emerald-700 leading-tight">{fmtCost(batchCostYr)}</p>
                {savingsPerYr != null && (
                  <p className="text-[11px] text-emerald-600 mt-0.5">saves {fmtCost(savingsPerYr)}/yr</p>
                )}
              </div>
            </div>
          </div>
        ) : null}
        <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-3">
          <p className="text-xs font-semibold text-blue-700 mb-1">What to do</p>
          <p className="text-xs text-blue-800 leading-relaxed">
            Route these calls through the batch endpoint instead of the synchronous API.
            No model or prompt changes needed — only the API call path changes.
          </p>
        </div>
      </div>
    );
  }

  // ── Semantic Caching ──
  if (item.kind === 'enable_cache') {
    const repeat = num(p.repeated_intent_rate);
    const sample = num(p.sample_size);
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          {repeat != null && (
            <>About <span className="font-semibold text-slate-800">{pct(repeat)}</span> of requests to{' '}
            <span className="font-semibold">&ldquo;{feature}&rdquo;</span> ask the same thing in different words. </>
          )}
          Turning on <span className="font-semibold text-slate-800">semantic caching</span> reuses the previous
          answer for those repeated questions instead of paying for a brand-new model call each time —
          lower cost and faster replies, with no change to answer quality.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {repeat != null && <StatCard label="Repeated questions" value={pct(repeat)} sub="asked the same way" />}
          {sample != null && <StatCard label="Based on" value={sample.toLocaleString()} sub="recent requests" />}
        </div>
        <p className="text-xs text-slate-500">
          How it works: when a new prompt is ≥92% similar to one already answered, the saved answer is returned
          instantly. Only near-identical requests are matched, so quality is preserved.
        </p>
      </div>
    );
  }

  // ── Prompt Compression ──
  if (item.kind === 'prompt_compress') {
    const sys = (p.compressed_system_preview ?? null) as CompressPreview | null;
    const usr = (p.compressed_user_preview ?? null) as CompressPreview | null;
    const preview = (sys && sys.compressed_text) ? sys : (usr && usr.compressed_text ? usr : null);
    const meanTokens = num(p.mean_input_tokens);
    const before = preview ? num(preview.original_tokens) : null;
    const after = preview ? num(preview.compressed_tokens) : null;
    const originalText = sys?.original_text ?? null;

    const modelName = typeof p.model_name === 'string' ? p.model_name : null;
    const costPerTok = inputCostPerToken(modelName);
    const tokenDelta = (before != null && after != null) ? before - after : null;
    // Full-call tokens = system prompt + mean user-message tokens, using the SAME
    // user-token estimate on both sides so before/after are directly comparable.
    // meanTokens is averaged over the trailing window and can lag behind a freshly
    // changed (larger) system prompt, so clamp user tokens at 0 rather than letting
    // a stale mean drag the before-side below the current system prompt size.
    const meanUserTokens = (meanTokens != null && before != null)
      ? Math.max(0, meanTokens - before)
      : null;
    const fullCallTokensBefore = (before != null && meanUserTokens != null)
      ? before + meanUserTokens
      : meanTokens;
    const fullCallTokensAfter = (after != null && meanUserTokens != null)
      ? after + meanUserTokens
      : null;
    // Cost per year — input-token cost only (output tokens are unchanged
    // by compression, so the delta is exact). Uses the same annual-volume basis
    // as every other lever (batch_candidate, model_downgrade) and effectiveSavingsMo.
    const annualVolume = annualCallVolume(p);
    const costBefore = (costPerTok != null && fullCallTokensBefore != null) ? fullCallTokensBefore * costPerTok * annualVolume : null;
    const costAfter  = (costPerTok != null && fullCallTokensAfter  != null) ? fullCallTokensAfter  * costPerTok * annualVolume : null;

    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          Prompts sent to <span className="font-semibold">&ldquo;{feature}&rdquo;</span> are long
          {fullCallTokensBefore != null && <> (about <span className="font-semibold text-slate-800">{tokenStr(fullCallTokensBefore)}</span> each)</>}.
          {' '}<span className="font-semibold text-slate-800">Prompt compression</span> removes wording the model
          doesn&rsquo;t need, so every call costs less while keeping the same meaning.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {/* BEFORE column */}
          <div className="space-y-2">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Before</span>
            <StatCard label="System prompt" value={before != null ? before.toLocaleString() : '—'} sub="tokens" />
            <StatCard label="Cost/year" value={costBefore != null ? fmtCost(costBefore) : '—'} sub={modelName ? modelLabel(modelName) : 'model unknown'} />
            {originalText && <PromptPreview label="Original prompt" text={originalText} tone="before" />}
          </div>
          {/* AFTER column */}
          <div className="space-y-2">
            <span className="text-[10px] font-bold text-emerald-500 uppercase tracking-widest">After</span>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">System prompt</p>
              <p className="text-lg font-bold text-emerald-700 leading-tight">{after != null ? after.toLocaleString() : '—'}</p>
              {tokenDelta != null && <p className="text-[11px] text-emerald-600 mt-0.5">−{tokenDelta.toLocaleString()} tokens saved</p>}
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Cost/year</p>
              <p className="text-lg font-bold text-emerald-700 leading-tight">{costAfter != null ? fmtCost(costAfter) : '—'}</p>
              <p className="text-[10px] text-slate-400 mt-0.5">{modelName ? modelLabel(modelName) : 'model unknown'}</p>
            </div>
            {preview?.compressed_text ? (
              <PromptPreview label="Compressed prompt" text={preview.compressed_text} tone="after" />
            ) : (
              <p className="text-xs text-amber-600">
                Live prompt preview wasn&rsquo;t available when this was detected (compressor offline).
                The optimization still applies — re-run detection to capture a before/after sample.
              </p>
            )}
          </div>
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before this can be applied.
        </p>
      </div>
    );
  }

  // ── Model Routing / Downgrade ──
  if (item.kind === 'model_downgrade') {
    const labelFor = (m: string | null) => modelLabel(m);
    const routing = (p.routing_update ?? {}) as Record<string, unknown>;
    const currentModel = (typeof p.current_model === 'string' && p.current_model) ? p.current_model
      : (typeof routing.from === 'string' && routing.from) ? routing.from : null;
    const candidateModel = (typeof p.candidate_model === 'string' && p.candidate_model) ? p.candidate_model
      : (typeof routing.to === 'string' && routing.to) ? routing.to : null;
    const rawInput = num(p.mean_input_tokens) ?? 0;
    const rawOutput = num(p.mean_output_tokens) ?? 0;
    const meanInput = rawInput > 10 ? rawInput : 800;
    const meanOutput = rawOutput > 10 ? rawOutput : 300;
    const frontierShare = num(p.frontier_share);
    const sample = num(p.sample_size);

    const currentCost = costPerCall(currentModel, meanInput, meanOutput);
    const candidateCost = costPerCall(candidateModel, meanInput, meanOutput);
    const savingsPerCall = (currentCost != null && candidateCost != null) ? Math.max(0, currentCost - candidateCost) : null;
    // Annual savings, using the rule's observed calls_per_day where available.
    const annualVolume = annualCallVolume(p);
    const savingsYr = savingsPerCall != null ? savingsPerCall * annualVolume : null;
    // Scale the engine's uncertainty band into annual units.
    const band = effectiveSavingsBand(item);
    const bandYrL = savingsYr != null && band.mid > 0 ? savingsYr * band.low / band.mid : (savingsYr != null ? savingsYr * 0.6 : null);
    const bandYrH = savingsYr != null && band.mid > 0 ? savingsYr * band.high / band.mid : (savingsYr != null ? savingsYr * 1.4 : null);

    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          <span className="font-semibold">&ldquo;{feature}&rdquo;</span> is using a frontier model for{' '}
          {frontierShare != null && <><span className="font-semibold text-slate-800">{pct(frontierShare)}</span> of calls. </>}
          Routing to a more efficient model delivers similar quality at a fraction of the cost.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {/* BEFORE column */}
          <div className="flex flex-col gap-2">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Before</span>
            <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Model</p>
              <p className="text-sm font-bold text-slate-800 leading-tight">{labelFor(currentModel)}</p>
              <p className="text-[11px] text-slate-400 mt-0.5">current</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Cost / year</p>
              <p className="text-sm font-bold text-slate-800 leading-tight">{currentCost != null ? fmtCost(currentCost * annualVolume) : '—'}</p>
              <p className="text-[11px] text-slate-400 mt-0.5">{labelFor(currentModel)}</p>
            </div>
          </div>
          {/* AFTER column */}
          <div className="flex flex-col gap-2">
            <span className="text-[10px] font-bold text-emerald-500 uppercase tracking-widest">After</span>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Model</p>
              <p className="text-sm font-bold text-emerald-700 leading-tight">{labelFor(candidateModel)}</p>
              {sample != null && <p className="text-[11px] text-slate-400 mt-0.5">from {sample.toLocaleString()} samples</p>}
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase tracking-wider mb-0.5">Cost / year</p>
              <p className="text-sm font-bold text-emerald-700 leading-tight">{candidateCost != null ? fmtCost(candidateCost * annualVolume) : '—'}</p>
              {savingsPerCall != null && <p className="text-[11px] text-emerald-600 mt-0.5">saves {fmtCost(savingsPerCall * annualVolume)}/yr</p>}
            </div>
          </div>
        </div>
        {savingsYr != null && savingsYr > 0 && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3">
            <div className="flex items-center gap-3">
              <span className="text-2xl font-bold text-emerald-700">{fmtCost(savingsYr)}</span>
              <span className="text-sm text-emerald-600">estimated savings per year (point estimate)</span>
            </div>
            {bandYrL != null && bandYrH != null && (
              <p className="text-[11px] text-emerald-600/80 mt-1">
                range {fmtCost(bandYrL)}–{fmtCost(bandYrH)}/yr · based on mean token counts
              </p>
            )}
          </div>
        )}
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before this routing change can be applied.
        </p>
      </div>
    );
  }

  // ── Untagged Spend ──
  if (item.kind === 'untagged_spend') {
    const untaggedCalls = num(p.untagged_calls) ?? 0;
    const totalCalls = num(p.total_calls) ?? 0;
    const untaggedCost = num(p.untagged_cost_usd);
    const untaggedShare = num(p.untagged_share);
    const callPct = totalCalls > 0 ? `${Math.round((untaggedCalls / totalCalls) * 100)}%` : '—';

    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          Some LLM calls in this project are reaching the gateway{' '}
          <span className="font-semibold text-slate-800">without full attribution tags</span>.
          Without <span className="font-mono text-xs bg-slate-100 px-1 rounded">ae.feature</span>,{' '}
          <span className="font-mono text-xs bg-slate-100 px-1 rounded">ae.team</span>, or{' '}
          <span className="font-mono text-xs bg-slate-100 px-1 rounded">ae.agent_name</span>,
          those calls cannot be attributed to a feature or team — making cost allocation and optimization impossible.
        </p>
        <div className="grid grid-cols-3 gap-2">
          <StatCard
            label="Unattributed calls"
            value={`${untaggedCalls} of ${totalCalls}`}
            sub={`${callPct} of traffic`}
          />
          {untaggedCost != null && (
            <StatCard
              label="Untracked spend"
              value={`$${untaggedCost.toFixed(4)}`}
              sub="in evaluation window"
            />
          )}
          {untaggedShare != null && (
            <StatCard
              label="Attribution gap"
              value={pct(untaggedShare)}
              sub="by call volume"
            />
          )}
        </div>
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
          <p className="text-xs font-semibold text-amber-700 mb-1">What to do</p>
          <p className="text-xs text-amber-800 leading-relaxed">
            Find the LLM calls not wrapped with <span className="font-mono bg-amber-100 px-0.5 rounded">ae.task()</span> or{' '}
            <span className="font-mono bg-amber-100 px-0.5 rounded">ae.instrument()</span> and add the missing tags.
            Each call should carry at minimum <span className="font-mono bg-amber-100 px-0.5 rounded">ae.feature</span> and{' '}
            <span className="font-mono bg-amber-100 px-0.5 rounded">ae.agent_name</span>.
          </p>
        </div>
      </div>
    );
  }

  // ── Reasoning Effort Tuning ──
  if (item.kind === 'reasoning_effort_tuning') {
    const share = num(p.reasoning_token_share);
    const meanTokens = num(p.mean_reasoning_tokens);
    const sample = num(p.sample_size);
    const routing = (p.routing_update ?? {}) as Record<string, unknown>;
    const effortFrom = typeof routing.effort_from === 'string' ? routing.effort_from : 'high';
    const effortTo = typeof routing.effort_to === 'string' ? routing.effort_to : 'medium';
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          {share != null && (
            <>Reasoning tokens make up <span className="font-semibold text-slate-800">{pct(share)}</span> of the
            output for <span className="font-semibold">&ldquo;{feature}&rdquo;</span>. </>
          )}
          That suggests the model is spending more &ldquo;thinking&rdquo; effort than this task needs.
          Dropping the reasoning-effort tier from <span className="font-semibold">{effortFrom}</span> to{' '}
          <span className="font-semibold text-emerald-700">{effortTo}</span> cuts reasoning-token spend while
          keeping the same model and prompt.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {meanTokens != null && (
            <StatCard label="Mean reasoning tokens" value={Math.round(meanTokens).toLocaleString()} sub="per call" />
          )}
          {sample != null && <StatCard label="Based on" value={sample.toLocaleString()} sub="observations with reasoning-token data" />}
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before this effort change can be applied.
        </p>
      </div>
    );
  }

  // ── Verbose Output Detection ──
  if (item.kind === 'verbose_output_detection') {
    const preambleShare = num(p.preamble_share);
    const meanOutput = num(p.mean_output_tokens);
    const sample = num(p.sample_size);
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          {preambleShare != null && (
            <>About <span className="font-semibold text-slate-800">{pct(preambleShare)}</span> of each response from{' '}
            <span className="font-semibold">&ldquo;{feature}&rdquo;</span> is prose wrapped around a JSON payload. </>
          )}
          Switching this call to <span className="font-semibold text-slate-800">structured-output mode</span> removes
          the unnecessary preamble/postamble text — same extracted data, fewer output tokens.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {meanOutput != null && <StatCard label="Mean output tokens" value={Math.round(meanOutput).toLocaleString()} sub="per call" />}
          {sample != null && <StatCard label="Based on" value={sample.toLocaleString()} sub="JSON-shaped responses" />}
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before this format change can be applied.
        </p>
      </div>
    );
  }

  // ── Multi-Agent Context Optimization ──
  if (item.kind === 'multi_agent_context_optimization') {
    const growthRatio = num(p.avg_hop_growth_ratio);
    const excessTokens = num(p.mean_excess_tokens_per_chain);
    const sample = num(p.sample_size);
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          Context for <span className="font-semibold">&ldquo;{feature}&rdquo;</span> keeps growing as it passes
          between sub-agent hops
          {growthRatio != null && <> — later hops carry about <span className="font-semibold text-slate-800">{growthRatio.toFixed(1)}×</span> the first hop&rsquo;s input</>}.
          Trimming each hop&rsquo;s forwarded context to what the next agent actually needs cuts input-token spend
          across the whole chain.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {excessTokens != null && (
            <StatCard label="Excess tokens/chain" value={Math.round(excessTokens).toLocaleString()} sub="beyond first-hop baseline" />
          )}
          {sample != null && <StatCard label="Based on" value={sample.toLocaleString()} sub="multi-hop chains" />}
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before context trimming can be applied — a sub-agent losing
          needed context would change its output.
        </p>
      </div>
    );
  }

  // ── Multi-Agent Orchestration Optimization ──
  if (item.kind === 'multi_agent_orchestration_optimization') {
    const dupRatio = num(p.avg_duplication_ratio);
    const dupTokens = num(p.mean_duplicated_tokens);
    const spawnsPerDay = num(p.spawn_events_per_day);
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          When <span className="font-semibold">&ldquo;{feature}&rdquo;</span> spawns a sub-agent, it forwards
          {dupRatio != null && <> about <span className="font-semibold text-slate-800">{pct(dupRatio)}</span> of the parent&rsquo;s content verbatim</>} into
          each spawn. Forwarding only the sub-agent&rsquo;s relevant slice of context — instead of the whole
          parent input — cuts duplicated input-token spend at every spawn.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {dupTokens != null && (
            <StatCard label="Duplicated tokens/spawn" value={Math.round(dupTokens).toLocaleString()} sub="verbatim from parent" />
          )}
          {spawnsPerDay != null && <StatCard label="Spawn events" value={spawnsPerDay.toLocaleString()} sub="per day" />}
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before this context change can be applied.
        </p>
      </div>
    );
  }

  // ── Swarm Duplicate-Work Detection ──
  if (item.kind === 'swarm_duplicate_work_detection') {
    const similarity = num(p.avg_sibling_similarity);
    const redundantShare = num(p.redundant_call_share);
    const groupsPerDay = num(p.sibling_groups_per_day);
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 leading-relaxed">
          Sibling sub-agents spawned by <span className="font-semibold">&ldquo;{feature}&rdquo;</span> are producing
          near-duplicate outputs
          {similarity != null && <> — about <span className="font-semibold text-slate-800">{pct(similarity)}</span> similar on average</>},
          suggesting more than one agent is independently redoing the same work. Routing away from the redundant
          invocation and reusing one sibling&rsquo;s output cuts that duplicated spend.
        </p>
        <div className="grid grid-cols-2 gap-2">
          {redundantShare != null && (
            <StatCard label="Redundant call share" value={pct(redundantShare)} sub="of sibling-group token spend" />
          )}
          {groupsPerDay != null && <StatCard label="Sibling groups" value={groupsPerDay.toLocaleString()} sub="per day" />}
        </div>
        <p className="text-xs text-slate-500">
          Quality is verified by the eval gate below before routing away from a sibling invocation can be applied.
        </p>
      </div>
    );
  }

  // ── Fallback: cleaned key/value (hide internal keys, stringify objects nicely) ──
  const cleaned: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(p)) {
    if (INTERNAL_KEYS.has(k)) continue;
    if (v != null && typeof v === 'object') continue; // skip nested objects in fallback
    cleaned[k] = v;
  }
  if (Object.keys(cleaned).length === 0) {
    return <p className="text-xs text-slate-500">{item.rationale ?? 'Optimization opportunity detected.'}</p>;
  }
  return <PayloadTable payload={cleaned} />;
}
