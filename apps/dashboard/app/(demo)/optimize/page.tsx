'use client';

import { useState, useEffect, useCallback, useRef, Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import { useProject } from '../../../lib/ProjectContext';
import { api } from '../../../lib/api';
import { ActionItemModal } from '@/features/action-items/components/ActionItemModal';
import type { ActionItemRow, ActionItemDetailResponse } from '../../../lib/types';
import { X, ChevronRight, ArrowUpRight, CircleDollarSign, Banknote, ChartPie } from 'lucide-react';
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { effectiveSavingsYr } from '../../../lib/savings';
import { LEVERS } from '../../../lib/levers';
import { EFFORT_CHIP_CLASS, KIND_DISPLAY, KIND_EFFORT } from '../../../lib/format';
import { isAmsPreviewMode } from '../../../lib/demo/mode';
import { usePreviewRevision } from '../../../lib/demo/PreviewPortfolioProvider';
import { PreviewOptimizeHero } from '../../../components/preview/PreviewOptimizeHero';
import { RecommendationDrawer } from '../../../components/preview/RecommendationDrawer';

// Levers whose action items are proposed changes for a human to review and
// apply manually (no live before/after preview computed client-side) rather
// than a fully-specified one-click config diff — same "suggested fix" framing
// already used for batch_candidate.
const SUGGESTED_FIX_TABS = new Set(['batch', 'output-optimization', 'multi-agent-optimization']);

const FIXABLE_STYLE: Record<string, string> = {
  none: 'bg-blue-200 text-slate-800 ring-1 ring-blue-400',
  eval_required: 'bg-blue-200 text-slate-800 ring-1 ring-blue-400',
  high: 'bg-slate-200 text-slate-600',
};

function fmt(n: number): string {
  if (n >= 1_000) return `$${n.toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return `$0`;
}

// effectiveSavingsYr is shared with the Overview page (lib/savings) so both
// surfaces show identical numbers.

// Kinds excluded from the KPI totals: these are risk/compliance flags with no
// applicable lever (they don't appear in any LEVERS.kinds list either), so
// summing their savings_band into "Total Recoverable" etc. silently inflated
// the KPI cards beyond what the visible lever tabs added up to. Mirrors the
// same HIDDEN_KINDS exclusion the Overview page's Est. Annual Waste card uses.
const HIDDEN_KINDS = new Set(['governance_gap', 'runaway_risk', 'untagged_spend']);

function agentName(item: ActionItemRow): string {
  const s = item.scope as Record<string, string>;
  return s?.agent_name ?? s?.feature ?? s?.model ?? item.kind;
}

function agentTeam(item: ActionItemRow): string | null {
  const s = item.scope as Record<string, string>;
  return s?.team ?? s?.project_id ?? null;
}

function agentRationale(item: ActionItemRow): string {
  const s = item.scope as Record<string, string>;
  if (s?.rationale) return s.rationale;
  const kindMap: Record<string, string> = {
    enable_cache: 'Semantic cache not enabled · repeated calls going to model.',
    cache_drift: 'Cache hit rate below threshold · index may be stale.',
    model_downgrade: 'Higher-cost model in use · a cheaper tier would suffice.',
    prompt_compress: 'High token volume · compression would reduce input costs.',
    batch_candidate: 'Non-urgent workload detected · batch scheduling would reduce costs.',
    runaway_risk: 'Runaway spend risk detected · guardrail missing or insufficient.',
    governance_gap: 'Missing OPA policy coverage for this agent.',
    untagged_spend: 'Spend not attributed to team or use-case.',
  };
  return kindMap[item.kind] ?? 'Optimization opportunity identified by rule engine.';
}

export default function OptimizePage() {
  // useSearchParams (deep-link ?lever=) must sit inside a Suspense boundary so
  // the App Router build doesn't bail the whole route to client-side rendering.
  return (
    <Suspense fallback={null}>
      <OptimizeHub />
    </Suspense>
  );
}

function OptimizeHub() {
  const previewRevision = usePreviewRevision();
  const { project, projects, setProject } = useProject();
  const searchParams = useSearchParams();
  const [isLoading, setIsLoading] = useState(false);
  const [openItems, setOpenItems] = useState<ActionItemRow[]>([]);
  const [capturedYr, setCapturedMo] = useState<number>(0);
  const [activeTab, setActiveTab] = useState<string>('cache');
  const [modalItem, setModalItem] = useState<ActionItemDetailResponse | null>(null);
  const [previewRecId, setPreviewRecId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const userPickedTab = useRef(false);

  const fetchItems = useCallback(async () => {
    setIsLoading(true);
    try {
      const [openRes, appliedRes] = await Promise.allSettled([
        api.actionItems.list(project || undefined, 'open'),
        api.actionItems.list(project || undefined, 'applied'),
      ]);
      if (openRes.status === 'fulfilled') {
        setOpenItems(openRes.value.items);
        setError(null);
      } else {
        setOpenItems([]);
        setError('Could not load optimization opportunities — backend unreachable.');
      }
      if (appliedRes.status === 'fulfilled') {
        const captured = appliedRes.value.items
          .filter(i => !HIDDEN_KINDS.has(i.kind))
          .reduce((s, i) => s + effectiveSavingsYr(i), 0);
        setCapturedMo(captured);
      }
    } finally {
      setIsLoading(false);
    }
  }, [project]);

  useEffect(() => { fetchItems(); }, [fetchItems, previewRevision]);

  // New project → re-evaluate which lever to land on.
  useEffect(() => { userPickedTab.current = false; }, [project]);

  // Deep-link: ?lever=<key|kind> preselects the matching lever tab (e.g. the
  // Overview opportunity rows link to /optimize?lever=model_downgrade).
  useEffect(() => {
    const param = searchParams.get('lever');
    if (!param) return;
    const match = LEVERS.find(l => l.key === param || l.kinds.includes(param));
    if (match) {
      userPickedTab.current = true;
      setActiveTab(match.key);
    }
  }, [searchParams]);

  const handleRowClick = async (item: ActionItemRow) => {
    setModalItem({ ...item, rationale: agentRationale(item), required_score_name: null });
    try {
      const detail = await api.actionItems.get(item.id, project || undefined);
      setModalItem({ ...detail, rationale: detail.rationale ?? agentRationale(item) });
    } catch {
      // detail fetch failed — modal already shown with base item data
    }
  };

  const remainingYr = openItems
    .filter(i => !HIDDEN_KINDS.has(i.kind))
    .reduce((s, i) => s + effectiveSavingsYr(i), 0);
  const totalYr = remainingYr + capturedYr;
  const capturedPct = totalYr > 0
    ? Math.min(100, (capturedYr / totalYr) * 100)
    : 0;

  const leverData = LEVERS.map(lever => {
    const items = openItems.filter(i => lever.kinds.includes(i.kind));
    const savingsYr = items.reduce((s, i) => s + effectiveSavingsYr(i), 0);
    return { lever, items, savingsYr };
  });

  const activeLever = leverData.find(l => l.lever.key === activeTab) ?? leverData[0];

  // Land on the first lever that actually has items, so opportunities are visible
  // on load instead of defaulting to an empty tab. Respects manual tab clicks.
  useEffect(() => {
    if (userPickedTab.current || openItems.length === 0) return;
    const firstWithItems = leverData.find(l => l.items.length > 0)?.lever.key;
    if (firstWithItems && firstWithItems !== activeTab) setActiveTab(firstWithItems);
  }, [openItems, leverData, activeTab]);
  return (
    <div className="space-y-8">
      <div className="max-w-2xl space-y-2 -mt-2">
        <h1 className="sr-only">Optimize Hub</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Eval-gated optimizations and quality-safe changes — prioritized by recoverable savings.
        </p>
      </div>

      {isAmsPreviewMode() && <PreviewOptimizeHero />}

      <div className="flex items-center justify-between gap-3">
        <ProjectSelect value={project} onChange={setProject} projects={projects} />
        {isLoading && (
          <span className="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-md bg-amber-50 text-amber-700 border border-amber-200">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
            Loading...
          </span>
        )}
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-3 gap-5">
        {/* Total Recoverable */}
        <div className="relative rounded-2xl border border-graphite-200/70 bg-white/95 px-5 py-4 shadow-ams-sm">
          <div className="flex items-center gap-1.5 mb-2">
            <CircleDollarSign className="h-3.5 w-3.5 text-graphite-500 flex-shrink-0" strokeWidth={1.75} />
            <span className="text-[10px] font-semibold text-graphite-500 uppercase tracking-[0.1em]">Total recoverable / year</span>
          </div>
          <span className={`text-metric tabular-nums tracking-tight ${totalYr > 0 ? 'text-graphite-950' : 'text-graphite-400'}`}>
            {isLoading ? <span className="inline-block h-7 w-20 bg-canvas-200 rounded-lg animate-pulse" /> : totalYr > 0 ? fmt(totalYr) : '—'}
          </span>
          <p className="text-caption text-graphite-500 mt-1.5">{openItems.length > 0 && totalYr === 0 ? 'Savings projection not yet available' : 'Across all active optimization levers'}</p>
          <ArrowUpRight className="absolute bottom-3 right-3.5 h-3.5 w-3.5 text-graphite-300" aria-hidden />
        </div>

        {/* Already Captured */}
        <div className="relative rounded-2xl border border-graphite-200/70 bg-white/95 px-5 py-4 shadow-ams-sm">
          <div className="flex items-center gap-1.5 mb-2">
            <Banknote className="h-3.5 w-3.5 text-graphite-500 flex-shrink-0" strokeWidth={1.75} />
            <span className="text-[10px] font-semibold text-graphite-500 uppercase tracking-[0.1em]">Already captured / year</span>
          </div>
          {isLoading
            ? <span className="inline-block h-7 w-16 bg-canvas-200 rounded-lg animate-pulse mt-1" />
            : capturedYr > 0
              ? <span className="text-metric tabular-nums tracking-tight text-graphite-950">{fmt(capturedYr)}</span>
              : <span className="text-xl text-graphite-400 font-light leading-none block mt-1">–</span>
          }
          <div className="mt-3 mr-6 h-1 rounded-full bg-canvas-200 overflow-hidden">
            <div className="h-full rounded-full bg-success-600 transition-all" style={{ width: `${capturedPct}%` }} />
          </div>
          <ArrowUpRight className="absolute bottom-3 right-3.5 h-3.5 w-3.5 text-graphite-300" aria-hidden />
        </div>

        {/* Remaining Opportunity */}
        <div className="relative rounded-2xl border border-graphite-200/70 bg-white/95 px-5 py-4 shadow-ams-sm">
          <div className="flex items-center gap-1.5 mb-2">
            <ChartPie className="h-3.5 w-3.5 text-graphite-500 flex-shrink-0" strokeWidth={1.75} />
            <span className="text-[10px] font-semibold text-graphite-500 uppercase tracking-[0.1em]">Remaining opportunity / year</span>
          </div>
          <span className={`text-metric tabular-nums tracking-tight ${remainingYr > 0 ? 'text-graphite-950' : 'text-graphite-400'}`}>
            {isLoading ? <span className="inline-block h-7 w-20 bg-canvas-200 rounded-lg animate-pulse" /> : remainingYr > 0 ? fmt(remainingYr) : '—'}
          </span>
          <p className="text-caption text-graphite-500 mt-1.5">Validate gate: &gt;=20% cost cut, &lt;3-5% quality drop</p>
          <ArrowUpRight className="absolute bottom-3 right-3.5 h-3.5 w-3.5 text-graphite-300" aria-hidden />
        </div>
      </div>

      {/* Main panel: lever tabs + content */}
      <div className="rounded-2xl border border-graphite-200/70 bg-white/95 shadow-ams-sm overflow-hidden">
        {/* Lever tab strip */}
        <div className="border-b border-graphite-200/70 overflow-x-auto">
          <div className="flex min-w-max">
            {leverData.map(({ lever, savingsYr }) => {
              const { Icon } = lever;
              const isActive = activeTab === lever.key;
              return (
                <button
                  key={lever.key}
                  onClick={() => { userPickedTab.current = true; setActiveTab(lever.key); }}
                  className={`flex items-center gap-1.5 px-4 py-3 text-sm font-medium border-b-2 transition-colors whitespace-nowrap ${
                    isActive
                      ? 'border-slate-900 text-slate-900 font-semibold'
                      : 'border-transparent text-slate-500 hover:text-slate-700'
                  }`}
                >
                  <Icon className={`h-3.5 w-3.5 flex-shrink-0 ${isActive ? 'text-slate-700' : 'text-slate-400'}`} />
                  {lever.label}
                  {savingsYr > 0 && (
                    <span className={`text-[11px] font-semibold ml-0.5 ${isActive ? 'text-slate-600' : 'text-slate-400'}`}>
                      {fmt(savingsYr)}/yr
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Tab content */}
        <div className="p-4 space-y-3">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <span>{error}</span>
              <button onClick={() => setError(null)} className="ml-auto"><X className="h-4 w-4" /></button>
            </div>
          )}

          {/* Lever description row */}
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-sm text-slate-700">{activeLever.lever.description}</p>
              {/* <p className="text-xs text-emerald-500 font-semibold mt-0.5">30-70% cost reduction</p> */}
            </div>
            {activeLever.items.length > 0 && (
              <div className="text-right flex-shrink-0">
                <p className="text-sm font-medium text-slate-700">{activeLever.items.length} agent{activeLever.items.length !== 1 ? 's' : ''} affected</p>
                {activeLever.savingsYr > 0 && (
                  <p className="text-sm font-semibold text-emerald-600">{fmt(activeLever.savingsYr)}/yr potential</p>
                )}
              </div>
            )}
          </div>

          {/* Validate gate */}
          {/* <div className="flex items-start gap-2 bg-slate-50 border border-slate-100 rounded-lg px-3 py-2.5">
            <Settings className="h-3.5 w-3.5 text-slate-400 mt-0.5 flex-shrink-0" />
            <p className="text-xs text-slate-600">
              <span className="font-semibold">Validate gate:</span> {activeLever.lever.validateGate}
            </p>
          </div> */}

          {/* Agent rows */}
          {isLoading ? (
            <div className="space-y-2">
              {[1, 2, 3].map(n => (
                <div key={n} className="border border-slate-100 rounded-lg px-4 py-3 animate-pulse">
                  <div className="h-3.5 w-36 bg-slate-100 rounded mb-2" />
                  <div className="h-3 w-56 bg-slate-100 rounded" />
                </div>
              ))}
            </div>
          ) : activeLever.items.length === 0 ? (
            <div className="border border-dashed border-slate-200 rounded-lg px-4 py-8 text-center">
              <p className="text-sm text-slate-400">No open items for this lever</p>
            </div>
          ) : (
            <div className="space-y-2 max-h-[440px] overflow-y-auto pr-1.5 thin-scrollbar">
              {activeLever.items
                .sort((a, b) => effectiveSavingsYr(b) - effectiveSavingsYr(a))
                .map(item => (
                  <div
                    key={item.id}
                    className="bg-white border border-slate-200/80 rounded-lg px-4 py-3 hover:bg-slate-50 cursor-pointer transition-colors group"
                    onClick={() => {
                      if (isAmsPreviewMode()) setPreviewRecId(item.id)
                      else handleRowClick(item)
                    }}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-sm font-semibold text-slate-800">{agentName(item)}</span>
                          <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-600 font-medium">
                            {KIND_DISPLAY[item.kind] ?? item.kind}
                          </span>
                          {agentTeam(item) && (
                            <span className="text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-500">
                              {agentTeam(item)}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-400 mt-0.5">
                          {agentRationale(item)}
                          {effectiveSavingsYr(item) > 0 && (
                            <span className="ml-2 font-medium text-slate-600">{fmt(effectiveSavingsYr(item))}/yr</span>
                          )}
                        </p>
                      </div>
                      <div className="flex items-center gap-1.5 flex-shrink-0">
                        <span className={`text-[11px] px-2.5 py-0.5 rounded-full font-medium ${EFFORT_CHIP_CLASS[KIND_EFFORT[item.kind] ?? 'medium']}`}>
                          {KIND_EFFORT[item.kind] ?? 'medium'} effort
                        </span>
                        <span className={`text-[11px] px-2.5 py-0.5 rounded-md font-medium ${FIXABLE_STYLE[item.quality_risk] ?? 'bg-slate-100 text-slate-600'}`}>
                          {SUGGESTED_FIX_TABS.has(activeTab) ? 'suggested fix' : 'fixable'}
                        </span>
                        <ChevronRight className="h-4 w-4 text-slate-500 group-hover:text-slate-700 transition-colors ml-1" />
                      </div>
                    </div>
                  </div>
                ))}
            </div>
          )}
        </div>
      </div>

      <ActionItemModal
        item={modalItem}
        projectId={project || undefined}
        activeLever={activeLever.lever}
        onClose={() => setModalItem(null)}
        onRefresh={fetchItems}
      />
      {isAmsPreviewMode() && (
        <RecommendationDrawer
          actionId={previewRecId}
          open={!!previewRecId}
          onClose={() => setPreviewRecId(null)}
        />
      )}
    </div>
  );
}
