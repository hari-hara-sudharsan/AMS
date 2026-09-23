'use client';

import { DetectionEvidenceButton } from './DetectionEvidenceButton';
import { EvalEvidenceButton } from './EvalEvidenceButton';
import { EvalGatePanel } from './EvalGatePanel';
import { api } from '@/lib/api';
import { EFFORT_CHIP_CLASS, KIND_DISPLAY, KIND_EFFORT } from '@/lib/format';
import { BATCH_API_DISCOUNT, costPerCall, fmtCost, hydrateModelPricing, inputCostPerToken, modelLabel } from '@/lib/modelPricing';
import { type ActionItemDetailResponse } from '@/lib/types';
import { ArrowRightLeft, Calendar, Coins, FileDiff, Info, Layers, Loader2, Route, Tag, TrendingDown, TriangleAlert, X, Zap } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { NO_APPLY_LEVER_KEYS, agentName, annualCallVolume, effectiveSavingsBand, payloadEvalScore, payloadEvalScoreAt, payloadPerTraceScores } from '../lib/payload';
import type { CompressPreview, LeverDef } from '../types';
import { CircleGauge } from './CircleGauge';
import { OptimizationInsight } from './OptimizationInsight';
import { StatCard } from './StatCard';

interface Props {
  item: ActionItemDetailResponse | null;
  projectId?: string;
  activeLever: LeverDef;
  onClose: () => void;
  onRefresh: () => void;
}

// Levers whose action items are unverified suggestions for a human to review and
// apply manually — no eval-gated one-click "Apply Fix" (ADR-0017: output-optimization
// and multi-agent-optimization ship with quality_risk=none since eval_runner has no
// real replay path for these kinds; same "review, don't auto-apply" treatment batch
// already had).

export function ActionItemModal({ item, projectId, activeLever, onClose, onRefresh }: Props) {
  const [visible, setVisible] = useState(false);
  const [isApplying, setIsApplying] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [evalGatePassed, setEvalGatePassed] = useState(false);
  const [, setPricingHydrated] = useState(false);
  const handleGatePassed = useCallback(() => setEvalGatePassed(true), []);

  // Merge live gateway pricing (fetch-once) so cost figures work for models
  // outside the static table; rerender when it lands.
  useEffect(() => {
    let cancelled = false;
    hydrateModelPricing().then((updated) => {
      if (!cancelled && updated) setPricingHydrated(true);
    });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (item) {
      // Background eval writes _eval_score into the payload when it passes and promotes
      // the item to open. If the score is already there, skip the gate UI entirely.
      const alreadyEvaluated = typeof (item.payload as Record<string, unknown>)?._eval_score === 'number';
      setEvalGatePassed(alreadyEvaluated);
      setTimeout(() => setVisible(true), 10);
    } else {
      setVisible(false);
    }
  }, [item?.id, item]);

  const handleClose = useCallback(() => {
    setVisible(false);
    setTimeout(onClose, 200);
  }, [onClose]);

  // Close on Escape
  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') handleClose(); };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [handleClose]);

  const handleApply = async () => {
    if (!item) return;
    setApplyError(null);
    setIsApplying(true);
    try {
      await api.actionItems.apply(item.id, projectId);
      onRefresh();
      handleClose();
    } catch (e: unknown) {
      const err = e as { status?: number };
      if (err?.status === 422) {
        setApplyError('Eval gate not yet passed. Run the A/B experiment first.');
      } else {
        setApplyError('Apply failed — check service logs.');
      }
    } finally {
      setIsApplying(false);
    }
  };

  if (!item && !visible) return null;
  if (!item) return null;

  const evalBlocked = item.quality_risk === 'eval_required' && !evalGatePassed;
  const scopeEntries = Object.entries(item.scope ?? {});
  const p = (item.payload ?? {}) as Record<string, unknown>;
  const numVal = (v: unknown): number | null => (typeof v === 'number' ? v : null);
  const isTwoPanel = true; // all kinds now use two-panel layout

  // ── Shared: Tags + Date block ────────────────────────────────────────────────
  const TagsDate = () => (
    <div className="space-y-2">
      {scopeEntries.length > 0 && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1">
            <Tag className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Tags</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {scopeEntries.map(([k, v]) => (
              <div key={k} className="flex items-center gap-1.5">
                <span className="text-[10px] text-slate-400 uppercase tracking-wider">{k.replace(/_/g, ' ')}</span>
                <span className="text-xs font-semibold text-slate-700 bg-slate-100 px-2 py-0.5 rounded-full">{String(v)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {item.created_at && (
        <p className="flex items-center gap-1.5 text-xs text-slate-400">
          <Calendar className="h-3 w-3" />
          Detected {new Date(item.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}
        </p>
      )}
    </div>
  );

  const DetectionEvidence = () => {
    const evidence = p.detection_evidence;
    if (!evidence) return null;
    const ratio = evidence && typeof evidence === 'object'
      ? (evidence as { aggregate_overlap_ratio?: unknown }).aggregate_overlap_ratio
      : null;
    return (
      <DetectionEvidenceButton
        evidence={evidence}
        feature={String((item.scope as Record<string, unknown>)?.feature ?? agentName(item))}
        aggregateOverlap={typeof ratio === 'number' ? ratio : null}
      />
    );
  };

  // ── Shared: Apply Fix button ─────────────────────────────────────────────────
  const ApplySection = () => (
    <>
      {applyError && <p className="text-xs text-red-600 mb-2">{applyError}</p>}
      {item.status === 'open' && !NO_APPLY_LEVER_KEYS.has(activeLever.key) && item.kind !== 'untagged_spend' && (
        evalBlocked ? (
          <EvalGatePanel
            itemId={item.id}
            scoreName={item.required_score_name ?? `aep-eval-${item.id}`}
            projectId={projectId}
            onGatePassed={handleGatePassed}
            kind={item.kind}
            feature={agentName(item)}
            initialPerTraceScores={payloadPerTraceScores(item)}
            initialEvalScore={payloadEvalScore(item)}
            initialEvalScoreAt={payloadEvalScoreAt(item)}
          />
        ) : (
          <button
            onClick={handleApply}
            disabled={isApplying}
            className="w-full flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold bg-emerald-600 hover:bg-emerald-700 text-white transition-colors disabled:opacity-60"
          >
            {isApplying ? <Loader2 className="h-4 w-4 animate-spin" /> : <Zap className="h-4 w-4" />}
            {isApplying ? 'Applying…' : 'Apply Fix'}
          </button>
        )
      )}
    </>
  );

  // ── Shared: evidence button for items whose gate already passed ──────────────
  // Background-verified (open) and applied items skip the EvalGatePanel entirely,
  // so expose the per-testcase evaluation report here too. Self-hides when the
  // item has no persisted per-trace scores.
  const VerifiedEvidence = () =>
    item.quality_risk === 'eval_required' && !evalBlocked ? (
      <EvalEvidenceButton
        itemId={item.id}
        kind={item.kind}
        feature={agentName(item)}
        projectId={projectId}
        initialPerTraceScores={payloadPerTraceScores(item)}
        initialEvalScore={payloadEvalScore(item)}
        initialEvalScoreAt={payloadEvalScoreAt(item)}
      />
    ) : null;

  // ── Left-panel title row (shared pattern) ────────────────────────────────────
  const PanelTitle = ({ title }: { title: string }) => (
    <div className="flex items-center gap-2">
      <activeLever.Icon className="h-3.5 w-3.5 text-slate-400 flex-shrink-0" />
      <p className="text-[11px] font-bold text-slate-500 uppercase tracking-widest">{title}</p>
    </div>
  );

  // ── Two-panel: Semantic Caching ──────────────────────────────────────────────
  const CachePanels = () => {
    const repeat = numVal(p.repeated_intent_rate);
    const sample = numVal(p.sample_size);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[360px]">
        {/* Left */}
        <div className="flex-[0.9] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Semantic Caching — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            {repeat != null && (
              <>About <strong className="text-slate-800">{Math.round(repeat * 100)}%</strong> of requests to{' '}
              <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> are semantically similar.{' '}</>
            )}
            Turning on <strong className="text-slate-800">semantic caching</strong> reuses the previous answer for those similar questions instead of paying for a brand-new model call each time — lower cost and faster replies, with no change to answer quality.
          </p>
          <div className="mt-auto space-y-3">
            <TagsDate />
          </div>
        </div>
        {/* Right */}
        <div className="w-64 flex-shrink-0 px-5 py-5 flex flex-col gap-4">
          <div className="flex justify-around gap-5 items-start">
            {sample != null && (
              <CircleGauge value={sample} label="Based On" sub="" subLabel="calls" color="gray" labelClassName="min-h-[30px] flex items-end justify-center" />
            )}
            {repeat != null && (
              <CircleGauge value={Math.round(repeat * 100)} label="Semantically Similar Questions" sub="" unit="%" color="green" labelClassName="min-h-[30px] flex items-end justify-center" />
            )}
          </div>
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              <span className="font-semibold">How it works:</span> when a new prompt is ≥92% semantically similar to one already answered, the saved answer is returned instantly. Only near-identical requests are matched, so quality is preserved.
            </p>
          </div>
          <div className="mt-auto">{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Prompt Compression ───────────────────────────────────────────
  const CompressPanels = () => {
    const sys = (p.compressed_system_preview ?? null) as CompressPreview | null;
    const usr = (p.compressed_user_preview ?? null) as CompressPreview | null;
    const preview = (sys && sys.compressed_text) ? sys : (usr && usr.compressed_text ? usr : null);
    const before = preview ? numVal(preview.original_tokens) : null;
    const after = preview ? numVal(preview.compressed_tokens) : null;
    const reduction = (before != null && after != null && before > 0) ? 1 - after / before : null;
    const tokenDelta = (before != null && after != null) ? before - after : null;
    const originalText = sys?.original_text ?? null;
    const modelName = typeof p.model_name === 'string' ? p.model_name : null;
    const meanTokens = numVal(p.mean_input_tokens);
    const costPerTok = inputCostPerToken(modelName);
    const meanUserTokens = (meanTokens != null && before != null) ? Math.max(0, meanTokens - before) : null;
    const fullBefore = (before != null && meanUserTokens != null) ? before + meanUserTokens : meanTokens;
    const fullAfter = (after != null && meanUserTokens != null) ? after + meanUserTokens : null;
    const annualVolume = annualCallVolume(p);
    const costYrBefore = (costPerTok != null && fullBefore != null) ? fullBefore * costPerTok * annualVolume : null;
    const costYrAfter = (costPerTok != null && fullAfter != null) ? fullAfter * costPerTok * annualVolume : null;
    const costYrSaved = (costYrBefore != null && costYrAfter != null) ? costYrBefore - costYrAfter : null;
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[400px]">
        {/* Left */}
        <div className="flex-[1.4] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0 overflow-hidden">
          <PanelTitle title="Prompt Compression — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            Prompts sent to <span className="font-semibold text-slate-800">{feature}</span> are long
            {fullBefore != null && <> (about <span className="font-semibold text-slate-800">{Math.round(fullBefore).toLocaleString()} tokens</span> each)</>}.
            {' '}Prompt compression saves every call costs less while keeping the same meaning.
          </p>
          <div className="flex-1">
            <div className="flex items-center gap-1.5 mb-2">
              <FileDiff className="h-3 w-3 text-slate-400" />
              <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Prompt Diff</p>
            </div>
            <div className="grid grid-cols-2 gap-2 h-[220px]">
              <div className="rounded-lg border border-red-200 bg-red-50/40 overflow-hidden flex flex-col">
                <div className="flex items-center justify-between px-3 py-1.5 border-b border-red-100 flex-shrink-0">
                  <span className="text-[11px] font-bold text-red-400">− BEFORE</span>
                  {before != null && <span className="text-[11px] text-red-400">{before.toLocaleString()} tok</span>}
                </div>
                <div className="flex-1 overflow-y-auto px-3 py-2">
                  {originalText
                    ? <p className="text-[11px] text-red-700 font-mono leading-relaxed whitespace-pre-wrap break-words">{originalText}</p>
                    : <p className="text-[11px] text-red-400 italic">Preview not available</p>
                  }
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/40 overflow-hidden flex flex-col">
                <div className="flex items-center justify-between px-3 py-1.5 border-b border-emerald-100 flex-shrink-0">
                  <span className="text-[11px] font-bold text-emerald-500">+ AFTER</span>
                  {after != null && <span className="text-[11px] text-emerald-500">{after.toLocaleString()} tok</span>}
                </div>
                <div className="flex-1 overflow-y-auto px-3 py-2">
                  {preview?.compressed_text
                    ? <p className="text-[11px] text-emerald-800 font-mono leading-relaxed whitespace-pre-wrap break-words">{preview.compressed_text}</p>
                    : <p className="text-[11px] text-emerald-600 italic">Live preview not captured — compressor may have been offline</p>
                  }
                </div>
              </div>
            </div>
          </div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-3 min-w-0">
          <div className="flex items-center gap-1.5">
            <Coins className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Savings per Year</p>
          </div>
          <div className="flex items-start gap-4">
            {reduction != null && <CircleGauge value={Math.round(reduction * 100)} label="" sub="compressed" color="green" size={80} unit="%" />}
            <div className="h-20 flex flex-col justify-center">
              <p className="flex items-center gap-1 text-[10px] text-slate-400"><TrendingDown className="h-3 w-3" />Tokens saved</p>
              <p className="text-2xl font-bold text-slate-800 tabular-nums">{tokenDelta != null ? `−${tokenDelta.toLocaleString()}` : '—'}</p>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Before</p>
              <p className="text-base font-bold text-slate-700">{costYrBefore != null ? fmtCost(costYrBefore) : '—'}</p>
              {before != null && <p className="text-[11px] text-slate-400">{before.toLocaleString()} tokens</p>}
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3">
              <p className="text-[10px] text-slate-400 uppercase mb-1">After</p>
              <p className="text-base font-bold text-emerald-600">{costYrAfter != null ? fmtCost(costYrAfter) : '—'}</p>
              {after != null && <p className="text-[11px] text-emerald-600">{after.toLocaleString()} tokens</p>}
            </div>
          </div>
          {costYrSaved != null && (
            <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
              <span className="text-xs text-slate-500">Cost reduction</span>
              <span className="text-sm font-bold text-emerald-600">−{fmtCost(costYrSaved)} saved</span>
            </div>
          )}
          <TagsDate />
          <div className="mt-auto pt-1 space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Model Routing / Downgrade ─────────────────────────────────────
  const ModelDowngradePanels = () => {
    const labelFor = (m: string | null) => modelLabel(m);
    const routing = (p.routing_update ?? {}) as Record<string, unknown>;
    const currentModel = (typeof p.current_model === 'string' && p.current_model) ? p.current_model
      : (typeof routing.from === 'string' && routing.from) ? routing.from : null;
    const candidateModel = (typeof p.candidate_model === 'string' && p.candidate_model) ? p.candidate_model
      : (typeof routing.to === 'string' && routing.to) ? routing.to : null;
    const rawInput = numVal(p.mean_input_tokens) ?? 0;
    const rawOutput = numVal(p.mean_output_tokens) ?? 0;
    const meanInput = rawInput > 10 ? rawInput : 800;
    const meanOutput = rawOutput > 10 ? rawOutput : 300;
    const frontierShare = numVal(p.frontier_share);
    const sample = numVal(p.sample_size);
    const currentCost = costPerCall(currentModel, meanInput, meanOutput);
    const candidateCost = costPerCall(candidateModel, meanInput, meanOutput);
    const modelDowngradeAnnualVolume = annualCallVolume(p);
    const savingsYr = (currentCost != null && candidateCost != null) ? Math.max(0, currentCost - candidateCost) * modelDowngradeAnnualVolume : null;
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);

    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="LLM Routing & Model Tiering — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> is using a frontier model
            {frontierShare != null && <> for <strong className="text-slate-800">{Math.round(frontierShare * 100)}%</strong> of calls</>}.
            {' '}Routing to a more efficient tier delivers similar quality at a fraction of the cost.
          </p>
          {/* Model diff */}
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <ArrowRightLeft className="h-3 w-3 text-slate-400" />
              <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Model Change</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-slate-200">
                  <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-slate-800">{labelFor(currentModel)}</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">frontier tier</p>
                  {currentCost != null && (
                    <p className="text-xs font-semibold text-slate-600 mt-1">{fmtCost(currentCost * modelDowngradeAnnualVolume)}<span className="text-slate-400 font-normal">/yr</span></p>
                  )}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-emerald-100">
                  <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-emerald-700">{labelFor(candidateModel)}</p>
                  <p className="text-[11px] text-slate-400 mt-0.5">{sample != null ? `from ${sample.toLocaleString()} samples` : 'efficient tier'}</p>
                  {candidateCost != null && (
                    <p className="text-xs font-semibold text-emerald-600 mt-1">{fmtCost(candidateCost * modelDowngradeAnnualVolume)}<span className="text-slate-400 font-normal">/yr</span></p>
                  )}
                </div>
              </div>
            </div>
          </div>
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Layers className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Model Usage</p>
          </div>
          {frontierShare != null ? (
            <CircleGauge value={Math.round(frontierShare * 100)} label="Frontier Usage" sub="of all calls" color="green" size={88} unit="%" />
          ) : (
            <div className="flex items-center justify-center h-24">
              <p className="text-xs text-slate-400">Usage data not available</p>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <Coins className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Savings per Year</p>
          </div>
          {savingsYr != null && savingsYr > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(savingsYr)} <span className="text-[11px] text-emerald-600">per year</span></p>
              
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Quality is verified by the eval gate before this routing change can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Batch Non-Urgent Workloads ────────────────────────────────────
  const BatchPanels = () => {
    const count = numVal(p.count);
    const usecase = typeof p.usecase === 'string' ? p.usecase : null;
    const rawModel = typeof p.current_model === 'string' ? p.current_model : typeof p.model === 'string' ? p.model : null;
    const effectiveModel = rawModel;
    const rawInput = numVal(p.mean_input_tokens) ?? 0;
    const rawOutput = numVal(p.mean_output_tokens) ?? 0;
    const meanInput = rawInput > 10 ? rawInput : 800;
    const meanOutput = rawOutput > 10 ? rawOutput : 300;
    const currentCostPerCall = costPerCall(effectiveModel, meanInput, meanOutput);
    const batchCostPerCall = currentCostPerCall != null ? currentCostPerCall * BATCH_API_DISCOUNT : null;
    const batchAnnualVolume = annualCallVolume(p);
    const currentCostYr = currentCostPerCall != null ? currentCostPerCall * batchAnnualVolume : null;
    const batchCostYr = batchCostPerCall != null ? batchCostPerCall * batchAnnualVolume : null;
    const savingsYr = (currentCostYr != null && batchCostYr != null) ? currentCostYr - batchCostYr : null;
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);

    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Batch Non-Urgent Workloads — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            Calls to <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> are non-time-sensitive and can be
            deferred to a <strong className="text-slate-800">batch API endpoint</strong> — typically 50% cheaper than
            synchronous calls with no quality difference.
          </p>
          {/* API path diff */}
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <Route className="h-3 w-3 text-slate-400" />
              <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">API Path Change</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-slate-200">
                  <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-slate-800">Synchronous</p>
                  <p className="text-[11px] font-mono text-slate-400 mt-1">/chat/completions</p>
                  {currentCostYr != null && <p className="text-xs font-semibold text-slate-600 mt-1">{fmtCost(currentCostYr)}<span className="text-slate-400 font-normal">/yr</span></p>}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-emerald-100">
                  <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-emerald-700">Batch endpoint</p>
                  <p className="text-[11px] font-mono text-slate-400 mt-1">/batches</p>
                  {batchCostYr != null && <p className="text-xs font-semibold text-emerald-600 mt-1">{fmtCost(batchCostYr)}<span className="text-slate-400 font-normal">/yr</span></p>}
                </div>
              </div>
            </div>
          </div>
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Coins className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Savings per Year</p>
          </div>
          {count != null && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="flex items-center gap-1 text-[10px] text-slate-400 uppercase mb-0.5"><Layers className="h-3 w-3" />Batchable calls detected</p>
              <p className="text-lg font-bold text-slate-800">{count.toLocaleString()}</p>
              <p className="text-[11px] text-slate-400">{usecase ? `use case: ${usecase}` : 'in evaluation window'}</p>
            </div>
          )}
          {savingsYr != null && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(savingsYr)} <span className="text-[11px] text-emerald-600">per year</span></p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Route these calls through the batch endpoint. No model or prompt changes needed — only the API call path changes.
            </p>
          </div>
          <div className="mt-auto">{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Reasoning Effort Tuning ────────────────────────────────────────
  const ReasoningEffortPanels = () => {
    const share = numVal(p.reasoning_token_share);
    const meanTokens = numVal(p.mean_reasoning_tokens);
    const sample = numVal(p.sample_size);
    const routing = (p.routing_update ?? {}) as Record<string, unknown>;
    const effortFrom = typeof routing.effort_from === 'string' ? routing.effort_from : 'high';
    const effortTo = typeof routing.effort_to === 'string' ? routing.effort_to : 'medium';
    const band = effectiveSavingsBand(item);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Reasoning Effort Tuning — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            {share != null && (
              <>Reasoning tokens make up <strong className="text-slate-800">{Math.round(share * 100)}%</strong> of the
              output for <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong>. </>
            )}
            That suggests the model is spending more &ldquo;thinking&rdquo; effort than this task needs.
          </p>
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <ArrowRightLeft className="h-3 w-3 text-slate-400" />
              <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Effort Change</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-slate-200">
                  <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-slate-800 capitalize">{effortFrom}</p>
                  {meanTokens != null && <p className="text-[11px] text-slate-400 mt-0.5">{Math.round(meanTokens).toLocaleString()} reasoning tok/call</p>}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-emerald-100">
                  <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-emerald-700 capitalize">{effortTo}</p>
                  {sample != null && <p className="text-[11px] text-slate-400 mt-0.5">from {sample.toLocaleString()} samples</p>}
                </div>
              </div>
            </div>
          </div>
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Coins className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Savings per Year</p>
          </div>
          {band.mid > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p>
              <p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Same model and prompt — only the reasoning-effort tier changes. Quality is verified by the eval gate before this can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Structured Output Adoption (verbose_output_detection) ─────────
  const StructuredOutputPanels = () => {
    const preambleShare = numVal(p.preamble_share);
    const meanOutput = numVal(p.mean_output_tokens);
    const sample = numVal(p.sample_size);
    const band = effectiveSavingsBand(item);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Structured Output Adoption — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            {preambleShare != null && (
              <>About <strong className="text-slate-800">{Math.round(preambleShare * 100)}%</strong> of each response from{' '}
              <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> is prose wrapped around a JSON payload. </>
            )}
            Switching to structured-output mode removes the unnecessary preamble/postamble text.
          </p>
          <div>
            <div className="flex items-center gap-1.5 mb-2">
              <Route className="h-3 w-3 text-slate-400" />
              <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Output Mode Change</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-slate-200">
                  <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-slate-800">Prose + JSON</p>
                  {meanOutput != null && <p className="text-[11px] text-slate-400 mt-0.5">{Math.round(meanOutput).toLocaleString()} output tok/call</p>}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 overflow-hidden">
                <div className="px-3 py-1.5 border-b border-emerald-100">
                  <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
                </div>
                <div className="px-3 py-3">
                  <p className="text-sm font-bold text-emerald-700">response_format: json_object</p>
                  {sample != null && <p className="text-[11px] text-slate-400 mt-0.5">from {sample.toLocaleString()} JSON-shaped responses</p>}
                </div>
              </div>
            </div>
          </div>
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Coins className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Savings per Year</p>
          </div>
          {band.mid > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p>
              <p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Same extracted data, fewer output tokens. Quality is verified by the eval gate before this format change can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Multi-Agent Context Optimization ──────────────────────────────
  const MultiAgentContextPanels = () => {
    const growthRatio = numVal(p.avg_hop_growth_ratio);
    const excessTokens = numVal(p.mean_excess_tokens_per_chain);
    const sample = numVal(p.sample_size);
    const band = effectiveSavingsBand(item);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Multi-Agent Context Optimization — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            Context for <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> keeps growing as it passes
            between sub-agent hops
            {growthRatio != null && <> — later hops carry about <strong className="text-slate-800">{growthRatio.toFixed(1)}×</strong> the first hop&rsquo;s input</>}.
            Trimming each hop&rsquo;s forwarded context to what the next agent actually needs cuts input-token spend.
          </p>
          <div className="grid grid-cols-2 gap-2">
            {excessTokens != null && (
              <StatCard label="Excess tokens/chain" value={Math.round(excessTokens).toLocaleString()} sub="beyond first-hop baseline" />
            )}
            {sample != null && <StatCard label="Based on" value={sample.toLocaleString()} sub="multi-hop chains" />}
          </div>
          <DetectionEvidence />
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Layers className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Hop Growth</p>
          </div>
          {growthRatio != null ? (
            <StatCard label="Hop growth ratio" value={`${growthRatio.toFixed(1)}×`} sub="later hop vs. first-hop input · 1.5× threshold" />
          ) : null}
          {band.mid > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p>
              <p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              A sub-agent losing needed context would change its output — quality is verified by the eval gate before trimming can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Multi-Agent Orchestration Optimization ────────────────────────
  const MultiAgentOrchestrationPanels = () => {
    const dupRatio = numVal(p.avg_duplication_ratio);
    const dupTokens = numVal(p.mean_duplicated_tokens);
    const spawnsPerDay = numVal(p.spawn_events_per_day);
    const band = effectiveSavingsBand(item);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Multi-Agent Orchestration Optimization — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            When <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> spawns a sub-agent, it forwards
            {dupRatio != null && <> about <strong className="text-slate-800">{Math.round(dupRatio * 100)}%</strong> of the parent&rsquo;s content verbatim</>} into
            each spawn. Forwarding only the sub-agent&rsquo;s relevant slice of context cuts duplicated spend.
          </p>
          <div className="grid grid-cols-2 gap-2">
            {dupTokens != null && (
              <StatCard label="Duplicated tokens/spawn" value={Math.round(dupTokens).toLocaleString()} sub="verbatim from parent" />
            )}
            {spawnsPerDay != null && <StatCard label="Spawn events" value={spawnsPerDay.toLocaleString()} sub="per day" />}
          </div>
          <DetectionEvidence />
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Layers className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Context Overlap</p>
          </div>
          {dupRatio != null ? (
            <CircleGauge value={Math.round(dupRatio * 100)} label="Verbatim Overlap" sub="parent → spawn" unit="%" color={dupRatio > 0.5 ? 'green' : 'gray'} size={88} />
          ) : null}
          {band.mid > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p>
              <p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Quality is verified by the eval gate before this context change can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // The unified recommendation keeps the two independent signals together: context
  // growth across a chain and verbatim parent-to-child handoff duplication.
  const MultiAgentOptimizationPanels = () => {
    // Older persisted records stored the detector payloads separately. Convert
    // them to the same single handoff-waste measure used by new records.
    const legacyContext = (p.context ?? {}) as Record<string, unknown>;
    const legacyOrchestration = (p.orchestration ?? {}) as Record<string, unknown>;
    const overlapRatio = numVal(p.handoff_overlap_ratio) ?? numVal(legacyOrchestration.avg_duplication_ratio);
    const duplicatedTokens = numVal(p.duplicated_tokens_per_handoff) ?? numVal(legacyOrchestration.mean_duplicated_tokens);
    const handoffEventsPerDay = numVal(p.handoff_events_per_day)
      ?? (numVal(legacyContext.calls_per_day) ?? 0) + (numVal(legacyOrchestration.spawn_events_per_day) ?? 0);
    const band = effectiveSavingsBand(item);
    const feature = ((item.scope ?? {}) as Record<string, string>).feature ?? agentName(item);
    const flattenedEvidence = p.detection_evidence as { samples?: unknown[] } | undefined;
    const orchestrationSamples = (((legacyOrchestration.detection_evidence as { samples?: unknown[] } | undefined)?.samples) ?? []).slice(0, 3);
    const evidence = flattenedEvidence?.samples ? flattenedEvidence : { kind: 'parent_child_overlap', samples: orchestrationSamples };
    return (
      <div className="flex min-h-[380px]">
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Multi-agent handoff optimization" />
          <p className="text-sm text-slate-600 leading-relaxed">
            <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> forwards
            {overlapRatio != null && <> <strong className="text-slate-800">{Math.round(overlapRatio * 100)}%</strong> of its parent context</>}
            {duplicatedTokens != null && <> — about <strong className="text-slate-800">{Math.round(duplicatedTokens).toLocaleString()} tokens</strong></>}
            {' '}to each sub-agent handoff.
          </p>
          <div className="rounded-xl border border-indigo-100 bg-indigo-50/50 p-4">
            <p className="text-[10px] font-bold uppercase tracking-widest text-indigo-500">Recommended change</p>
            <p className="mt-2 text-sm leading-relaxed text-slate-700">Use a focused handoff for every sub-agent instead of forwarding the complete parent conversation.</p>
          </div>
          <div className="border-t border-slate-100 pt-4">
            <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Include in each handoff</p>
            <ul className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-600">
              <li>• The sub-agent&rsquo;s specific task and success criteria</li>
              <li>• Only the facts and source material needed for that task</li>
              <li>• The expected output format and constraints</li>
            </ul>
          </div>
          <div className="mt-2"><TagsDate /></div>
        </div>
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5"><Layers className="h-3 w-3 text-slate-400" /><p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Handoff overlap</p></div>
          {overlapRatio != null && <CircleGauge value={overlapRatio * 100} label="Context overlap" sub={duplicatedTokens != null ? `${Math.round(duplicatedTokens).toLocaleString()} duplicated tokens per handoff` : `${handoffEventsPerDay.toFixed(1)} handoffs per day`} unit="%" color={overlapRatio > 0.5 ? 'green' : 'gray'} size={104} />}
          {band.mid > 0 && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center"><p className="text-[10px] text-slate-400 uppercase mb-1">Combined estimated savings</p><p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p><p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p></div>}
          <DetectionEvidenceButton evidence={evidence} feature={feature} />
          <p className="text-xs text-slate-500 leading-relaxed">Review the samples before changing a handoff; agents still need the facts required for their task.</p>
          <div className="mt-auto">{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Swarm Duplicate-Work Detection ─────────────────────────────────
  const SwarmDuplicatePanels = () => {
    const similarity = numVal(p.avg_sibling_similarity);
    const redundantShare = numVal(p.redundant_call_share);
    const groupsPerDay = numVal(p.sibling_groups_per_day);
    const band = effectiveSavingsBand(item);
    const scope = (item.scope ?? {}) as Record<string, string>;
    const feature = scope.feature ?? scope.agent_name ?? agentName(item);
    return (
      <div className="flex min-h-[380px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Swarm Duplicate-Work Detection — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            Sibling sub-agents spawned by <strong className="text-slate-800">&ldquo;{feature}&rdquo;</strong> are producing
            near-duplicate outputs
            {similarity != null && <> — about <strong className="text-slate-800">{Math.round(similarity * 100)}%</strong> similar on average</>},
            suggesting more than one agent is independently redoing the same work.
          </p>
          <div className="grid grid-cols-2 gap-2">
            {redundantShare != null && (
              <StatCard label="Redundant call share" value={`${Math.round(redundantShare * 100)}%`} sub="of sibling-group token spend" />
            )}
            {groupsPerDay != null && <StatCard label="Sibling groups" value={groupsPerDay.toLocaleString()} sub="per day" />}
          </div>
          <DetectionEvidence />
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Layers className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Sibling Similarity</p>
          </div>
          {similarity != null ? (
            <CircleGauge value={Math.round(similarity * 100)} label="Near-Duplicate Outputs" sub="" unit="%" color={similarity > 0.6 ? 'green' : 'gray'} size={88} />
          ) : null}
          {band.mid > 0 && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
              <p className="text-[10px] text-slate-400 uppercase mb-1">Estimated Savings</p>
              <p className="text-2xl font-bold text-emerald-700 tabular-nums">{fmtCost(band.mid)} <span className="text-[11px] text-emerald-600">per year</span></p>
              <p className="text-[11px] text-emerald-600/80 mt-1">range {fmtCost(band.low)}–{fmtCost(band.high)}/yr</p>
            </div>
          )}
          <div className="flex gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400 flex-shrink-0 mt-0.5" />
            <p className="text-xs text-slate-500 leading-relaxed">
              Quality is verified by the eval gate before routing away from a sibling invocation can be applied.
            </p>
          </div>
          <div className="mt-auto space-y-2">{VerifiedEvidence()}{ApplySection()}</div>
        </div>
      </div>
    );
  };

  // ── Two-panel: Attribution / Untagged Spend ──────────────────────────────────
  const AttributionPanels = () => {
    const untaggedCalls = numVal(p.untagged_calls) ?? 0;
    const totalCalls = numVal(p.total_calls) ?? 0;
    const untaggedCost = numVal(p.untagged_cost_usd);
    const untaggedShare = numVal(p.untagged_share);
    const sharePercent = untaggedShare != null ? Math.round(untaggedShare * 100) : (totalCalls > 0 ? Math.round((untaggedCalls / totalCalls) * 100) : null);

    return (
      <div className="flex min-h-[360px]">
        {/* Left */}
        <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
          <PanelTitle title="Attribution — Optimization Required" />
          <p className="text-sm text-slate-600 leading-relaxed">
            Some LLM calls are reaching the gateway <strong className="text-slate-800">without full attribution tags</strong>.
            Without <code className="text-xs bg-slate-100 px-1 rounded font-mono">ae.feature</code>,{' '}
            <code className="text-xs bg-slate-100 px-1 rounded font-mono">ae.team</code>, or{' '}
            <code className="text-xs bg-slate-100 px-1 rounded font-mono">ae.agent_name</code>,
            those calls can&apos;t be attributed to a feature or team — making cost allocation and optimization impossible.
          </p>
          {/* What to do */}
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
            <p className="flex items-center gap-1.5 text-xs font-bold text-amber-700 mb-1">
              <TriangleAlert className="h-3.5 w-3.5" />
              What to do
            </p>
            <p className="text-xs text-amber-800 leading-relaxed">
              Find LLM calls not wrapped with <code className="font-mono bg-amber-100 px-0.5 rounded">ae.task()</code> or{' '}
              <code className="font-mono bg-amber-100 px-0.5 rounded">ae.instrument()</code> and add the missing tags.
              Each call should carry at minimum <code className="font-mono bg-amber-100 px-0.5 rounded">ae.feature</code> and{' '}
              <code className="font-mono bg-amber-100 px-0.5 rounded">ae.agent_name</code>.
            </p>
          </div>
          <div className="mt-auto"><TagsDate /></div>
        </div>
        {/* Right */}
        <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
          <div className="flex items-center gap-1.5">
            <Tag className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest">Attribution Gap</p>
          </div>
          {sharePercent != null ? (
            <CircleGauge value={sharePercent} label="Untagged Traffic" sub="" unit="%" color="gray" size={88} />
          ) : null}
          <div className="space-y-2">
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="text-[10px] text-slate-400 uppercase mb-0.5">Unattributed calls</p>
              <p className="text-base font-bold text-slate-800">{untaggedCalls.toLocaleString()} <span className="text-sm text-slate-400 font-normal">of {totalCalls.toLocaleString()}</span></p>
            </div>
            {untaggedCost != null && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
                <p className="text-[10px] text-slate-400 uppercase mb-0.5">Untracked spend</p>
                <p className="text-base font-bold text-slate-800">${untaggedCost.toFixed(4)}</p>
                <p className="text-[11px] text-slate-400">in evaluation window</p>
              </div>
            )}
          </div>
          <div className="mt-auto">{ApplySection()}</div>
        </div>
      </div>
    );
  };

  return createPortal(
    <>
      {/* Backdrop */}
      <div
        className={`fixed inset-0 z-[9998] bg-graphite-950/30 backdrop-blur-sm transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={handleClose}
      />
      {/* Modal */}
      <div className="fixed inset-0 z-[9999] flex items-center justify-center p-4 pointer-events-none">
        <div
          className={`pointer-events-auto bg-white rounded-2xl border border-graphite-200/80 shadow-ams-md w-full ${isTwoPanel ? 'max-w-3xl' : 'max-w-2xl'} max-h-[min(90vh,880px)] overflow-y-auto transition-all duration-200 motion-reduce:transition-none ${
            visible ? 'opacity-100 translate-y-0' : 'opacity-0 translate-y-1'
          }`}
        >
          {/* Header */}
          <div className="flex items-center justify-between gap-3 px-5 md:px-6 py-4 border-b border-graphite-100/90 sticky top-0 bg-white/95 backdrop-blur-md z-10">
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              {isTwoPanel && <activeLever.Icon className="h-4 w-4 text-graphite-500 shrink-0" strokeWidth={1.75} />}
              <span className="text-title-sm text-graphite-950 truncate">{agentName(item)}</span>
              <span className="text-[11px] px-2.5 py-0.5 rounded-lg bg-accent-50 text-accent-700 font-medium">
                {KIND_DISPLAY[item.kind] ?? item.kind}
              </span>
              <span className={`text-[11px] px-2.5 py-0.5 rounded-full font-medium ${EFFORT_CHIP_CLASS[KIND_EFFORT[item.kind] ?? 'medium']}`}>
                {KIND_EFFORT[item.kind] ?? 'medium'} effort
              </span>
            </div>
            <button
              type="button"
              onClick={handleClose}
              className="rounded-xl p-2 text-graphite-400 hover:bg-canvas-100 hover:text-graphite-700 transition-colors ams-focus-ring shrink-0"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Body */}
          {item.kind === 'enable_cache' ? (
            CachePanels()
          ) : item.kind === 'prompt_compress' ? (
            CompressPanels()
          ) : item.kind === 'model_downgrade' ? (
            ModelDowngradePanels()
          ) : item.kind === 'batch_candidate' ? (
            BatchPanels()
          ) : item.kind === 'untagged_spend' ? (
            AttributionPanels()
          ) : item.kind === 'reasoning_effort_tuning' ? (
            ReasoningEffortPanels()
          ) : item.kind === 'verbose_output_detection' ? (
            StructuredOutputPanels()
          ) : item.kind === 'multi_agent_optimization' ? (
            MultiAgentOptimizationPanels()
          ) : item.kind === 'multi_agent_context_optimization' ? (
            MultiAgentContextPanels()
          ) : item.kind === 'multi_agent_orchestration_optimization' ? (
            MultiAgentOrchestrationPanels()
          ) : item.kind === 'swarm_duplicate_work_detection' ? (
            SwarmDuplicatePanels()
          ) : (
            /* Fallback for any future kinds */
            <div className="flex min-h-[340px]">
              <div className="flex-[1.3] px-6 py-5 border-r border-slate-100 flex flex-col gap-4 min-w-0">
                <PanelTitle title={`${activeLever.label} — Optimization Required`} />
                <div className="flex-1"><OptimizationInsight item={item} /></div>
                <TagsDate />
              </div>
              <div className="flex-1 px-5 py-5 flex flex-col gap-4 min-w-0">
                <p className="text-xs text-slate-500 leading-relaxed flex-1">{item.rationale}</p>
                <div className="mt-auto">{ApplySection()}</div>
              </div>
            </div>
          )}
        </div>
      </div>
    </>,
    document.body
  );
}
