'use client';

import { useState, useEffect, useCallback } from 'react';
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
import { ClipboardList } from 'lucide-react';
import { isAmsPreviewMode } from '../../../lib/demo/mode';
import { PreviewGovernancePanel } from '../../../components/preview/PreviewGovernancePanel';
import { usePreviewRevision } from '../../../lib/demo/PreviewPortfolioProvider';

function fmt(n: number): string {
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(4)}`;
}

function kindLabel(kind: string): string {
  return kind.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

function WipBlock({ title, description, height = 'min-h-[6rem]' }: { title: string; description: string; height?: string }) {
  return (
    <div
      className={`rounded-2xl border border-dashed border-graphite-200/90 bg-canvas-50/40 flex flex-col items-center justify-center ${height} p-6 text-center`}
    >
      <StatusBadge tone="neutral">Planned</StatusBadge>
      <p className="mt-3 text-title-sm text-graphite-500">{title}</p>
      <p className="mt-1 text-caption text-graphite-400 max-w-md leading-relaxed">{description}</p>
    </div>
  );
}

export default function GovernancePage() {
  const previewRevision = usePreviewRevision();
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

  useEffect(() => { fetchAll(); }, [fetchAll, previewRevision]);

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

      {isAmsPreviewMode() ? (
        <PreviewGovernancePanel />
      ) : (
        <>
          <WipBlock
            title="Governance readiness score"
            description="Composite score requires tag compliance, guardrail coverage, and FinOps checklist APIs (coming soon)."
            height="min-h-[7rem]"
          />

          <WipBlock
            title="Six decay forces"
            description="Model refresh, tag compliance, guardrail gaps, eval cadence, budget discipline, and observability — status APIs coming soon."
            height="min-h-[9rem]"
          />
        </>
      )}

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

      <WipBlock
        title="FinOps deploy checklist"
        description="Minimum governance baseline requires tag compliance, guardrail, eval cadence, and budget APIs (coming soon)."
      />

      <WipBlock
        title="Guardrail coverage by team"
        description="Per-agent guardrail status requires agent registry API (coming soon)."
        height="min-h-[8rem]"
      />

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        <WipBlock title="A/B experiment results" description="Experiment tracking API coming soon." />
        <WipBlock title="Team cost-per-outcome OKRs" description="Outcome measurement and finance integration coming soon." />
      </div>
    </div>
  );
}
