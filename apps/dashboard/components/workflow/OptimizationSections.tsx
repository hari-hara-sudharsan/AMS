'use client';

import { useEffect, useState } from 'react';
import { WORKFLOW, TIER_COLOR, TIER_SHORT, type SubAgentResult, type SubAgentSpec } from '@/lib/workflow';
import type { TierKey } from '@/lib/gateway';
import { formatUsd } from '@/lib/playground-format';
import { PromptCompressionModal } from './PromptCompressionModal';

function TierPill({ tier }: { tier: TierKey }) {
  const c = TIER_COLOR[tier];
  return (
    <span
      className="inline-flex items-center rounded-full border px-1.5 py-0.5 text-[10px] font-semibold"
      style={{ borderColor: c.stroke, backgroundColor: c.fill, color: c.text }}
    >
      {TIER_SHORT[tier]}
    </span>
  );
}

type TabId = 'routing' | 'compression' | 'cache' | 'batching';

const TABS: { id: TabId; label: string }[] = [
  { id: 'routing',     label: 'LLM Routing' },
  { id: 'compression', label: 'Prompt Compression' },
  { id: 'cache',       label: 'Semantic Cache' },
  { id: 'batching',    label: 'Batching' },
];

export function OptimizationSections({
  unoptResults,
  optResults,
  hasBatch,
  workflow,
}: {
  unoptResults: Record<string, SubAgentResult>;
  optResults: Record<string, SubAgentResult>;
  hasBatch: boolean;
  /** Uploaded workflows pass their specs; cache + batching tabs are hidden (compression + routing only). */
  workflow?: SubAgentSpec[];
}) {
  const [activeTab, setActiveTab] = useState<TabId | null>(null);
  const [diffResult, setDiffResult] = useState<SubAgentResult | null>(null);
  const isCustom = workflow != null;
  const specs = workflow ?? WORKFLOW;
  const availableTabs = isCustom ? TABS.filter((t) => t.id === 'routing' || t.id === 'compression') : TABS;

  const agents = specs.map((spec) => ({
    spec,
    unopt: unoptResults[spec.id],
    opt: optResults[spec.id],
  })).filter((a) => a.unopt && a.opt);

  const routingChanges = agents.filter((a) => a.opt.routedTo !== a.unopt.routedTo);
  const cacheHits = agents.filter((a) => a.opt.cacheState === 'hit');
  const compressedAgents = agents.filter(
    (a) => a.opt.promptTokensAfter < a.opt.promptTokensBefore,
  );

  const tabBadge: Record<TabId, number> = {
    routing:     routingChanges.length,
    compression: compressedAgents.length,
    cache:       cacheHits.length,
    batching:    hasBatch ? 1 : 0,
  };

  // Only surface a tab once its optimization has actually fired — the remaining tabs
  // (flex-1) simply expand to fill the row instead of showing empty/inactive levers.
  const tabs = availableTabs.filter((t) => tabBadge[t.id] > 0);

  useEffect(() => {
    if (tabs.length === 0) {
      if (activeTab !== null) setActiveTab(null);
      return;
    }
    if (activeTab === null || !tabs.some((t) => t.id === activeTab)) {
      setActiveTab(tabs[0].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabs.map((t) => t.id).join(',')]);

  if (tabs.length === 0) {
    return null;
  }

  return (
    <div className="space-y-3">
      {/* Tab bar — identical style to LiveActionItems */}
      <div className="flex gap-0 overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-1">
        {tabs.map((tab) => {
          const count = tabBadge[tab.id];
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={[
                'flex min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs font-semibold transition-all duration-150',
                isActive
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-500 hover:text-slate-700',
              ].join(' ')}
            >
              <span className="truncate">{tab.label}</span>
              {count > 0 && (
                <span
                  className={[
                    'inline-flex h-4 min-w-[16px] items-center justify-center rounded-full px-1 text-[10px] font-bold leading-none',
                    isActive
                      ? 'bg-emerald-100 text-emerald-700'
                      : 'bg-slate-200 text-slate-600',
                  ].join(' ')}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Tab content card */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">

        {/* LLM Routing */}
        {activeTab === 'routing' && (
          <div className="space-y-2.5">
            {agents.map(({ unopt, opt }) => {
              const changed = opt.routedTo !== unopt.routedTo;
              const costSaved = unopt.costUsd - opt.costUsd;
              return (
                <div key={unopt.id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate font-medium text-slate-700">{unopt.label}</span>
                  <div className="flex shrink-0 items-center gap-1">
                    {changed ? (
                      <>
                        <TierPill tier={unopt.routedTo} />
                        <span className="text-slate-300">→</span>
                        <TierPill tier={opt.routedTo} />
                        {costSaved > 0 && (
                          <span className="ml-1 font-semibold text-emerald-600">
                            -{formatUsd(costSaved)}
                          </span>
                        )}
                      </>
                    ) : (
                      <>
                        <TierPill tier={opt.routedTo} />
                        <span className="ml-1 text-[10px] italic text-slate-400">justified</span>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
            {routingChanges.length === 0 && (
              <p className="py-2 text-center text-xs text-slate-400">
                No agents were re-routed for this scenario
              </p>
            )}
          </div>
        )}

        {/* Prompt Compression */}
        {activeTab === 'compression' && (
          <div className="space-y-2.5">
            {agents.map(({ opt }) => {
              const reduction =
                opt.promptTokensBefore > 0
                  ? (1 - opt.promptTokensAfter / opt.promptTokensBefore) * 100
                  : 0;
              const didCompress = opt.promptTokensAfter < opt.promptTokensBefore;
              const clickable = didCompress;
              return (
                <div
                  key={opt.id}
                  role={clickable ? 'button' : undefined}
                  tabIndex={clickable ? 0 : undefined}
                  onClick={clickable ? () => setDiffResult(opt) : undefined}
                  onKeyDown={
                    clickable
                      ? (e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            setDiffResult(opt);
                          }
                        }
                      : undefined
                  }
                  className={[
                    'flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-xs transition-colors',
                    clickable ? 'cursor-pointer hover:bg-slate-50' : '',
                  ].join(' ')}
                >
                  <span className="flex min-w-0 items-center gap-1.5 truncate font-medium text-slate-700">
                    {opt.label}
                    {clickable && (
                      <span className="shrink-0 text-[10px] font-normal text-indigo-500">
                        view diff →
                      </span>
                    )}
                  </span>
                  {didCompress ? (
                    <div className="flex shrink-0 items-center gap-1 tabular-nums">
                      <span className="text-slate-400 line-through">{opt.promptTokensBefore}</span>
                      <span className="text-slate-300">→</span>
                      <span className="font-semibold text-slate-700">{opt.promptTokensAfter}</span>
                      {reduction > 0 && (
                        <span className="ml-1 font-semibold text-emerald-600">
                          -{reduction.toFixed(0)}%
                        </span>
                      )}
                    </div>
                  ) : (
                    <div className="flex shrink-0 items-center gap-1.5 tabular-nums">
                      <span className="tabular-nums text-slate-500">{opt.promptTokensBefore} tok</span>
                      <span className="rounded-full border border-slate-100 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold text-slate-400">
                        skipped · already lean
                      </span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Semantic Cache — never shown for uploaded workflows */}
        {activeTab === 'cache' && !isCustom && (
          <div className="space-y-2.5">
            {agents.map(({ unopt, opt }) => {
              const isHit = opt.cacheState === 'hit';
              return (
                <div key={unopt.id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate font-medium text-slate-700">{unopt.label}</span>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {isHit ? (
                      <>
                        <span className="inline-flex items-center gap-0.5 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                          ⚡ cached
                        </span>
                        <span className="font-semibold text-emerald-600">$0.00</span>
                      </>
                    ) : opt.cacheState === 'miss' ? (
                      <>
                        <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-600">
                          miss
                        </span>
                        <span className="font-semibold text-slate-700">{formatUsd(opt.costUsd)}</span>
                      </>
                    ) : (
                      <span className="inline-flex items-center rounded-full border border-slate-100 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold text-slate-400">
                        disabled
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
            {cacheHits.length === 0 && (
              <p className="pt-1 text-center text-[11px] text-slate-400">
                Coverage Verification cache miss — run again with the same scenario to get a hit.
              </p>
            )}
          </div>
        )}

        {/* Batching */}
        {activeTab === 'batching' && !isCustom && (
          hasBatch ? (
            <div className="space-y-2">
              <div className="rounded-lg bg-indigo-50 px-3 py-2.5 text-xs">
                <p className="font-semibold text-indigo-800">-50% cost reduction projected</p>
                <p className="mt-0.5 leading-relaxed text-indigo-600">
                  Standard claims can be queued for off-peak batch execution. Shown as simulated
                  savings in the cost delta above.
                </p>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span>Eligible agent</span>
                <span className="font-medium text-slate-700">Claim Report</span>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span>Batch window</span>
                <span className="font-medium text-slate-700">15 min rolling</span>
              </div>
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span>Processing mode</span>
                <span className="font-medium text-slate-700">async queue</span>
              </div>
            </div>
          ) : (
            <div className="flex items-center justify-center py-4 text-xs text-slate-400">
              Not applicable for this scenario
            </div>
          )
        )}
      </div>

      <PromptCompressionModal result={diffResult} onClose={() => setDiffResult(null)} />
    </div>
  );
}

export function SkeletonOptimizationSections() {
  return (
    <div className="space-y-3">
      {/* skeleton tab bar */}
      <div className="animate-pulse flex gap-1 rounded-xl border border-slate-200 bg-slate-50 p-1">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex-1 rounded-lg bg-slate-200 h-8" />
        ))}
      </div>
      {/* skeleton content card */}
      <div className="animate-pulse rounded-xl border border-slate-200 bg-white p-4 space-y-2.5">
        {[0, 1, 2, 3, 4].map((j) => (
          <div key={j} className="flex items-center justify-between">
            <div className="h-2.5 w-28 rounded bg-slate-100" />
            <div className="h-2.5 w-20 rounded bg-slate-100" />
          </div>
        ))}
      </div>
    </div>
  );
}
