'use client';

import { useState, useEffect, useCallback } from 'react';
import { api } from '../../../lib/api';
import type { ActionItemListResponse } from '../../../lib/types';
import { DEFAULT_TIME_WINDOW, type TimeWindow } from '../../../lib/time';
import { effectiveSavingsYr, effectiveSavingsMo } from '../../../lib/savings';
import { SkeletonActionItem } from '../../../components/shared/SkeletonCard';
import { ProjectSelect } from '../../../components/shared/ProjectSelect';

function fmt(n: number): string {
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(4)}`;
}

function kindLabel(kind: string): string {
  return kind.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

function WipBlock({ title, description, height = 'h-24' }: { title: string; description: string; height?: string }) {
  return (
    <div className={`bg-slate-50 border border-dashed border-slate-200 rounded-xl flex flex-col items-center justify-center ${height} p-4 text-center`}>
      <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-200 text-slate-400 uppercase tracking-wider mb-1.5">WIP</span>
      <p className="text-sm font-semibold text-slate-400">{title}</p>
      <p className="text-xs text-slate-300 mt-0.5 max-w-sm">{description}</p>
    </div>
  );
}

function DataBar({ project, projects, timeWindow, setProject, setTimeWindow, isLoading }: {
  project: string; projects: string[]; timeWindow: TimeWindow;
  setProject: (p: string) => void; setTimeWindow: (w: TimeWindow) => void; isLoading: boolean;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl px-4 py-2.5 flex items-center gap-3 flex-wrap">
      <div className="flex items-center gap-2">
        <span className="text-xs text-slate-500 font-medium">Project</span>
        <ProjectSelect value={project} onChange={setProject} projects={projects} />
      </div>
      <div className="flex items-center gap-0.5 bg-slate-100 rounded-lg p-0.5">
        {(['24h', '7d', '30d', '90d'] as TimeWindow[]).map(w => (
          <button key={w} onClick={() => setTimeWindow(w)}
            className={`px-2.5 py-1 rounded-md text-xs font-medium transition-colors ${timeWindow === w ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
          >{w}</button>
        ))}
      </div>
      <span className="ml-auto text-xs text-slate-400 flex items-center gap-1.5">
        {isLoading ? 'Loading…' : ''}
      </span>
    </div>
  );
}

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
      // When project is '' (All Projects), list returns all items; otherwise filtered
      const ai = await api.actionItems.list(project || undefined, 'open');
      setActionItems(ai);
    } catch (e) { console.error(e); }
    finally { setIsLoading(false); }
  }, [project]);

  useEffect(() => { fetchAll(); }, [fetchAll]);

  const openItems = actionItems?.items.filter(i => i.status === 'open') ?? [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-bold text-slate-900">Governance &amp; Continuous Improvement</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Decay force tracker · FinOps checklist · eval cadence · budget discipline
        </p>
      </div>

      <DataBar
        project={project}
        projects={projects}
        timeWindow={timeWindow}
        setProject={setProject}
        setTimeWindow={setTimeWindow}
        isLoading={isLoading}
      />

      {/* Governance Readiness Score — WIP */}
      <WipBlock
        title="Governance Readiness Score"
        description="Composite score requires tag compliance API (tag coverage %), guardrail status API (cap coverage %), and FinOps checklist API (coming soon)"
        height="h-28"
      />

      {/* 6 Decay Forces — WIP */}
      <WipBlock
        title="6 Decay Forces Tracker (Model Refresh · Tag Compliance · Guardrail Gaps · Eval Cadence · Budget Discipline · Observability)"
        description="Decay force status requires per-agent guardrail API, tag audit API, eval cadence API, and budget alert API (coming soon)"
        height="h-40"
      />

      {/* Open Action Items — REAL */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 flex items-center gap-2">
          <h3 className="text-sm font-semibold text-slate-800">Open Action Items</h3>
          <span className="text-xs text-slate-400">· recommended optimizations from action-item engine</span>
          <span className={`ml-auto text-xs font-semibold ${openItems.length > 0 ? 'text-blue-600' : 'text-slate-400'}`}>
            {openItems.length} open
          </span>
        </div>
        {isLoading
          ? <div className="px-4 pb-4 space-y-3"><SkeletonActionItem /><SkeletonActionItem /><SkeletonActionItem /></div>
          : openItems.length === 0
          ? <div className="px-4 pb-4">
              <WipBlock title="No open action items" description="The action-item engine periodically evaluates rules and generates optimization recommendations. Check back soon or verify the action-item engine is running." height="h-24" />
            </div>
          : <div className="divide-y divide-slate-50">
              {openItems.map(item => {
                const scopeStr = Object.entries(item.scope)
                  .map(([k, v]) => `${k}: ${String(v)}`)
                  .join(' · ');
                return (
                  <div key={item.id} className="px-4 py-3">
                    <div className="flex items-start gap-3">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap mb-0.5">
                          <span className="text-sm font-semibold text-slate-700">{kindLabel(item.kind)}</span>
                          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded uppercase tracking-wide ${
                            item.quality_risk === 'none' ? 'bg-emerald-100 text-emerald-700' :
                            item.quality_risk === 'eval_required' ? 'bg-amber-100 text-amber-700' :
                            'bg-red-100 text-red-700'
                          }`}>
                            {item.quality_risk === 'none' ? 'safe to apply' : item.quality_risk === 'eval_required' ? 'eval required' : 'high risk'}
                          </span>
                          {!project && item.project_id && (
                            <span className="text-[10px] font-medium px-1.5 py-0.5 rounded text-slate-600 bg-slate-100">
                              {projectMap[item.project_id] ?? item.project_id}
                            </span>
                          )}
                          {item.created_at && (
                            <span className="text-[10px] text-slate-400">
                              {new Date(item.created_at).toLocaleDateString()}
                            </span>
                          )}
                        </div>
                        {scopeStr && <p className="text-xs text-slate-500 mt-0.5">{scopeStr}</p>}
                      </div>
                      {effectiveSavingsYr(item) > 0 && (
                        <div className="text-right flex-shrink-0">
                          <div className="text-sm font-bold font-mono text-emerald-600">{fmt(effectiveSavingsMo(item))}<span className="text-xs font-normal text-slate-400">/mo</span></div>
                          <div className="text-[10px] text-slate-400">{fmt(effectiveSavingsYr(item))}/yr</div>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
              <div className="px-4 py-2 bg-slate-50 border-t border-slate-100">
                <p className="text-xs text-slate-400">
                  Total recoverable: <span className="font-semibold text-emerald-600">{fmt(openItems.reduce((s, i) => s + effectiveSavingsMo(i), 0))}/mo</span>
                </p>
              </div>
            </div>
        }
      </div>

      {/* FinOps Deploy Checklist — WIP */}
      <WipBlock
        title="FinOps Deploy Checklist"
        description="Minimum governance baseline status requires tag compliance, guardrail, eval cadence, and budget APIs (coming soon)"
        height="h-28"
      />

      {/* Guardrail Coverage by Team — WIP */}
      <WipBlock
        title="Guardrail Coverage by Team"
        description="Per-agent guardrail status (hard caps, loop limits, anomaly detection) requires agent registry API (coming soon)"
        height="h-32"
      />

      {/* Bottom pair — WIP */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <WipBlock title="A/B Experiment Results" description="Routing and caching A/B experiment outcomes require experiment tracking API (coming soon)" height="h-28" />
        <WipBlock title="Team Cost-per-Outcome OKRs" description="Per-team cost/outcome OKR tracking requires outcome measurement API and finance integration (coming soon)" height="h-28" />
      </div>
    </div>
  );
}
