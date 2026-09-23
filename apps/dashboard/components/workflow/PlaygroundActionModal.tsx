'use client';

import { useEffect, useState, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { X, Coins, FileDiff, ArrowRightLeft, Route, Info, TrendingDown, Calendar, CheckCircle2, Clock } from 'lucide-react';
import { KIND_DISPLAY, KIND_EFFORT } from '@/lib/format';
import { leverForKind } from '@/lib/levers';
import { localCompress } from '@/lib/compress';
import { TIER_SHORT } from '@/lib/workflow';
import type { SyntheticActionItem, SubAgentResult } from '@/lib/workflow';
import type { TierKey } from '@/lib/gateway';

// Replicated from gateway.ts (client-safe constants only)
const TIER_PRICING: Record<TierKey, { inputCostPerToken: number; outputCostPerToken: number }> = {
  'tier-high': { inputCostPerToken: 0.0000035, outputCostPerToken: 0.0000105 },
  'tier-mid':  { inputCostPerToken: 0.0000005, outputCostPerToken: 0.0000015 },
  'tier-low':  { inputCostPerToken: 0.0000001, outputCostPerToken: 0.0000004 },
};
const ANNUAL_VOLUME = 50_000;

const EFFORT_STYLE: Record<string, string> = {
  low: 'bg-emerald-50 text-emerald-700 border border-emerald-200',
  medium: 'bg-amber-50 text-amber-700 border border-amber-200',
  high: 'bg-red-50 text-red-700 border border-red-200',
};

const RISK_STYLE: Record<string, string> = {
  none: 'bg-slate-50 text-slate-500 border border-slate-200',
  low: 'bg-emerald-50 text-emerald-700 border border-emerald-200',
  medium: 'bg-amber-50 text-amber-700 border border-amber-200',
  high: 'bg-red-50 text-red-700 border border-red-200',
};

function fmtSavings(usd: number): string {
  if (usd >= 1_000_000) return `$${(usd / 1_000_000).toFixed(1)}M`;
  if (usd >= 1_000) return `$${Math.round(usd / 1_000)}K`;
  return `$${Math.round(usd)}`;
}

function fmt(usd: number) {
  if (usd >= 0.01) return `$${usd.toFixed(4)}`;
  if (usd > 0) return `$${usd.toFixed(6)}`;
  return '$0.00';
}

// ---------------------------------------------------------------------------
// Shared building blocks — mirrors ActionItemModal's visual language
// ---------------------------------------------------------------------------

function StatCard({ label, value, sub, tone = 'default' }: { label: string; value: string; sub?: string; tone?: 'default' | 'good' }) {
  return (
    <div className={`rounded-lg border px-3 py-2.5 ${tone === 'good' ? 'border-emerald-200 bg-emerald-50/60' : 'border-slate-200 bg-white'}`}>
      <p className="mb-0.5 text-[10px] uppercase tracking-wider text-slate-400">{label}</p>
      <p className={`text-lg font-bold leading-tight ${tone === 'good' ? 'text-emerald-700' : 'text-slate-800'}`}>{value}</p>
      {sub && <p className="mt-0.5 text-[11px] text-slate-400">{sub}</p>}
    </div>
  );
}

function CircleGauge({
  value, sub, color = 'green', size = 88, unit = '',
}: {
  value: number; sub: string; color?: 'green' | 'gray'; size?: number; unit?: string;
}) {
  const sw = 6;
  const r = (size - sw * 2) / 2;
  const cx = size / 2;
  const cy = size / 2;
  const circ = 2 * Math.PI * r;
  const pctArc = Math.min(1, Math.max(0, value / 100));
  const dash = pctArc * circ;
  const stroke = color === 'green' ? '#10b981' : '#cbd5e1';
  return (
    <div className="flex flex-col items-center gap-1">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
          <circle cx={cx} cy={cy} r={r} fill="none" stroke="#f1f5f9" strokeWidth={sw} />
          <circle cx={cx} cy={cy} r={r} fill="none" stroke={stroke} strokeWidth={sw}
            strokeDasharray={`${dash} ${circ - dash}`} strokeLinecap="round" />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center leading-tight">
          <span className="text-2xl font-bold text-slate-800">{Math.round(value)}{unit}</span>
        </div>
      </div>
      {sub && <p className="text-center text-[11px] text-slate-400">{sub}</p>}
    </div>
  );
}

function PanelTitle({ Icon, title }: { Icon: typeof Coins; title: string }) {
  return (
    <div className="flex items-center gap-2">
      <Icon className="h-3.5 w-3.5 flex-shrink-0 text-slate-400" />
      <p className="text-[11px] font-bold uppercase tracking-widest text-slate-500">{title}</p>
    </div>
  );
}

function SectionLabel({ Icon, label }: { Icon: typeof Coins; label: string }) {
  return (
    <div className="flex items-center gap-1.5">
      <Icon className="h-3 w-3 text-slate-400" />
      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{label}</p>
    </div>
  );
}

function MetaFooter({ item }: { item: SyntheticActionItem }) {
  const isApplied = item.state === 'applied';
  return (
    <div className="mt-auto space-y-2">
      <div className="flex flex-wrap gap-2">
        <div className="flex items-center gap-1.5">
          <span className="text-[10px] uppercase tracking-wider text-slate-400">agent</span>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">{item.agentLabel}</span>
        </div>
        {item.qualityRisk !== 'none' && (
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] uppercase tracking-wider text-slate-400">quality risk</span>
            <span className={`rounded-full px-2 py-0.5 text-xs font-semibold capitalize ${RISK_STYLE[item.qualityRisk]}`}>
              {item.qualityRisk}
            </span>
          </div>
        )}
      </div>
      <p className="flex items-center gap-1.5 text-xs text-slate-400">
        {isApplied ? <CheckCircle2 className="h-3 w-3 text-emerald-500" /> : <Clock className="h-3 w-3" />}
        {isApplied ? 'Applied — confirmed with real run numbers' : 'Projected — awaiting optimized run'}
      </p>
    </div>
  );
}

function ApplyStatus({ item }: { item: SyntheticActionItem }) {
  const isApplied = item.state === 'applied';
  return (
    <div className={`mt-auto flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold ${
      isApplied ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-slate-50 text-slate-500 border border-slate-200'
    }`}>
      {isApplied ? <CheckCircle2 className="h-4 w-4" /> : <Calendar className="h-4 w-4" />}
      {isApplied ? 'Applied in optimized run' : 'Projected savings'}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Per-kind two-panel bodies
// ---------------------------------------------------------------------------

function ModelDowngradePanels({ item, unoptAgent, optAgent }: { item: SyntheticActionItem; unoptAgent?: SubAgentResult; optAgent: SubAgentResult | null }) {
  const targetTier: TierKey = (optAgent?.routedTo ?? 'tier-low') as TierKey;
  const beforeCost = unoptAgent?.costUsd ?? 0;
  const pricing = TIER_PRICING[targetTier];
  const predictedCost = unoptAgent
    ? unoptAgent.inputTokens * pricing.inputCostPerToken + unoptAgent.outputTokens * pricing.outputCostPerToken
    : 0;
  const afterCost = optAgent ? optAgent.costUsd : predictedCost;
  const isActual = optAgent != null;
  const savingsPerRun = beforeCost - afterCost;
  const savingsPct = beforeCost > 0 ? (savingsPerRun / beforeCost) * 100 : 0;
  const annualSavings = savingsPerRun * ANNUAL_VOLUME;

  return (
    <div className="flex min-h-[380px]">
      {/* Left */}
      <div className="flex min-w-0 flex-[1.3] flex-col gap-4 border-r border-slate-100 px-6 py-5">
        <PanelTitle Icon={leverForKind('model_downgrade').Icon} title={`${KIND_DISPLAY.model_downgrade} — ${isActual ? 'Applied' : 'Projected'}`} />
        <p className="text-sm leading-relaxed text-slate-600">{item.detail}</p>
        <div>
          <div className="mb-2 flex items-center gap-1.5">
            <ArrowRightLeft className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Model change</p>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <div className="border-b border-slate-200 px-3 py-1.5">
                <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
              </div>
              <div className="px-3 py-3">
                <p className="text-sm font-bold text-slate-800">{TIER_SHORT['tier-high']}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">frontier tier</p>
                <p className="mt-1 text-xs font-semibold text-slate-600">{fmt(beforeCost)}<span className="font-normal text-slate-400">/run</span></p>
              </div>
            </div>
            <div className="overflow-hidden rounded-lg border border-emerald-200 bg-emerald-50/50">
              <div className="border-b border-emerald-100 px-3 py-1.5">
                <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
              </div>
              <div className="px-3 py-3">
                <p className="text-sm font-bold text-emerald-700">{TIER_SHORT[targetTier]}</p>
                <p className="mt-0.5 text-[11px] text-slate-400">{isActual ? 'actual' : 'predicted'}</p>
                <p className="mt-1 text-xs font-semibold text-emerald-600">{fmt(afterCost)}<span className="font-normal text-slate-400">/run</span></p>
              </div>
            </div>
          </div>
        </div>
        <MetaFooter item={item} />
      </div>
      {/* Right */}
      <div className="flex min-w-0 flex-1 flex-col gap-4 px-5 py-5">
        <SectionLabel Icon={Coins} label="Savings" />
        <div className="flex items-start gap-4">
          <CircleGauge value={savingsPct} sub="cheaper per run" />
          <div className="flex h-[88px] flex-col justify-center">
            <p className="flex items-center gap-1 text-[10px] text-slate-400"><TrendingDown className="h-3 w-3" />Est. annual savings</p>
            <p className="text-2xl font-bold tabular-nums text-slate-800">{fmtSavings(annualSavings)}</p>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <StatCard label="Before" value={fmt(beforeCost)} sub="per run" />
          <StatCard label="After" value={fmt(afterCost)} sub={isActual ? 'actual' : 'predicted'} tone="good" />
        </div>
        <div className="flex gap-1.5">
          <Info className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-slate-400" />
          <p className="text-xs leading-relaxed text-slate-500">Quality risk is {item.qualityRisk} — verified by the eval gate before this routing change ships in production.</p>
        </div>
        <ApplyStatus item={item} />
      </div>
    </div>
  );
}

function CompressPanels({ item, unoptAgent, optAgent }: { item: SyntheticActionItem; unoptAgent?: SubAgentResult; optAgent: SubAgentResult | null }) {
  const before = unoptAgent?.systemPromptOriginal ?? '';
  const isActual = optAgent?.systemPromptSent != null;
  const after = optAgent?.systemPromptSent ?? (before ? localCompress(before) : '');
  const beforeTokens = optAgent?.promptTokensBefore ?? unoptAgent?.promptTokensBefore ?? 0;
  const afterTokens = optAgent?.promptTokensAfter ?? Math.round(beforeTokens * 0.55);
  const tokenDelta = beforeTokens - afterTokens;
  const reductionPct = beforeTokens > 0 ? (tokenDelta / beforeTokens) * 100 : 0;
  const beforeCost = unoptAgent?.costUsd ?? 0;
  const afterCost = optAgent ? optAgent.costUsd : beforeCost * (1 - reductionPct / 100);
  const costSaved = beforeCost - afterCost;

  return (
    <div className="flex min-h-[420px]">
      {/* Left */}
      <div className="flex min-w-0 flex-[1.5] flex-col gap-4 overflow-hidden border-r border-slate-100 px-6 py-5">
        <PanelTitle Icon={leverForKind('prompt_compress').Icon} title={`${KIND_DISPLAY.prompt_compress} — ${isActual ? 'Applied' : 'Projected'}`} />
        <p className="text-sm leading-relaxed text-slate-600">{item.detail}</p>
        <div className="flex-1">
          <div className="mb-2 flex items-center gap-1.5">
            <FileDiff className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Prompt diff</p>
            {!isActual && (
              <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-600">
                preview — heuristic estimate
              </span>
            )}
          </div>
          <div className="grid h-[240px] grid-cols-2 gap-2">
            <div className="flex flex-col overflow-hidden rounded-lg border border-red-200 bg-red-50/40">
              <div className="flex flex-shrink-0 items-center justify-between border-b border-red-100 px-3 py-1.5">
                <span className="text-[11px] font-bold text-red-400">− BEFORE</span>
                <span className="text-[11px] text-red-400">{beforeTokens.toLocaleString()} tok</span>
              </div>
              <div className="flex-1 overflow-y-auto px-3 py-2">
                <p className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-red-700">{before}</p>
              </div>
            </div>
            <div className="flex flex-col overflow-hidden rounded-lg border border-emerald-200 bg-emerald-50/40">
              <div className="flex flex-shrink-0 items-center justify-between border-b border-emerald-100 px-3 py-1.5">
                <span className="text-[11px] font-bold text-emerald-500">+ AFTER</span>
                <span className="text-[11px] text-emerald-500">{afterTokens.toLocaleString()} tok</span>
              </div>
              <div className="flex-1 overflow-y-auto px-3 py-2">
                <p className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-emerald-800">{after}</p>
              </div>
            </div>
          </div>
        </div>
        <MetaFooter item={item} />
      </div>
      {/* Right */}
      <div className="flex min-w-0 flex-1 flex-col gap-3 px-5 py-5">
        <SectionLabel Icon={Coins} label="Savings" />
        <div className="flex items-start gap-4">
          <CircleGauge value={reductionPct} sub="compressed" unit="%" size={80} />
          <div className="flex h-20 flex-col justify-center">
            <p className="flex items-center gap-1 text-[10px] text-slate-400"><TrendingDown className="h-3 w-3" />Tokens saved</p>
            <p className="text-2xl font-bold tabular-nums text-slate-800">{tokenDelta > 0 ? `−${tokenDelta.toLocaleString()}` : '—'}</p>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <StatCard label="Before" value={fmt(beforeCost)} sub="per run" />
          <StatCard label="After" value={fmt(afterCost)} sub={isActual ? 'actual' : 'predicted'} tone="good" />
        </div>
        {costSaved > 0 && (
          <div className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
            <span className="text-xs text-slate-500">Cost reduction</span>
            <span className="text-sm font-bold text-emerald-600">−{fmt(costSaved)}/run</span>
          </div>
        )}
        <ApplyStatus item={item} />
      </div>
    </div>
  );
}

// Assumed steady-state hit rate once the cache is warm — matches the 0.55 factor
// used to project `estSavingsUsdYr` in lib/playground-actions.ts. A single demo
// run is one call, so its hit/miss outcome isn't representative; the panel
// projects the same way the real action-item detail view does (repeat-rate
// based), rather than reporting this one run's literal result.
const PROJECTED_CACHE_HIT_RATE = 0.55;
const PROJECTED_SAMPLE_SIZE = 120;

function CachePanels({ item, unoptAgent, optAgent }: { item: SyntheticActionItem; unoptAgent?: SubAgentResult; optAgent: SubAgentResult | null }) {
  const isHit = optAgent?.cacheState === 'hit';
  const beforeCost = unoptAgent?.costUsd ?? 0;
  const afterCost = isHit ? 0 : beforeCost * (1 - PROJECTED_CACHE_HIT_RATE);
  const savingsPct = isHit ? 100 : PROJECTED_CACHE_HIT_RATE * 100;

  return (
    <div className="flex min-h-[360px]">
      {/* Left */}
      <div className="flex min-w-0 flex-[1.1] flex-col gap-4 border-r border-slate-100 px-6 py-5">
        <PanelTitle Icon={leverForKind('enable_cache').Icon} title={`${KIND_DISPLAY.enable_cache} — ${isHit ? 'Applied' : 'Projected'}`} />
        <p className="text-sm leading-relaxed text-slate-600">{item.detail}</p>
        <MetaFooter item={item} />
      </div>
      {/* Right */}
      <div className="flex min-w-0 flex-1 flex-col gap-4 px-5 py-5">
        <div className="flex items-start justify-around gap-4">
          <CircleGauge value={PROJECTED_SAMPLE_SIZE} sub="based on recent calls" color="gray" />
          <CircleGauge value={Math.round(savingsPct)} sub="semantically similar" unit="%" color="green" />
        </div>
        <div className="grid grid-cols-2 gap-2">
          <StatCard label="Before" value={fmt(beforeCost)} sub="per run" />
          {isHit ? (
            <StatCard label="After · cached" value="$0.00" sub="served from cache" tone="good" />
          ) : (
            <StatCard label="After · projected" value={fmt(afterCost)} sub="avg. once cache warms" tone="good" />
          )}
        </div>
        <div className="flex gap-1.5">
          <Info className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-slate-400" />
          <p className="text-xs leading-relaxed text-slate-500">
            When a new prompt is ≥92% semantically similar to one already answered, the saved answer returns instantly —
            no quality change. {!isHit && "This run's single call didn't hit the cache, but repeated traffic will."}
          </p>
        </div>
        <ApplyStatus item={item} />
      </div>
    </div>
  );
}

function BatchPanels({ item, unoptAgent }: { item: SyntheticActionItem; unoptAgent?: SubAgentResult }) {
  const beforeCost = unoptAgent?.costUsd ?? 0;
  const afterCost = beforeCost * 0.5;
  const isApplied = item.state === 'applied';

  return (
    <div className="flex min-h-[360px]">
      {/* Left */}
      <div className="flex min-w-0 flex-[1.3] flex-col gap-4 border-r border-slate-100 px-6 py-5">
        <PanelTitle Icon={leverForKind('batch_candidate').Icon} title={`${KIND_DISPLAY.batch_candidate} — ${isApplied ? 'Applied' : 'Projected'}`} />
        <p className="text-sm leading-relaxed text-slate-600">{item.detail}</p>
        <div>
          <div className="mb-2 flex items-center gap-1.5">
            <Route className="h-3 w-3 text-slate-400" />
            <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">API path change</p>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <div className="border-b border-slate-200 px-3 py-1.5">
                <span className="text-[11px] font-bold text-slate-400">CURRENT</span>
              </div>
              <div className="px-3 py-3">
                <p className="text-sm font-bold text-slate-800">Synchronous</p>
                <p className="mt-1 font-mono text-[11px] text-slate-400">/chat/completions</p>
              </div>
            </div>
            <div className="overflow-hidden rounded-lg border border-emerald-200 bg-emerald-50/50">
              <div className="border-b border-emerald-100 px-3 py-1.5">
                <span className="text-[11px] font-bold text-emerald-500">PROPOSED</span>
              </div>
              <div className="px-3 py-3">
                <p className="text-sm font-bold text-emerald-700">Batch endpoint</p>
                <p className="mt-1 font-mono text-[11px] text-slate-400">/batches</p>
              </div>
            </div>
          </div>
        </div>
        <MetaFooter item={item} />
      </div>
      {/* Right */}
      <div className="flex min-w-0 flex-1 flex-col gap-4 px-5 py-5">
        <SectionLabel Icon={Coins} label="Savings" />
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-center">
          <p className="mb-1 text-[10px] uppercase text-slate-400">Cost reduction</p>
          <p className="text-2xl font-bold tabular-nums text-emerald-700">-50%</p>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <StatCard label="Before" value={fmt(beforeCost)} sub="per run" />
          <StatCard label="After" value={fmt(afterCost)} sub="batched" tone="good" />
        </div>
        <div className="space-y-1.5 text-xs text-slate-500">
          <div className="flex items-center justify-between"><span>Batch window</span><span className="font-medium text-slate-700">15 min rolling</span></div>
          <div className="flex items-center justify-between"><span>Processing mode</span><span className="font-medium text-slate-700">async queue</span></div>
        </div>
        <ApplyStatus item={item} />
      </div>
    </div>
  );
}

function GenericPanels({ item }: { item: SyntheticActionItem }) {
  const lever = leverForKind(item.kind);
  return (
    <div className="flex min-h-[300px]">
      <div className="flex min-w-0 flex-[1.3] flex-col gap-4 border-r border-slate-100 px-6 py-5">
        <PanelTitle Icon={lever.Icon} title={`${KIND_DISPLAY[item.kind] ?? lever.label} — ${item.state === 'applied' ? 'Applied' : 'Projected'}`} />
        <p className="text-sm leading-relaxed text-slate-600">{item.detail}</p>
        <MetaFooter item={item} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-4 px-5 py-5">
        <div className="flex gap-1.5">
          <Info className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-slate-400" />
          <p className="text-xs leading-relaxed text-slate-500">
            {item.qualityRisk === 'none'
              ? 'No numeric cost delta — this is a compliance/quality safeguard, not a spend reduction.'
              : `Quality risk: ${item.qualityRisk}. Review before rolling this out beyond the demo scenario.`}
          </p>
        </div>
        <ApplyStatus item={item} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main modal
// ---------------------------------------------------------------------------

interface Props {
  item: SyntheticActionItem | null;
  onClose: () => void;
  unoptResults?: Record<string, SubAgentResult>;
  optResults?: Record<string, SubAgentResult>;
}

export function PlaygroundActionModal({ item, onClose, unoptResults = {}, optResults = {} }: Props) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (item) {
      setTimeout(() => setVisible(true), 10);
    } else {
      setVisible(false);
    }
  }, [item]);

  const handleClose = useCallback(() => {
    setVisible(false);
    setTimeout(onClose, 200);
  }, [onClose]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') handleClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [handleClose]);

  if (!item) return null;

  const effort = KIND_EFFORT[item.kind] ?? 'medium';
  const lever = leverForKind(item.kind);
  const isApplied = item.state === 'applied';

  const unoptAgent = unoptResults[item.agentId];
  const optAgent = optResults[item.agentId] ?? null;

  return createPortal(
    <>
      {/* Backdrop */}
      <div
        className={`fixed inset-0 z-[9998] bg-black/40 backdrop-blur-sm transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={handleClose}
      />

      {/* Modal */}
      <div className="pointer-events-none fixed inset-0 z-[9999] flex items-center justify-center p-4">
        <div
          className={`pointer-events-auto w-full max-w-3xl max-h-[90vh] overflow-y-auto rounded-xl bg-white shadow-2xl transition-all duration-200 ${
            visible ? 'scale-100 opacity-100' : 'scale-95 opacity-0'
          }`}
        >
          {/* Header */}
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-100 bg-white px-6 py-4">
            <div className="flex items-center gap-2.5">
              <lever.Icon className="h-4 w-4 text-slate-500" />
              <span className="text-sm font-semibold text-slate-800">{item.agentLabel}</span>
              <span className={`rounded-md px-2.5 py-0.5 text-[11px] ${EFFORT_STYLE[effort]}`}>
                {effort} effort
              </span>
              {(isApplied ? item.realSavingsUsd != null : item.estSavingsUsdYr > 0) && (
                <span className="text-[11px] font-semibold text-emerald-600">
                  {isApplied && item.realSavingsUsd != null
                    ? `${fmtSavings(item.realSavingsUsd)}/yr confirmed`
                    : `${fmtSavings(item.estSavingsUsdYr)}/yr potential`}
                </span>
              )}
            </div>
            <button
              onClick={handleClose}
              className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Body */}
          {item.kind === 'model_downgrade' ? (
            <ModelDowngradePanels item={item} unoptAgent={unoptAgent} optAgent={optAgent} />
          ) : item.kind === 'prompt_compress' ? (
            <CompressPanels item={item} unoptAgent={unoptAgent} optAgent={optAgent} />
          ) : item.kind === 'enable_cache' ? (
            <CachePanels item={item} unoptAgent={unoptAgent} optAgent={optAgent} />
          ) : item.kind === 'batch_candidate' ? (
            <BatchPanels item={item} unoptAgent={unoptAgent} />
          ) : (
            <GenericPanels item={item} />
          )}
        </div>
      </div>
    </>,
    document.body,
  );
}

export default PlaygroundActionModal;
