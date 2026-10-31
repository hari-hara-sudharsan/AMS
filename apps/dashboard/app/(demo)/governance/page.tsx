'use client';

import { useState, useEffect, useCallback, type ReactNode } from 'react';
import Link from 'next/link';
import { api } from '../../../lib/api';
import type { ActionItemListResponse } from '../../../lib/types';
import { DEFAULT_TIME_WINDOW, type TimeWindow } from '../../../lib/time';
import { effectiveSavingsYr, effectiveSavingsMo } from '../../../lib/savings';
import { SkeletonActionItem } from '../../../components/shared/SkeletonCard';
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { SegmentedControl, Toolbar } from '@/components/ui/Toolbar';
import { Surface } from '@/components/ui/Surface';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { EmptyState } from '@/components/ui/EmptyState';
import { StatusBadge, qualityRiskBadge } from '@/components/ui/StatusBadge';
import { CheckCircle2, Circle, ClipboardList } from 'lucide-react';

function fmt(n: number): string {
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(4)}`;
}

function kindLabel(kind: string): string {
  return kind.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

// Planned governance modules render a small, clearly-labelled sample of what
// they will show, so the page reads as a roadmap instead of empty boxes.
function PreviewBlock({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-graphite-200/90 bg-canvas-50/40 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-title-sm text-graphite-700">{title}</p>
        <StatusBadge tone="neutral">Coming soon</StatusBadge>
      </div>
      <p className="mt-1 text-caption text-graphite-500 max-w-2xl leading-relaxed">{description}</p>
      <div className="mt-4 opacity-80">{children}</div>
      <p className="mt-3 text-[11px] text-graphite-400 italic">Sample preview — illustrative values, not live data.</p>
    </div>
  );
}

type BarTone = 'accent' | 'success' | 'warning' | 'danger';

const BAR_CLASS: Record<BarTone, string> = {
  accent: 'bg-accent-500',
  success: 'bg-success-500',
  warning: 'bg-warning-500',
  danger: 'bg-danger-500',
};

function MiniBar({ label, value, pct, tone = 'accent' }: { label: string; value?: string; pct: number; tone?: BarTone }) {
  return (
    <div>
      <div className="flex justify-between gap-3 text-caption text-graphite-500 mb-1 tabular-nums">
        <span className="truncate">{label}</span>
        <span className="flex-shrink-0">{value ?? `${pct}%`}</span>
      </div>
      <div className="h-1.5 rounded-full bg-canvas-100 overflow-hidden">
        <div className={`h-full rounded-full ${BAR_CLASS[tone]}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

const READINESS: { label: string; pct: number; tone: BarTone }[] = [
  { label: 'Tag compliance', pct: 94, tone: 'success' },
  { label: 'Guardrail coverage', pct: 71, tone: 'warning' },
  { label: 'Eval cadence', pct: 66, tone: 'warning' },
  { label: 'Budget discipline', pct: 82, tone: 'success' },
];

const DECAY_FORCES: { name: string; status: 'Healthy' | 'Watch' | 'At risk'; note: string }[] = [
  { name: 'Model refresh', status: 'Watch', note: '2 agents on a model over 6 months old' },
  { name: 'Tag compliance', status: 'Healthy', note: '94% of spend fully tagged' },
  { name: 'Guardrail gaps', status: 'At risk', note: '3 agents without a budget cap' },
  { name: 'Eval cadence', status: 'Watch', note: 'Last eval run 9 days ago' },
  { name: 'Budget discipline', status: 'Healthy', note: '1 breach in the last 30 days' },
  { name: 'Observability', status: 'Healthy', note: '99.2% of calls traced' },
];

const DECAY_TONE = { Healthy: 'success', Watch: 'warning', 'At risk': 'danger' } as const;

const CHECKLIST: { item: string; done: boolean }[] = [
  { item: 'All six ae.* tags emitted by every agent', done: true },
  { item: 'Per-agent budget caps configured', done: false },
  { item: 'Eval gate threshold set (≥ 0.7)', done: true },
  { item: 'Weekly eval cadence scheduled', done: false },
  { item: 'Chargeback report shared with finance', done: true },
];

const GUARDRAIL_TEAMS: { label: string; pct: number; tone: BarTone }[] = [
  { label: 'claims-ops', pct: 88, tone: 'success' },
  { label: 'clinical-ops', pct: 74, tone: 'warning' },
  { label: 'retail-banking', pct: 61, tone: 'warning' },
  { label: 'patient-experience', pct: 42, tone: 'danger' },
];

const EXPERIMENTS: { name: string; cost: string; quality: string; ok: boolean }[] = [
  { name: 'gpt-5.6-terra → luna · customer-chat', cost: '−58%', quality: '−1.2%', ok: true },
  { name: 'Prompt compression · discharge', cost: '−39%', quality: '−0.4%', ok: true },
  { name: 'Semantic cache 0.88 · kyc', cost: '−22%', quality: '−4.9%', ok: false },
];

const OKRS: { label: string; value: string; pct: number }[] = [
  { label: 'claims-ops · target $0.040 / claim', value: 'actual $0.046', pct: 87 },
  { label: 'clinical-ops · target $0.120 / summary', value: 'actual $0.131', pct: 92 },
  { label: 'retail-banking · target $0.015 / chat', value: 'actual $0.022', pct: 68 },
];

export default function GovernancePage() {
  const [projects, setProjects] = useState<string[]>([]);
  const [projectMap, setProjectMap] = useState<Record<string, string>>({});
  const [project, setProject] = useState<string>('');
  const [timeWindow, setTimeWindow] = useState<TimeWindow>(DEFAULT_TIME_WINDOW);
  const [actionItems, setActionItems] = useState<ActionItemListResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  useEffect(() => {
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((data: { projects?: string[]; projectMap?: Record<string, string> }) => {
        const projs = data.projects ?? [];
        setProjects(projs);
        if (data.projectMap) setProjectMap(data.projectMap);
      })
      .catch(() => {});
  }, []);

  const fetchAll = useCallback(async () => {
    setIsLoading(true);
    try {
      const ai = await api.actionItems.list(project || undefined, 'open');
      setActionItems(ai);
    } catch (e) { console.error(e); }
    finally { setIsLoading(false); }
  }, [project]);

  useEffect(() => { fetchAll(); }, [fetchAll]);

  const openItems = actionItems?.items.filter(i => i.status === 'open') ?? [];

  return (
    <div className="space-y-8">
      <div className="max-w-2xl space-y-2 -mt-2">
        <h1 className="sr-only">Governance &amp; Continuous Improvement</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Track decay forces, FinOps readiness, and open optimization work — grounded in live action items where available.
        </p>
      </div>

      <Toolbar>
        <ProjectSelect value={project} onChange={setProject} projects={projects} className="flex-shrink-0" />
        <SegmentedControl
          value={timeWindow}
          options={['24h', '7d', '30d', '90d'] as const}
          onChange={setTimeWindow}
        />
        <span className="ml-auto text-caption text-graphite-500" aria-live="polite">
          {isLoading ? 'Loading…' : null}
        </span>
      </Toolbar>

      <div className="grid grid-cols-1 lg:grid-cols-[2fr_3fr] gap-5">
        <PreviewBlock
          title="Governance readiness score"
          description="One composite score from tag compliance, guardrail coverage, eval cadence and budget discipline."
        >
          <div className="flex items-center gap-5">
            <div className="flex-shrink-0 text-center">
              <p className="text-metric text-graphite-900 tabular-nums">78</p>
              <p className="text-caption text-graphite-400">of 100</p>
            </div>
            <div className="flex-1 space-y-2.5 min-w-0">
              {READINESS.map(r => <MiniBar key={r.label} {...r} />)}
            </div>
          </div>
        </PreviewBlock>

        <PreviewBlock
          title="Six decay forces"
          description="The forces that slowly erode savings after you optimize, each tracked with a status."
        >
          <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {DECAY_FORCES.map(f => (
              <li key={f.name} className="rounded-xl bg-white/70 border border-graphite-100 px-3 py-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-body-sm font-medium text-graphite-800">{f.name}</span>
                  <StatusBadge tone={DECAY_TONE[f.status]}>{f.status}</StatusBadge>
                </div>
                <p className="text-caption text-graphite-500 mt-0.5">{f.note}</p>
              </li>
            ))}
          </ul>
        </PreviewBlock>
      </div>

      <Surface padding="none" className="overflow-hidden">
        <div className="px-5 pt-5 pb-3 border-b border-graphite-100/90">
          <SectionHeader
            title="Open action items"
            description="Recommended optimizations from the action-item engine."
            action={
              <span className={`text-caption font-semibold tabular-nums ${openItems.length > 0 ? 'text-accent-600' : 'text-graphite-400'}`}>
                {openItems.length} open
              </span>
            }
            className="mb-0"
          />
        </div>
        {isLoading ? (
          <div className="px-5 pb-5 space-y-3">
            <SkeletonActionItem />
            <SkeletonActionItem />
            <SkeletonActionItem />
          </div>
        ) : openItems.length === 0 ? (
          <div className="p-5">
            <EmptyState
              icon={ClipboardList}
              title="No open action items"
              description="The engine periodically evaluates rules and surfaces optimization recommendations. Verify the action-item engine is running, or explore the Optimize hub."
              action={{ label: 'Open Optimize', href: '/optimize' }}
            />
          </div>
        ) : (
          <ul className="divide-y divide-graphite-100/90">
            {openItems.map(item => {
              const scopeStr = Object.entries(item.scope)
                .map(([k, v]) => `${k}: ${String(v)}`)
                .join(' · ');
              const risk = qualityRiskBadge(item.quality_risk);
              return (
                <li key={item.id} className="px-5 py-4 hover:bg-canvas-50/60 transition-colors duration-150">
                  <div className="flex flex-col sm:flex-row sm:items-start gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2 mb-1">
                        <span className="text-body-sm font-semibold text-graphite-900">{kindLabel(item.kind)}</span>
                        <StatusBadge tone={risk.tone}>{risk.label}</StatusBadge>
                        {!project && item.project_id && (
                          <StatusBadge tone="neutral">
                            {projectMap[item.project_id] ?? item.project_id}
                          </StatusBadge>
                        )}
                        {item.created_at && (
                          <span className="text-caption text-graphite-400">
                            {new Date(item.created_at).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                      {scopeStr ? <p className="text-caption text-graphite-500 break-words">{scopeStr}</p> : null}
                    </div>
                    {effectiveSavingsYr(item) > 0 && (
                      <div className="text-right flex-shrink-0 tabular-nums">
                        <div className="text-body-sm font-semibold text-success-700">
                          {fmt(effectiveSavingsMo(item))}
                          <span className="text-caption font-normal text-graphite-400">/mo</span>
                        </div>
                        <div className="text-caption text-graphite-500">{fmt(effectiveSavingsYr(item))}/yr</div>
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {openItems.length > 0 && !isLoading && (
          <div className="px-5 py-3 bg-canvas-50/50 border-t border-graphite-100/90 text-caption text-graphite-500">
            Total recoverable:{' '}
            <span className="font-semibold text-success-700 tabular-nums">
              {fmt(openItems.reduce((s, i) => s + effectiveSavingsMo(i), 0))}/mo
            </span>
            <span className="mx-2 text-graphite-300">·</span>
            <Link href="/optimize" className="font-medium text-accent-600 hover:text-accent-700">
              Review in Optimize
            </Link>
          </div>
        )}
      </Surface>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <PreviewBlock
          title="FinOps deploy checklist"
          description="The minimum governance baseline an agent should meet before going to production."
        >
          <ul className="space-y-2">
            {CHECKLIST.map(c => (
              <li key={c.item} className="flex items-start gap-2 text-body-sm">
                {c.done
                  ? <CheckCircle2 className="h-4 w-4 mt-0.5 text-success-600 flex-shrink-0" />
                  : <Circle className="h-4 w-4 mt-0.5 text-graphite-300 flex-shrink-0" />}
                <span className={c.done ? 'text-graphite-700' : 'text-graphite-500'}>{c.item}</span>
              </li>
            ))}
          </ul>
        </PreviewBlock>

        <PreviewBlock
          title="Guardrail coverage by team"
          description="Share of each team's agents with budget caps, iteration limits and OPA policy in place."
        >
          <div className="space-y-2.5">
            {GUARDRAIL_TEAMS.map(t => <MiniBar key={t.label} {...t} />)}
          </div>
        </PreviewBlock>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <PreviewBlock
          title="A/B experiment results"
          description="Compare a cost lever against the baseline on live traffic before rolling it out."
        >
          <ul className="space-y-2">
            {EXPERIMENTS.map(x => (
              <li key={x.name} className="flex items-center justify-between gap-3 rounded-xl bg-white/70 border border-graphite-100 px-3 py-2">
                <span className="text-caption text-graphite-700 min-w-0 truncate">{x.name}</span>
                <span className="flex items-center gap-2 flex-shrink-0 text-caption tabular-nums">
                  <span className="text-success-700">{x.cost} cost</span>
                  <span className={x.ok ? 'text-graphite-500' : 'text-danger-600'}>{x.quality} quality</span>
                </span>
              </li>
            ))}
          </ul>
        </PreviewBlock>

        <PreviewBlock
          title="Team cost-per-outcome OKRs"
          description="Set a cost-per-outcome target per team and track progress against it."
        >
          <div className="space-y-2.5">
            {OKRS.map(o => <MiniBar key={o.label} {...o} />)}
          </div>
        </PreviewBlock>
      </div>
    </div>
  );
}
