'use client';

/**
 * Eval scores — every eval-gated action item with its `aep-eval-{id}` score.
 *
 * In-dashboard counterpart of the Langfuse scores page: the eval gate links here
 * when NEXT_PUBLIC_LANGFUSE_URL is not configured.
 */
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Loader2, PlayCircle, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import type { ActionItemRow, EvalScoreResponse } from '@/lib/types';
import { KIND_DISPLAY } from '@/lib/format';
import { ProjectSelect } from '@/components/shared/ProjectSelect';
import { Toolbar } from '@/components/ui/Toolbar';
import { Surface } from '@/components/ui/Surface';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { EmptyState } from '@/components/ui/EmptyState';
import { StatusBadge } from '@/components/ui/StatusBadge';
import { MetricLabel, MetricValue, MetricCaption } from '@/components/ui/Metric';

const DEFAULT_THRESHOLD = 0.7;

type ScoreMap = Record<string, EvalScoreResponse | null>;

function agentOf(item: ActionItemRow): string {
  const s = item.scope as Record<string, unknown>;
  return String(s.agent_name ?? s.feature ?? item.project_id);
}

export function ScoresView() {
  const [projects, setProjects] = useState<string[]>([]);
  const [project, setProject] = useState('');
  const [items, setItems] = useState<ActionItemRow[]>([]);
  const [scores, setScores] = useState<ScoreMap>({});
  const [isLoading, setIsLoading] = useState(false);
  const [running, setRunning] = useState<string | null>(null);

  useEffect(() => {
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((data: { projects?: string[] }) => setProjects(data.projects ?? []))
      .catch(() => {});
  }, []);

  const fetchAll = useCallback(async () => {
    setIsLoading(true);
    try {
      const res = await api.actionItems.list(project || undefined, 'open,applied');
      const gated = res.items.filter(i => i.quality_risk === 'eval_required');
      setItems(gated);
      const entries = await Promise.all(
        gated.map(async i => [i.id, await api.actionItems.evalScore(i.id, i.project_id ?? undefined).catch(() => null)] as const),
      );
      setScores(Object.fromEntries(entries));
    } catch (e) {
      console.error(e);
    } finally {
      setIsLoading(false);
    }
  }, [project]);

  useEffect(() => { fetchAll(); }, [fetchAll]);

  const runEval = async (item: ActionItemRow) => {
    setRunning(item.id);
    try {
      await api.actionItems.triggerEval(item.id, item.project_id ?? undefined);
      const score = await api.actionItems.evalScore(item.id, item.project_id ?? undefined);
      setScores(prev => ({ ...prev, [item.id]: score }));
    } catch (e) {
      console.error(e);
    } finally {
      setRunning(null);
    }
  };

  const scored = items.filter(i => typeof scores[i.id]?.eval_score === 'number');
  const values = scored.map(i => scores[i.id]!.eval_score as number);
  const passed = scored.filter(i => (scores[i.id]!.eval_score as number) >= (scores[i.id]!.threshold ?? DEFAULT_THRESHOLD));
  const mean = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;

  return (
    <div className="space-y-8">
      <div className="max-w-2xl space-y-2 -mt-2">
        <h1 className="sr-only">Eval scores</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Quality scores behind the eval gate. A cost lever can only be applied once its{' '}
          <code className="text-caption">aep-eval-&#123;id&#125;</code> score clears the threshold.
        </p>
      </div>

      <Toolbar>
        <ProjectSelect value={project} onChange={setProject} projects={projects} className="flex-shrink-0" />
        <span className="ml-auto text-caption text-graphite-500" aria-live="polite">
          {isLoading ? 'Loading…' : null}
        </span>
      </Toolbar>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
        <Surface>
          <MetricLabel>Gated items</MetricLabel>
          <MetricValue>{items.length}</MetricValue>
          <MetricCaption>{scored.length} evaluated · {items.length - scored.length} awaiting eval</MetricCaption>
        </Surface>
        <Surface>
          <MetricLabel>Pass rate</MetricLabel>
          <MetricValue>{scored.length ? `${Math.round((passed.length / scored.length) * 100)}%` : '—'}</MetricValue>
          <MetricCaption>{passed.length} of {scored.length} at or above {DEFAULT_THRESHOLD}</MetricCaption>
        </Surface>
        <Surface>
          <MetricLabel>Mean score</MetricLabel>
          <MetricValue>{mean !== null ? mean.toFixed(2) : '—'}</MetricValue>
          <MetricCaption>Across evaluated items</MetricCaption>
        </Surface>
      </div>

      <Surface padding="none" className="overflow-hidden">
        <div className="px-5 pt-5 pb-3 border-b border-graphite-100/90">
          <SectionHeader
            title="Scores by action item"
            description="Run an eval to sample recent traces and score the candidate change."
            className="mb-0"
          />
        </div>
        {items.length === 0 && !isLoading ? (
          <div className="p-5">
            <EmptyState
              icon={ShieldCheck}
              title="No eval-gated action items"
              description="Model downgrades and prompt compression are gated on eval scores. None are open for this project."
              action={{ label: 'Open Optimize', href: '/optimize' }}
            />
          </div>
        ) : (
          <ul className="divide-y divide-graphite-100/90">
            {items.map(item => {
              const s = scores[item.id];
              const value = typeof s?.eval_score === 'number' ? s.eval_score : null;
              const threshold = s?.threshold ?? DEFAULT_THRESHOLD;
              const ok = value !== null && value >= threshold;
              return (
                <li key={item.id} className="px-5 py-4 flex flex-col sm:flex-row sm:items-center gap-3">
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2 mb-1">
                      <span className="text-body-sm font-semibold text-graphite-900">{agentOf(item)}</span>
                      <StatusBadge tone="neutral">{KIND_DISPLAY[item.kind] ?? item.kind}</StatusBadge>
                      {value === null
                        ? <StatusBadge tone="warning">Awaiting eval</StatusBadge>
                        : ok
                          ? <StatusBadge tone="success">Passed</StatusBadge>
                          : <StatusBadge tone="danger">Below threshold</StatusBadge>}
                    </div>
                    <p className="text-caption text-graphite-500 font-mono break-all">aep-eval-{item.id}</p>
                  </div>
                  <div className="w-full sm:w-56 flex-shrink-0">
                    <div className="flex justify-between text-caption text-graphite-500 mb-1 tabular-nums">
                      <span>{value !== null ? value.toFixed(3) : '—'}</span>
                      <span>threshold {threshold}</span>
                    </div>
                    <div className="relative h-2 rounded-full bg-canvas-100 overflow-hidden">
                      {value !== null && (
                        <div
                          className={`h-full rounded-full ${ok ? 'bg-success-500' : 'bg-danger-500'}`}
                          style={{ width: `${Math.min(100, value * 100)}%` }}
                        />
                      )}
                      <div className="absolute top-0 h-full w-px bg-graphite-500" style={{ left: `${threshold * 100}%` }} />
                    </div>
                    {s?.per_trace_scores?.length ? (
                      <p className="mt-1 text-caption text-graphite-400">{s.per_trace_scores.length} traces scored</p>
                    ) : null}
                  </div>
                  <button
                    onClick={() => runEval(item)}
                    disabled={running === item.id}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold border border-graphite-200 bg-white text-graphite-700 hover:bg-canvas-50 transition-colors disabled:opacity-60 flex-shrink-0"
                  >
                    {running === item.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PlayCircle className="h-3.5 w-3.5" />}
                    {value === null ? 'Run eval' : 'Re-run'}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <div className="px-5 py-3 bg-canvas-50/50 border-t border-graphite-100/90 text-caption text-graphite-500">
          Passed items can be applied from{' '}
          <Link href="/optimize" className="font-medium text-accent-600 hover:text-accent-700">Optimize</Link>.
        </div>
      </Surface>
    </div>
  );
}
