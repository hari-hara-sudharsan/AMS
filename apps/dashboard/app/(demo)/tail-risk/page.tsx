'use client';

import { useState, useEffect } from 'react';
import { AlertTriangle, RefreshCw, Megaphone, BarChart3, Package, ArrowUpRight, ChevronLeft, ChevronRight, type LucideIcon } from 'lucide-react';
import { api } from '../../../lib/api';
import { type TimeWindow, windowToIso, DEFAULT_TIME_WINDOW } from '../../../lib/time';
import type {
  RunawaySessionsResponse,
  RetrySessionsResponse,
} from '../../../lib/types';
import { SkeletonTableRows, SkeletonMetricTile } from '../../../components/shared/SkeletonCard';
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { SegmentedControl, Toolbar } from '@/components/ui/Toolbar';
import { isAmsPreviewMode } from '../../../lib/demo/mode';
import { TailRiskWorkspace } from '../../../components/preview/TailRiskWorkspace';
import { usePreviewRevision } from '../../../lib/demo/PreviewPortfolioProvider';

function DataBar({ project, projects, timeWindow, setProject, setTimeWindow, isLoading, isSyncing, onSync }: {
  project: string; projects: string[]; timeWindow: TimeWindow;
  setProject: (p: string) => void; setTimeWindow: (w: TimeWindow) => void; isLoading: boolean;
  isSyncing: boolean; onSync: () => void;
}) {
  return (
    <Toolbar>
      <ProjectSelect value={project} onChange={setProject} projects={projects} className="flex-shrink-0" />
      <SegmentedControl
        value={timeWindow}
        options={['24h', '7d', '30d', '90d'] as const}
        onChange={setTimeWindow}
      />
      <button
        type="button"
        onClick={onSync}
        disabled={isSyncing || isLoading}
        title="Re-fetch runaway-session data for all projects"
        className="ml-auto flex items-center h-9 gap-1.5 px-3.5 rounded-xl text-xs font-medium border border-graphite-200 text-graphite-700 hover:bg-canvas-50 disabled:opacity-50 disabled:cursor-not-allowed transition-colors duration-200 bg-white flex-shrink-0 ams-focus-ring"
      >
        <RefreshCw size={14} className={isSyncing ? 'animate-spin' : ''} aria-hidden />
        {isSyncing ? 'Syncing' : 'Sync'}
      </button>
    </Toolbar>
  );
}

function formatCost(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  if (value < 0.01) return '$<0.01';
  return `$${value.toFixed(4)}`;
}

function formatTs(iso: string): string {
  try {
    const d = new Date(iso);
    const month = d.toLocaleString(undefined, { month: 'short' });
    const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false });
    return `${d.getDate()} ${month}, ${time}`;
  } catch { return iso; }
}

function MetricTile({ icon: Icon, label, value, sub }: {
  icon: LucideIcon;
  label: string; value: string; sub: string;
}) {
  return (
    <div className="relative flex-1 min-w-36 rounded-2xl p-4 border border-graphite-200/70 shadow-ams-sm bg-white/95">
      <div className="flex items-center gap-1.5 mb-2">
        <Icon size={13} className="text-graphite-500" strokeWidth={1.75} />
        <span className="text-[10px] font-semibold text-graphite-500 uppercase tracking-[0.1em]">{label}</span>
      </div>
      <div className="text-lg font-semibold tabular-nums text-graphite-950">{value}</div>
      <div className="text-caption text-graphite-500 mt-1">{sub}</div>
      <ArrowUpRight size={12} className="absolute bottom-3 right-3 text-graphite-300" aria-hidden />
    </div>
  );
}

interface AnnotatedSession {
  trace_id: string;
  name: string;
  agent_name: string | null;
  feature: string | null;
  cost_usd: number;
  timestamp: string;
  guardrail_breached: boolean;
  iterations?: number | null;
  retries?: number | null;
  tool_repeats?: number | null;
  project?: string;
}

interface RetryBucket {
  label: string;
  runaway_count: number;
  breach_count: number;
  runaway_cost_usd: number;
}

function bucketCount(fromIso: string, toIso: string): number {
  const days = (new Date(toIso).getTime() - new Date(fromIso).getTime()) / 86_400_000;
  if (days <= 1) return 6;
  if (days <= 7) return 7;
  return 6;
}

function buildBuckets(fromIso: string, toIso: string, n: number): { label: string; from: string; to: string }[] {
  const fromDate = new Date(fromIso);
  const toDate = new Date(toIso);
  const multiDay = (toDate.getTime() - fromDate.getTime()) > 86_400_000;

  if (!multiDay) {
    // Sub-day: equal-duration buckets from fromMs
    const fromMs = fromDate.getTime();
    const bucketMs = (toDate.getTime() - fromMs) / n;
    return Array.from({ length: n }, (_, i) => {
      const bFrom = new Date(fromMs + i * bucketMs);
      const bTo = new Date(fromMs + (i + 1) * bucketMs);
      return { label: bFrom.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }), from: bFrom.toISOString(), to: bTo.toISOString() };
    });
  }

  // Multi-day: anchor backwards from today's midnight so the last bucket
  // always covers today, preventing cross-midnight mis-labeling.
  const dayMs = 86_400_000;
  const todayMidnight = new Date(toDate.getFullYear(), toDate.getMonth(), toDate.getDate());
  const totalDays = Math.max(n, Math.round((toDate.getTime() - fromDate.getTime()) / dayMs));
  const daysPerBucket = Math.max(1, Math.floor(totalDays / n));

  return Array.from({ length: n }, (_, i) => {
    const stepsBack = n - 1 - i;
    const bFrom = new Date(todayMidnight.getTime() - stepsBack * daysPerBucket * dayMs);
    const bTo = i === n - 1
      ? toDate
      : new Date(todayMidnight.getTime() - (stepsBack - 1) * daysPerBucket * dayMs);
    return { label: bFrom.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }), from: bFrom.toISOString(), to: bTo.toISOString() };
  });
}

export default function TailRiskPage() {
  const previewRevision = usePreviewRevision();
  void previewRevision;
  const [project, setProject] = useState('');
  const [projects, setProjects] = useState<string[]>([]);
  const [timeWindow, setTimeWindow] = useState<TimeWindow>(DEFAULT_TIME_WINDOW);
  const [isLoading, setIsLoading] = useState(true);

  const [runaway, setRunaway] = useState<RunawaySessionsResponse | null>(null);
  const [runawayAnnotated, setRunawayAnnotated] = useState<AnnotatedSession[]>([]);
  const [retrySessions, setRetrySessions] = useState<RetrySessionsResponse | null>(null);
  const [retrySessionsAnnotated, setRetrySessionsAnnotated] = useState<AnnotatedSession[]>([]);

  const [retryBuckets, setRetryBuckets] = useState<RetryBucket[]>([]);
  // 'retry' = failure-driven retry loops (ae.retries / ae.tool_repeats);
  // 'runaway' = fallback to cost-above-P95 sessions when no retry loops exist.
  const [trendSource, setTrendSource] = useState<'retry' | 'runaway'>('retry');
  const [selectedBucket, setSelectedBucket] = useState<number | null>(null);
  const [runawayPage, setRunawayPage] = useState(0);

  // Sync state
  const [refreshTick, setRefreshTick] = useState(0);
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);

  useEffect(() => {
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((data: { projects?: string[] }) => setProjects(data.projects ?? []))
      .catch(() => {});
    // Fetch last sync time on mount
    fetch('/api/metrics/tail-risk-sync-status')
      .then(r => r.json())
      .then((data: { last_run_at?: string | null }) => {
        if (data.last_run_at) setLastSyncedAt(new Date(data.last_run_at));
      })
      .catch(() => {});
  }, []);


  async function handleSync() {
    if (isSyncing) return;
    setIsSyncing(true);
    const prevLastRunAt = lastSyncedAt?.toISOString() ?? null;
    try {
      // Fire-and-forget POST — returns immediately with { status: 'started' }.
      await fetch('/api/metrics/tail-risk-sync', { method: 'POST' });
      // Poll status until is_running flips to false and last_run_at updates.
      let pollCount = 0;
      const pollId = setInterval(async () => {
        pollCount++;
        if (pollCount > 120) { // 120 × 3s = 6 min max
          clearInterval(pollId);
          setIsSyncing(false);
          return;
        }
        try {
          const r = await fetch('/api/metrics/tail-risk-sync-status');
          const data: { last_run_at?: string | null; is_running?: boolean } = await r.json();
          if (!data.is_running && data.last_run_at && data.last_run_at !== prevLastRunAt) {
            clearInterval(pollId);
            setLastSyncedAt(new Date(data.last_run_at));
            setIsSyncing(false);
            setRefreshTick(t => t + 1); // re-run data fetch with warm cache
          }
        } catch { /* ignore poll errors */ }
      }, 3000);
    } catch {
      setIsSyncing(false);
    }
  }

  useEffect(() => {
    setIsLoading(true);
    const { from, to } = windowToIso(timeWindow);

    async function doFetch() {
      if (project) {
        const filters = { project, from, to };
        const [rw, rs] = await Promise.all([
          api.metrics.runawaySessions({ ...filters, limit: 50 }).catch(() => null),
          api.metrics.retrySessions({ ...filters, limit: 200 }).catch(() => null),
        ]);
        setRunaway(rw); setRetrySessions(rs);
        setRunawayAnnotated([]); setRetrySessionsAnnotated([]);
      } else {
        const filters = { project: 'all', from, to };
        const [rw, rs] = await Promise.all([
          api.metrics.runawaySessions({ ...filters, limit: 50 }).catch(() => null),
          api.metrics.retrySessions({ ...filters, limit: 200 }).catch(() => null),
        ]);
        setRunaway(rw); setRetrySessions(rs);
        setRunawayAnnotated([]); setRetrySessionsAnnotated([]);
      }
    }

    doFetch().catch(() => {}).finally(() => setIsLoading(false));
  }, [project, timeWindow, projects, refreshTick]);

  // Reset selected bucket when project or window changes
  useEffect(() => { setSelectedBucket(null); setRunawayPage(0); }, [project, timeWindow, refreshTick]);

  // Bucket sessions by timestamp for the Agent Retry Trend chart. Primary source:
  // retry-loop sessions (ae.retries > 0 / ae.tool_repeats > 0). When the workload has
  // loops but no failure-driven retries (retries stamped 0), fall back to runaway
  // sessions (cost above P95) so the trend viz matches the summary tiles.
  useEffect(() => {
    const retrySrc = retrySessions ? retrySessions.sessions : retrySessionsAnnotated;
    const runawaySrc = runaway ? runaway.sessions : runawayAnnotated;
    const useRetry = retrySrc.length > 0;
    setTrendSource(useRetry ? 'retry' : 'runaway');
    const sessions = useRetry ? retrySrc : runawaySrc;
    if (sessions.length === 0) { setRetryBuckets([]); return; }
    const { from, to } = windowToIso(timeWindow);
    const n = bucketCount(from, to);
    const buckets = buildBuckets(from, to, n);
    const fromMs = new Date(from).getTime();
    const bucketMs = (new Date(to).getTime() - fromMs) / n;
    const counts = new Array(n).fill(0);
    const breaches = new Array(n).fill(0);
    const costs = new Array(n).fill(0);
    for (const s of sessions) {
      const idx = Math.min(n - 1, Math.max(0, Math.floor((new Date(s.timestamp).getTime() - fromMs) / bucketMs)));
      counts[idx]++;
      if (s.guardrail_breached) breaches[idx]++;
      costs[idx] += s.cost_usd;
    }
    setRetryBuckets(buckets.map((b, i) => ({
      label: b.label,
      runaway_count: counts[i],
      breach_count: breaches[i],
      runaway_cost_usd: costs[i],
    })));
  }, [retrySessions, retrySessionsAnnotated, runaway, runawayAnnotated, timeWindow]);

  // Derived summary metrics
  const totalRunawaySessions = runaway?.total_above_threshold
    ?? (runawayAnnotated.length > 0 ? runawayAnnotated.length : 0);
  const maxCost = runaway?.max_cost_usd ?? null;
  const estWaste = runaway?.estimated_waste_usd ?? null;

  const maxBucketCount = retryBuckets.length > 0 ? Math.max(...retryBuckets.map(b => b.runaway_count), 1) : 1;
  const totalRetryTrendCost = retryBuckets.reduce((s, b) => s + b.runaway_cost_usd, 0);

  // Pagination for Active Runaway Detection
  const RUNAWAY_PAGE_SIZE = 10;
  const runawayRowCount = runaway ? runaway.sessions.length : runawayAnnotated.length;
  const runawayPageCount = Math.max(1, Math.ceil(runawayRowCount / RUNAWAY_PAGE_SIZE));
  const runawayPageStart = Math.min(runawayPage, runawayPageCount - 1) * RUNAWAY_PAGE_SIZE;

  return (
    <div className="space-y-8">
      <div className="max-w-2xl space-y-2 -mt-2">
        <h1 className="sr-only">Tail Risk &amp; Anomaly Monitor</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Session cost distribution, runaway agents, and retry loops that may need attention.
        </p>
      </div>

      {isAmsPreviewMode() && <TailRiskWorkspace projectFilter={project || undefined} />}

      <DataBar
        project={project}
        projects={projects}
        timeWindow={timeWindow}
        setProject={setProject}
        setTimeWindow={setTimeWindow}
        isLoading={isLoading}
        isSyncing={isSyncing}
        onSync={handleSync}
      />

      {/* Retry Trend */}
      <div className="bg-white border border-slate-200 rounded-xl p-4">
        <div className="flex items-center gap-2 mb-4">
          <RefreshCw size={14} className="text-red-500" />
          <h3 className="text-sm font-semibold text-slate-800">Agent Retry Trend</h3>
          <span className="text-[10px] text-slate-400">· {timeWindow} · {project || 'all projects'}</span>
        </div>

        {/* Summary metric tiles */}
        {isLoading ? (
          <div className="flex gap-3 flex-wrap mb-4">
            {[0, 1, 2].map(i => <SkeletonMetricTile key={i} />)}
          </div>
        ) : (
          <div className="flex gap-3 flex-wrap mb-4">

            <MetricTile
              icon={Megaphone}
              label="Runaway Sessions"
              value={String(totalRunawaySessions)}
              sub="above P95 threshold"
            />
            <MetricTile
              icon={BarChart3}
              label="Max Cost"
              value={maxCost != null ? formatCost(maxCost) : '—'}
              sub="highest session in window"
            />
            <MetricTile
              icon={Package}
              label="Est. Waste"
              value={estWaste != null ? formatCost(estWaste) : '–'}
              sub="above P50 baseline"
            />
          </div>
        )}

        {/* Retry trend chart — single project only */}
        {retryBuckets.every(b => b.runaway_count === 0) ? (
          <div className="bg-slate-50 rounded-xl p-4 text-center">
            <p className="text-xs font-semibold text-slate-500 mb-1">No retry loops or runaway sessions in window</p>
            <p className="text-[11px] text-slate-400 max-w-xs mx-auto">
              Agents are operating within normal cost bounds — no failure-driven retries
              (<code className="bg-slate-100 px-1 rounded font-mono">ae.retries</code>),
              tool-call loops, or sessions above the P95 cost threshold.
            </p>
          </div>
        ) : (
          <div className="space-y-1.5">
            {retryBuckets.map((b, i) => {
              const { from: fromIso, to: toIso } = windowToIso(timeWindow);
              const n = bucketCount(fromIso, toIso);
              const fromMs = new Date(fromIso).getTime();
              const bucketMs = (new Date(toIso).getTime() - fromMs) / n;
              const bFrom = fromMs + i * bucketMs;
              const bTo = fromMs + (i + 1) * bucketMs;
              const bucketSessions = (trendSource === 'retry'
                ? (retrySessions ? retrySessions.sessions : retrySessionsAnnotated)
                : (runaway ? runaway.sessions : runawayAnnotated)
              ).filter(s => {
                const t = new Date(s.timestamp).getTime();
                return t >= bFrom && t < bTo;
              });
              const isSelected = selectedBucket === i;
              return (
                <div key={i}>
                  <div
                    className={`flex items-center gap-2 cursor-pointer rounded px-1 -mx-1 transition-colors ${b.runaway_count > 0 ? 'hover:bg-slate-50' : ''}`}
                    onClick={() => b.runaway_count > 0 && setSelectedBucket(isSelected ? null : i)}
                  >
                    <div className="w-14 text-[10px] text-right text-slate-400 shrink-0">{b.label}</div>
                    <div className="flex-1 bg-slate-100 rounded-sm overflow-hidden h-5 relative">
                      <div
                        className="h-full bg-red-300 rounded-sm transition-all"
                        style={{ width: `${Math.max(b.runaway_count > 0 ? 2 : 0, (b.runaway_count / maxBucketCount) * 100)}%` }}
                      />
                      {b.breach_count > 0 && (
                        <div
                          className="absolute top-0 left-0 h-full bg-red-600 rounded-sm transition-all"
                          style={{ width: `${Math.max(2, (b.breach_count / maxBucketCount) * 100)}%` }}
                          title={`${b.breach_count} guardrail breach${b.breach_count > 1 ? 'es' : ''}`}
                        />
                      )}
                    </div>
                    <div className="w-6 text-[10px] text-slate-500 shrink-0 text-right">{b.runaway_count}</div>
                    {b.runaway_cost_usd > 0 && (
                      <div className="w-16 text-[10px] text-right font-mono text-red-500 shrink-0">
                        {formatCost(b.runaway_cost_usd)}
                      </div>
                    )}
                  </div>
                  {isSelected && bucketSessions.length > 0 && (
                    <div className="ml-16 mt-1 mb-2 border border-slate-200 rounded-lg overflow-hidden">
                      <table className="w-full text-[11px]">
                        <thead>
                          <tr className="bg-slate-50 border-b border-slate-200">
                            <th className="text-left px-2 py-1 font-semibold text-slate-500">Agent</th>
                            <th className="text-left px-2 py-1 font-semibold text-slate-500">Feature</th>
                            <th className="text-right px-2 py-1 font-semibold text-slate-500">Cost</th>
                            <th className="text-left px-2 py-1 font-semibold text-slate-500">Time</th>
                          </tr>
                        </thead>
                        <tbody>
                          {bucketSessions.sort((a, b) => (b.iterations ?? 0) - (a.iterations ?? 0)).map(s => (
                            <tr key={s.trace_id} className="border-b border-slate-100 last:border-0 hover:bg-slate-50">
                              <td className="px-2 py-1 text-slate-600">
                                {s.guardrail_breached && (
                                  <span className="inline-block w-1.5 h-1.5 rounded-full bg-red-500 mr-1 align-middle" title="Guardrail breach" />
                                )}
                                {s.agent_name ?? '—'}
                              </td>
                              <td className="px-2 py-1 text-slate-500">{s.feature ?? '—'}</td>
                              <td className="px-2 py-1 text-right font-mono font-semibold text-red-600">{formatCost(s.cost_usd)}</td>
                              <td className="px-2 py-1 text-slate-400 whitespace-nowrap">{formatTs(s.timestamp)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              );
            })}
            <div className="flex items-center gap-3 mt-2 pt-2 border-t border-slate-100">
              <div className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-red-300 inline-block" />
                <span className="text-[10px] text-slate-400">{trendSource === 'retry' ? 'Retry-loop sessions' : 'Runaway sessions'}</span>
              </div>
              <div className="flex items-center gap-1">
                <span className="w-2.5 h-2.5 rounded-sm bg-red-600 inline-block" />
                <span className="text-[10px] text-slate-400">Guardrail breaches</span>
              </div>
              {totalRetryTrendCost > 0 && (
                <span className="ml-auto text-[10px] text-slate-500 font-medium">
                  Total {trendSource === 'retry' ? 'retry-loop' : 'runaway'} cost in window: <span className="font-mono text-red-600">{formatCost(totalRetryTrendCost)}</span>
                </span>
              )}
            </div>
          </div>
        )}

      </div>
      {/* Active Runaway Detection */}
      <div className="bg-white border border-slate-200 rounded-xl p-4">
        <div className="flex items-center gap-2 mb-3">
          <AlertTriangle size={14} className="text-red-500" />
          <h3 className="text-sm font-semibold text-slate-800">Active Runaway Detection</h3>
        </div>
        {isLoading ? (
          <div className="overflow-x-auto">
            <table className="w-full"><tbody><SkeletonTableRows cols={6} rows={4} /></tbody></table>
          </div>
        ) : runawayAnnotated.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-50">
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Project</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px] w-40">Session</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Agent</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Feature</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Cost</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Time</th>
                </tr>
              </thead>
              <tbody>
                {runawayAnnotated.slice(runawayPageStart, runawayPageStart + RUNAWAY_PAGE_SIZE).map(s => (
                  <tr key={s.trace_id} className="border-b border-slate-100 hover:bg-slate-50">
                    <td className="px-3 py-2.5 text-slate-600">{s.project ?? '—'}</td>
                    <td className="px-3 py-2.5 font-mono text-slate-600 truncate max-w-[10rem]">
                      {s.guardrail_breached && (
                        <span className="inline-block w-1.5 h-1.5 rounded-full bg-red-500 mr-1.5 align-middle" title="Guardrail breach" />
                      )}
                      {s.name}
                    </td>
                    <td className="px-3 py-2.5 text-slate-500">{s.agent_name ?? '—'}</td>
                    <td className="px-3 py-2.5 text-slate-500">{s.feature ?? '—'}</td>
                    <td className="px-3 py-2.5 font-mono font-semibold text-red-600">{formatCost(s.cost_usd)}</td>
                    <td className="px-3 py-2.5 text-slate-500 whitespace-nowrap">{formatTs(s.timestamp)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : !runaway || runaway.sessions.length === 0 ? (
          <p className="text-xs text-slate-400 py-3 text-center">No runaway sessions in window.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-50">
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px] w-40">Session</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Agent</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Feature</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Cost</th>
                  <th className="text-left px-3 py-2 font-semibold text-slate-500 uppercase tracking-wide text-[10px]">Time</th>
                </tr>
              </thead>
              <tbody>
                {runaway.sessions.slice(runawayPageStart, runawayPageStart + RUNAWAY_PAGE_SIZE).map(s => (
                  <tr key={s.trace_id} className="border-b border-slate-100 hover:bg-slate-50">
                    <td className="px-3 py-2.5 font-mono text-slate-600 truncate max-w-[10rem]">
                      {s.guardrail_breached && (
                        <span className="inline-block w-1.5 h-1.5 rounded-full bg-red-500 mr-1.5 align-middle" title="Guardrail breach" />
                      )}
                      {s.name}
                    </td>
                    <td className="px-3 py-2.5 text-slate-500">{s.agent_name ?? '—'}</td>
                    <td className="px-3 py-2.5 text-slate-500">{s.feature ?? '—'}</td>
                    <td className="px-3 py-2.5 font-mono font-semibold text-red-600">{formatCost(s.cost_usd)}</td>
                    <td className="px-3 py-2.5 text-slate-500 whitespace-nowrap">{formatTs(s.timestamp)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!isLoading && runawayRowCount > RUNAWAY_PAGE_SIZE && (
          <div className="flex items-center justify-between mt-3 pt-3 border-t border-slate-100">
            <span className="text-[11px] text-slate-400">
              {runawayPageStart + 1}–{Math.min(runawayPageStart + RUNAWAY_PAGE_SIZE, runawayRowCount)} of {runawayRowCount}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                onClick={() => setRunawayPage(p => Math.max(0, p - 1))}
                disabled={runawayPage === 0}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors bg-white"
              >
                <ChevronLeft size={12} />
                Prev
              </button>
              <span className="text-[11px] text-slate-500 px-1.5">
                Page {Math.min(runawayPage, runawayPageCount - 1) + 1} of {runawayPageCount}
              </span>
              <button
                onClick={() => setRunawayPage(p => Math.min(runawayPageCount - 1, p + 1))}
                disabled={runawayPage >= runawayPageCount - 1}
                className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors bg-white"
              >
                Next
                <ChevronRight size={12} />
              </button>
            </div>
          </div>
        )}
      </div>

    </div>
  );
}
