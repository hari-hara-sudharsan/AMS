'use client';

import { useEffect, useState, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { X, Database, GitBranch, Scissors, RotateCcw, ChevronDown, ChevronRight, CheckCircle2, Clock3, Coins, Sparkles } from 'lucide-react';
import { api } from '@/lib/api';
import { fmtUsd3 } from '@/lib/format';
import type { ActionItemHistoryEntry, AgentROIItem } from '@/lib/types';

interface Props {
  feature: string;
  projectId?: string;
  agent: AgentROIItem;
  onClose: () => void;
}

type TabKey = 'all' | 'cache' | 'system_prompt' | 'routing' | 'compression';

const TABS: { key: TabKey; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'cache', label: 'Cache' },
  { key: 'system_prompt', label: 'System Prompt Compression' },
  { key: 'routing', label: 'Model Routing' },
  { key: 'compression', label: 'Compression' },
];

const KIND_TO_TAB: Record<string, TabKey> = {
  enable_cache: 'cache',
  cache_drift: 'cache',
  model_downgrade: 'routing',
  prompt_compress: 'compression',
};

const KIND_LABEL: Record<string, string> = {
  enable_cache: 'Semantic Cache',
  cache_drift: 'Cache Drift',
  model_downgrade: 'Model Downgrade',
  prompt_compress: 'Prompt Compression',
  batch_candidate: 'Batch Scheduling',
  runaway_risk: 'Runaway Risk',
  governance_gap: 'Governance Gap',
  untagged_spend: 'Untagged Spend',
};

const STATUS_STYLE: Record<string, string> = {
  applied: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200',
  reverted: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200',
  dismissed: 'bg-slate-100 text-slate-500 ring-1 ring-slate-200',
  open: 'bg-blue-50 text-blue-600 ring-1 ring-blue-200',
};

const REVERTABLE_KINDS = new Set(['enable_cache', 'model_downgrade', 'prompt_compress']);

function relativeTime(iso: string | null): string {
  if (!iso) return '—';
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

function KindIcon({ kind }: { kind: string }) {
  if (kind === 'enable_cache' || kind === 'cache_drift') return <Database className="h-3.5 w-3.5 text-slate-400" />;
  if (kind === 'model_downgrade') return <GitBranch className="h-3.5 w-3.5 text-slate-400" />;
  if (kind === 'prompt_compress') return <Scissors className="h-3.5 w-3.5 text-slate-400" />;
  return <div className="h-3.5 w-3.5 rounded-full bg-slate-200" />;
}

function PromptDiff({ payload }: { payload: Record<string, unknown> }) {
  const [open, setOpen] = useState(false);
  const compressed = payload.compressed_system_preview as string | undefined;
  if (!compressed) return null;
  return (
    <div className="mt-2">
      <button
        onClick={() => setOpen(v => !v)}
        className="flex items-center gap-1 text-[11px] text-slate-500 hover:text-slate-700"
      >
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
        {open ? 'Hide' : 'Show'} compressed prompt preview
      </button>
      {open && (
        <div className="mt-1.5 rounded-lg border border-slate-200 overflow-hidden text-[11px]">
          <div className="bg-slate-50 border-b border-slate-200 px-3 py-1.5 font-semibold text-slate-400 uppercase tracking-wider text-[10px]">
            Compressed system prompt
          </div>
          <pre className="px-3 py-2 text-slate-700 whitespace-pre-wrap font-mono leading-relaxed max-h-40 overflow-y-auto">
            {compressed}
          </pre>
        </div>
      )}
    </div>
  );
}

function HistoryEntry({
  entry,
  onRevert,
  reverting,
}: {
  entry: ActionItemHistoryEntry;
  onRevert: (id: string) => void;
  reverting: string | null;
}) {
  const canRevert = entry.to_status === 'applied' && REVERTABLE_KINDS.has(entry.kind);
  return (
    <div className="border border-slate-200 rounded-lg px-4 py-3 space-y-1.5">
      <div className="flex items-center gap-2">
        <KindIcon kind={entry.kind} />
        <span className="text-sm font-semibold text-slate-800">{KIND_LABEL[entry.kind] ?? entry.kind}</span>
        <span className={`ml-auto text-[11px] px-2 py-0.5 rounded ${STATUS_STYLE[entry.to_status] ?? 'bg-slate-100 text-slate-500'}`}>
          {entry.to_status}
        </span>
      </div>
      <div className="flex items-center gap-2 text-xs text-slate-400">
        <span className="font-mono">{entry.from_status}</span>
        <span>→</span>
        <span className="font-mono">{entry.to_status}</span>
        <span className="ml-auto">{relativeTime(entry.changed_at)}</span>
      </div>
      {entry.kind === 'prompt_compress' && entry.to_status === 'applied' && (
        <PromptDiff payload={entry.payload} />
      )}
      {canRevert && (
        <button
          onClick={() => onRevert(entry.action_item_id)}
          disabled={reverting === entry.action_item_id}
          className="mt-1 flex items-center gap-1.5 text-[11px] px-2.5 py-1 rounded-md border border-slate-200 text-slate-600 hover:border-red-200 hover:text-red-600 hover:bg-red-50 transition-colors disabled:opacity-50"
        >
          <RotateCcw className="h-3 w-3" />
          {reverting === entry.action_item_id ? 'Reverting…' : 'Revert'}
        </button>
      )}
    </div>
  );
}

export function AgentHistoryPanel({ feature, projectId, agent, onClose }: Props) {
  const [tab, setTab] = useState<TabKey>('all');
  const [section, setSection] = useState<'outcome' | 'history'>('outcome');
  const [calculationOpen, setCalculationOpen] = useState(false);
  const isOnboarding = `${agent.agent_name} ${agent.feature}`.toLowerCase().includes('onboard');
  const isDischarge = `${agent.agent_name} ${agent.feature}`.toLowerCase().includes('discharge');
  const outcomeNoun = isOnboarding ? 'onboardings' : isDischarge ? 'patient cases' : 'business tasks';
  const outcomeAction = isOnboarding ? 'onboarding' : isDischarge ? 'discharge-summary generation' : `${feature} work`;
  const outcomeUnit = agent.outcome_unit ?? 'outcome delivered';
  const outcomeCountLabel = agent.outcome_count_label ?? 'outcomes supported';
  const completedOutcomeLabel = outcomeCountLabel.replace(/\s+completed\s*$/i, '');
  const capacityDays = agent.human_hours_saved == null ? null : agent.human_hours_saved / 8;
  const [history, setHistory] = useState<ActionItemHistoryEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [reverting, setReverting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchHistory = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const res = await api.actionItems.history(projectId, feature);
      setHistory(res.history);
    } catch {
      setError('Failed to load history.');
    } finally {
      setIsLoading(false);
    }
  }, [feature, projectId]);

  useEffect(() => { fetchHistory(); }, [fetchHistory]);

  const handleRevert = async (actionItemId: string) => {
    setReverting(actionItemId);
    try {
      await api.actionItems.revert(actionItemId, projectId);
      await fetchHistory();
    } catch {
      setError('Revert failed. The item may already be in an open state.');
    } finally {
      setReverting(null);
    }
  };

  const filtered = tab === 'all'
    ? history
    : tab === 'system_prompt'
      ? history.filter(e => e.kind === 'prompt_compress')
      : history.filter(e => KIND_TO_TAB[e.kind] === tab);

  const panel = (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-900/20 backdrop-blur-sm" onClick={onClose} />
      <div className="relative w-full max-w-2xl max-h-[88vh] rounded-2xl bg-white shadow-2xl flex flex-col overflow-hidden">
        {/* Header */}
        <div className="flex items-center gap-3 px-5 py-4 border-b border-slate-200">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900 truncate">{agent.agent_name}</h2>
              <span className="shrink-0 rounded-full bg-emerald-50 px-2 py-1 text-[10px] font-semibold text-emerald-700">
                {agent.status.replace('_', ' ')}
              </span>
            </div>
            <p className="text-xs text-slate-500 font-mono truncate">{feature}</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100 transition-colors">
            <X className="h-4 w-4 text-slate-500" />
          </button>
        </div>

        <div className="flex border-b border-slate-200 px-5">
          {(['outcome', 'history'] as const).map(key => (
            <button
              key={key}
              onClick={() => setSection(key)}
              className={`py-3 px-3 text-xs font-semibold border-b-2 ${
                section === key ? 'border-slate-800 text-slate-900' : 'border-transparent text-slate-500'
              }`}
            >
              {key === 'outcome' ? 'Business outcome' : 'Version history'}
            </button>
          ))}
        </div>

        {section === 'outcome' ? (
          <div className="overflow-y-auto p-5 space-y-5">
            <div className="rounded-2xl border border-emerald-100 bg-gradient-to-br from-emerald-50 to-white p-5">
              <div className="flex items-start gap-3">
                <div className="rounded-xl bg-emerald-500 p-2.5 text-white">
                  <Sparkles className="h-5 w-5" />
                </div>
                <div>
                  <p className="text-xs font-bold uppercase tracking-wider text-emerald-700">Business outcome</p>
                  <p className="mt-1 text-xl font-bold leading-snug text-slate-900">
                    {fmtUsd(agent.net_value_usd ?? 0)} of operating value created
                  </p>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">
                    The {agent.agent_name} successfully completed {agent.successful_tasks.toLocaleString()} {completedOutcomeLabel.toLowerCase()} by automating {outcomeAction}.
                  </p>
                  <p className="mt-2 text-xs font-medium text-emerald-700">
                    {agent.roi_pct == null ? 'Return is not available yet' : `${(agent.roi_pct / 100 + 1).toFixed(1)}x return on AI investment`}
                  </p>
                </div>
              </div>
            </div>
            <div className="grid grid-cols-3 gap-3">
              <div className="rounded-xl border border-slate-200 bg-white px-3 py-3 shadow-sm">
                <p className="text-[10px] uppercase tracking-wide font-bold text-slate-400">Workforce equivalent</p>
                <p className="mt-1 text-lg font-bold font-mono text-slate-800">
                  {capacityDays == null ? '—' : `${capacityDays.toFixed(1)} days`}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white px-3 py-3 shadow-sm">
                <p className="text-[10px] uppercase tracking-wide font-bold text-slate-400">Total spend</p>
                <p className="mt-1 text-lg font-bold font-mono text-slate-800">{fmtUsd3(agent.observed_llm_spend_usd)}</p>
                <p className="mt-1 text-[11px] font-medium text-slate-400">
                  Cost per {outcomeUnit}: <span className="font-mono normal-case">{agent.cost_per_outcome_usd == null ? '—' : fmtUnitCost(agent.cost_per_outcome_usd)}</span>
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white px-3 py-3 shadow-sm">
                <p className="text-[10px] uppercase tracking-wide font-bold text-slate-400">{outcomeCountLabel}</p>
                <p className="mt-1 text-lg font-bold font-mono text-slate-800">{agent.successful_tasks.toLocaleString()}</p>
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 overflow-hidden">
              <button onClick={() => setCalculationOpen(v => !v)} className="w-full flex items-center justify-between px-4 py-3 text-left hover:bg-slate-50">
                <span className="text-sm font-semibold text-slate-800">Human Cost</span>
                <span className="text-xs text-slate-400">{calculationOpen ? 'Hide' : 'View assumptions'}</span>
              </button>
              {calculationOpen && <div className="border-t border-slate-200 p-4">
                <div className="flex items-center justify-between gap-2 text-center">
                  <FormulaStep icon={CheckCircle2} value={agent.successful_tasks.toLocaleString()} label={outcomeNoun} color="text-blue-600" />
                  <span className="text-xl text-slate-300">×</span>
                  <FormulaStep icon={Clock3} value={agent.human_minutes_per_task == null ? '—' : `${agent.human_minutes_per_task} min`} label="human time per task" color="text-emerald-600" />
                  <span className="text-xl text-slate-300">×</span>
                  <FormulaStep icon={Coins} value={agent.market_hourly_rate == null ? '—' : `${agent.market_currency ?? 'USD'} ${agent.market_hourly_rate}/hr`} label={agent.human_role ?? 'market rate'} color="text-violet-600" />
                  <span className="text-xl text-slate-300">=</span>
                  <FormulaStep icon={Coins} value={agent.human_value_avoided_usd == null ? '—' : fmtUsd(agent.human_value_avoided_usd)} label="human value avoided" color="text-emerald-600" />
                </div>
                <p className="mt-4 rounded-xl bg-slate-50 px-3 py-2.5 text-xs text-slate-600">
                  ROI = (human value avoided − AI spend) ÷ AI spend. AI spend: <span className="font-semibold">{fmtUsd(agent.observed_llm_spend_usd)}</span> · Confidence: <span className="font-semibold">{agent.confidence == null ? '—' : `${Math.round(agent.confidence * 100)}%`}</span>
                </p>
              </div>}
            </div>
          </div>
        ) : (
        <>
        {/* Tabs */}
        <div className="border-b border-slate-200 overflow-x-auto">
          <div className="flex min-w-max px-5">
            {TABS.map(t => (
              <button
                key={t.key}
                onClick={() => setTab(t.key)}
                className={`py-2.5 px-3 text-xs font-medium border-b-2 transition-colors whitespace-nowrap ${
                  tab === t.key
                    ? 'border-slate-800 text-slate-900'
                    : 'border-transparent text-slate-500 hover:text-slate-700'
                }`}
              >
                {t.label}
                {t.key !== 'all' && (
                  <span className="ml-1.5 text-[10px] text-slate-400">
                    {history.filter(e =>
                      t.key === 'system_prompt'
                        ? e.kind === 'prompt_compress'
                        : KIND_TO_TAB[e.kind] === t.key
                    ).length || ''}
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-3">
          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 flex items-center gap-2">
              <span>{error}</span>
              <button onClick={() => setError(null)} className="ml-auto"><X className="h-3.5 w-3.5" /></button>
            </div>
          )}

          {isLoading ? (
            <div className="space-y-3">
              {[1, 2, 3].map(n => (
                <div key={n} className="border border-slate-100 rounded-lg px-4 py-3 animate-pulse">
                  <div className="h-3.5 w-32 bg-slate-100 rounded mb-2" />
                  <div className="h-3 w-48 bg-slate-100 rounded" />
                </div>
              ))}
            </div>
          ) : filtered.length === 0 ? (
            <div className="border border-dashed border-slate-200 rounded-lg px-4 py-10 text-center">
              <p className="text-sm text-slate-400">No optimization history for this {tab === 'all' ? 'feature' : 'lever'} yet</p>
            </div>
          ) : (
            filtered.map(entry => (
              <HistoryEntry
                key={entry.id}
                entry={entry}
                onRevert={handleRevert}
                reverting={reverting}
              />
            ))
          )}
        </div>
        </>
        )}
      </div>
    </div>
  );

  return createPortal(panel, document.body);
}

function fmtUsd(value: number): string {
  return fmtUsd3(value);
}

function fmtUnitCost(value: number): string {
  return fmtUsd3(value);
}

function FormulaStep({ icon: Icon, value, label, color }: { icon: typeof CheckCircle2; value: string; label: string; color: string }) {
  return (
    <div className="min-w-0 flex-1">
      <Icon className={`mx-auto h-5 w-5 ${color}`} />
      <p className="mt-1 text-sm font-bold text-slate-800">{value}</p>
      <p className="mt-0.5 text-[10px] leading-tight text-slate-400">{label}</p>
    </div>
  );
}
