'use client';

import { useState } from 'react';
import { CheckCircle2, Clock } from 'lucide-react';
import { KIND_DISPLAY, KIND_EFFORT, KIND_ICON } from '@/lib/format';
import type { SyntheticActionItem, SubAgentResult } from '@/lib/workflow';
import { PlaygroundActionModal } from './PlaygroundActionModal';

// ---------------------------------------------------------------------------
// Tab config — each tab maps to a set of action-item kinds
// ---------------------------------------------------------------------------

const TABS = [
  { id: 'routing',     label: 'LLM Routing',       kinds: ['model_downgrade', 'governance_gap', 'untagged_spend'] },
  { id: 'compression', label: 'Prompt Compression', kinds: ['prompt_compress'] },
  { id: 'cache',       label: 'Semantic Cache',     kinds: ['enable_cache', 'cache_drift'] },
  { id: 'batching',    label: 'Batching',           kinds: ['batch_candidate', 'runaway_risk'] },
] as const;

type TabId = (typeof TABS)[number]['id'];

// ---------------------------------------------------------------------------
// Styles
// ---------------------------------------------------------------------------

const EFFORT_STYLE: Record<string, string> = {
  low: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  medium: 'border-amber-200 bg-amber-50 text-amber-700',
  high: 'border-rose-200 bg-rose-50 text-rose-700',
};

const RISK_STYLE: Record<string, string> = {
  low: 'border-emerald-200 bg-emerald-50 text-emerald-600',
  medium: 'border-amber-200 bg-amber-50 text-amber-600',
  high: 'border-rose-200 bg-rose-50 text-rose-600',
};

const RISK_LABEL: Record<string, string> = {
  low: 'low quality risk',
  medium: 'medium quality risk',
  high: 'high quality risk',
};

function fmtSavings(usd: number): string {
  if (usd >= 1_000_000) return `$${(usd / 1_000_000).toFixed(1)}M`;
  if (usd >= 1_000) return `$${Math.round(usd / 1_000)}K`;
  return `$${Math.round(usd)}`;
}

// ---------------------------------------------------------------------------
// Single action card
// ---------------------------------------------------------------------------

function ActionCard({
  item,
  onClick,
}: {
  item: SyntheticActionItem;
  onClick: (item: SyntheticActionItem) => void;
}) {
  const effort = KIND_EFFORT[item.kind] ?? 'medium';
  const icon = KIND_ICON[item.kind] ?? '•';
  const displayName = KIND_DISPLAY[item.kind] ?? item.kind;
  const isApplied = item.state === 'applied';

  return (
    <button
      type="button"
      onClick={() => onClick(item)}
      className={[
        'w-full rounded-xl border px-4 py-3 text-left transition-all duration-150',
        'hover:border-slate-300 hover:shadow-sm active:scale-[0.99]',
        isApplied
          ? 'border-emerald-200 bg-emerald-50/50'
          : 'border-slate-200 bg-white',
      ].join(' ')}
    >
      <div className="flex items-start gap-3">
        <span className="mt-0.5 shrink-0 text-base leading-none">{icon}</span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <p className="text-sm font-semibold text-slate-900">{item.title}</p>
            {isApplied && (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700">
                <CheckCircle2 size={9} />
                applied
              </span>
            )}
          </div>

          <p className="mt-0.5 text-[11px] font-semibold text-indigo-600">{displayName}</p>
          <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-slate-500">{item.detail}</p>

          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 font-medium text-slate-600">
              {item.agentLabel}
            </span>
            <span className={`rounded-full border px-2 py-0.5 font-semibold capitalize ${EFFORT_STYLE[effort]}`}>
              {effort} effort
            </span>
            {item.qualityRisk !== 'none' && (
              <span className={`rounded-full border px-2 py-0.5 font-semibold ${RISK_STYLE[item.qualityRisk]}`}>
                {RISK_LABEL[item.qualityRisk]}
              </span>
            )}
          </div>
        </div>

        {/* savings column */}
        <div className="shrink-0 text-right">
          {isApplied && item.realSavingsUsd != null ? (
            <>
              <p className="text-sm font-bold text-emerald-700">{fmtSavings(item.realSavingsUsd)}<span className="text-[10px] font-normal text-emerald-600">/yr</span></p>
              <p className="text-[10px] text-emerald-600">confirmed</p>
            </>
          ) : item.kind === 'enable_cache' || item.kind === 'cache_drift' ? null
          : item.kind === 'batch_candidate' ? (
            <>
              <p className="text-sm font-bold text-slate-800">50% cost</p>
              <p className="text-[10px] text-slate-400">reduction</p>
            </>
          ) : item.estSavingsUsdYr > 0 ? (
            <>
              <p className="text-sm font-bold text-slate-800">{fmtSavings(item.estSavingsUsdYr)}</p>
              <p className="text-[10px] text-slate-400">est. /yr</p>
            </>
          ) : (
            <p className="text-[10px] text-slate-400">compliance</p>
          )}
        </div>
      </div>
    </button>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function LiveActionItems({
  items,
  unoptResults = {},
  optResults = {},
}: {
  items: SyntheticActionItem[];
  unoptResults?: Record<string, SubAgentResult>;
  optResults?: Record<string, SubAgentResult>;
}) {
  const [activeTab, setActiveTab] = useState<TabId>('routing');
  const [modalItem, setModalItem] = useState<SyntheticActionItem | null>(null);

  if (items.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-8 text-center">
        <Clock size={18} className="text-slate-300" />
        <p className="text-xs text-slate-400">Action items appear as each agent completes</p>
      </div>
    );
  }

  // Map items to tabs; items not matching any tab land on routing (catch-all)
  const itemsByTab: Record<TabId, SyntheticActionItem[]> = {
    routing: [],
    compression: [],
    cache: [],
    batching: [],
  };
  for (const item of items) {
    const tab = TABS.find((t) => (t.kinds as readonly string[]).includes(item.kind));
    if (tab) {
      itemsByTab[tab.id].push(item);
    } else {
      itemsByTab.routing.push(item);
    }
  }

  const firstPopulatedTab = TABS.find((t) => itemsByTab[t.id].length > 0);
  // Only surface tabs that actually have items — the remaining tabs (flex-1) simply
  // expand to fill the row instead of showing empty/inactive categories.
  const populatedTabs = TABS.filter((t) => itemsByTab[t.id].length > 0);
  // If the user hasn't explicitly changed tabs yet and the current tab is empty,
  // silently point at the first tab that has items.
  const effectiveTab = itemsByTab[activeTab].length > 0 ? activeTab : (firstPopulatedTab?.id ?? activeTab);
  const activeItems = itemsByTab[effectiveTab];

  return (
    <>
      {/* Tab bar */}
      <div className="flex gap-0 overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-1">
        {populatedTabs.map((tab) => {
          const count = itemsByTab[tab.id].length;
          const isActive = effectiveTab === tab.id;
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

      {/* Tab content */}
      {activeItems.length > 0 ? (
        <div className="mt-3 space-y-2.5">
          {activeItems.map((item) => (
            <ActionCard key={item.id} item={item} onClick={setModalItem} />
          ))}
        </div>
      ) : (
        <div className="mt-3 flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-6 text-center">
          <p className="text-xs text-slate-400">
            {firstPopulatedTab
              ? `No ${TABS.find((t) => t.id === activeTab)?.label} issues detected for this scenario`
              : 'Detecting issues…'}
          </p>
          {firstPopulatedTab && firstPopulatedTab.id !== effectiveTab && (
            <button
              type="button"
              onClick={() => setActiveTab(firstPopulatedTab.id)}
              className="text-xs font-medium text-indigo-600 hover:underline"
            >
              See {itemsByTab[firstPopulatedTab.id].length} item{itemsByTab[firstPopulatedTab.id].length > 1 ? 's' : ''} in {firstPopulatedTab.label}
            </button>
          )}
        </div>
      )}

      {/* Detail modal */}
      <PlaygroundActionModal item={modalItem} onClose={() => setModalItem(null)} unoptResults={unoptResults} optResults={optResults} />
    </>
  );
}

export default LiveActionItems;
