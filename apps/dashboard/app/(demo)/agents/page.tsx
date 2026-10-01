'use client';

import { useState, useEffect, useCallback } from 'react';
import { Bot, DollarSign, Activity, History, ArrowUpRight, type LucideIcon } from 'lucide-react';
import { AgentHistoryPanel } from '../../../components/agents/AgentHistoryPanel';
import { UntaggedBanner, type PendingAgent } from '../../../components/agents/UntaggedBanner';
import { RegisterAgentsModal } from '../../../components/agents/RegisterAgentsModal';
import { ReviewAgentsModal } from '../../../components/agents/ReviewAgentsModal';
import { api } from '../../../lib/api';
import type { CostPerTaskResponse, CostByFeatureResponse, AgentROIResponse } from '../../../lib/types';
import { DEFAULT_TIME_WINDOW, windowToIso } from '../../../lib/time';
import type { TimeWindow } from '../../../lib/time';
import { SkeletonTableRows } from '../../../components/shared/SkeletonCard';
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { fmtUsd3 } from '../../../lib/format';
import { isAmsPreviewMode } from '../../../lib/demo/mode';
import { usePreviewRevision } from '../../../lib/demo/PreviewPortfolioProvider';
import { PreviewAgentsPortfolio } from '../../../components/preview/PreviewAgentsPortfolio';

function fmt(n: number): string {
  return fmtUsd3(n);
}

function MetricTile({ icon: Icon, label, value, sub, valueClass }: {
  icon: LucideIcon; label: string; value: string; sub: string; valueClass?: string;
}) {
  return (
    <div className="relative flex-1 min-w-36 rounded-xl p-3.5 border shadow-sm bg-sky-50/60 border-sky-100">
      <div className="flex items-center gap-1.5 mb-2">
        <Icon size={13} className="text-blue-600" />
        <span className="text-[10px] font-bold text-slate-600 uppercase tracking-wide">{label}</span>
      </div>
      <div className={`text-lg font-bold font-mono ${valueClass ?? 'text-slate-800'}`}>{value}</div>
      <div className="text-[10px] text-slate-400 mt-0.5">{sub}</div>
      <ArrowUpRight size={12} className="absolute bottom-3 right-3 text-slate-400" />
    </div>
  );
}


function WipBlock({ title, description, height = 'h-24' }: { title: string; description: string; height?: string }) {
  return (
    <div className={`bg-canvas-50/80 border border-dashed border-graphite-200/80 rounded-2xl flex flex-col items-center justify-center ${height} p-6 text-center`}>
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

export default function AgentsPage() {
  const previewRevision = usePreviewRevision();
  const [projects, setProjects] = useState<string[]>([]);
  const [project, setProject] = useState<string>('');
  const [timeWindow, setTimeWindow] = useState<TimeWindow>(DEFAULT_TIME_WINDOW);
  const [costPerTask, setCostPerTask] = useState<CostPerTaskResponse | null>(null);
  const [costByFeature, setCostByFeature] = useState<CostByFeatureResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [historyPanel, setHistoryPanel] = useState<{ agent: AgentROIResponse['agents'][number]; project: string } | null>(null);
  const [agentROI, setAgentROI] = useState<AgentROIResponse | null>(null);

  // ── Agent registration modal ──────────────────────────────
  const [registerModalOpen, setRegisterModalOpen] = useState(false);
  const [registerPrefill, setRegisterPrefill] = useState<PendingAgent[]>([]);
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [reviewPrefill, setReviewPrefill] = useState<PendingAgent[]>([]);
  const [reviewPendingPrefill, setReviewPendingPrefill] = useState<PendingAgent[]>([]);
  const featureCount = agentROI
    ? new Set((agentROI.agents ?? []).map(agent => agent.feature).filter(feature => feature && feature !== 'untagged')).size
    : costByFeature?.features?.length ?? 0;

  useEffect(() => {
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((data: { projects?: string[] }) => {
        const projs = data.projects ?? [];
        setProjects(projs);
      })
      .catch(() => {});
  }, []);

  const fetchAll = useCallback(async () => {
    setIsLoading(true);
    const { from, to } = windowToIso(timeWindow);
    try {
      if (project) {
        const filters = { project, from, to };
        const [cpt, cbf, roi] = await Promise.all([
          api.metrics.costPerTask(filters).catch(() => null),
          api.metrics.costByFeature(filters).catch(() => null),
          api.metrics.agentROI(filters).catch(() => null),
        ]);
        setAgentROI(roi);
        setCostPerTask(cpt);
        setCostByFeature(cbf);
      } else {
        const allFilters = { project: 'all', from, to };
        const [allCostPerTask, allFeatures, allAgentROI] = await Promise.all([
          api.metrics.costPerTask(allFilters).catch(() => null),
          api.metrics.costByFeature(allFilters).catch(() => null),
          api.metrics.agentROI(allFilters).catch(() => null),
        ]);
        setCostPerTask(allCostPerTask);
        setCostByFeature(allFeatures);
        setAgentROI(allAgentROI);
      }
    } catch (e) { console.error(e); }
    finally { setIsLoading(false); }
  }, [project, timeWindow]);

  useEffect(() => { fetchAll(); }, [fetchAll, previewRevision]);

  return (
    <div className="space-y-8">
      <div className="max-w-2xl -mt-2">
        <h1 className="sr-only">Agents</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Monthly run-rate spend against an LLM-estimated human baseline — by feature and agent.
        </p>
      </div>
      {isAmsPreviewMode() && <PreviewAgentsPortfolio />}
      {/* Pre-registration ("Register project") lives on the Settings page. */}

      <UntaggedBanner
        onRegister={pending => {
          const reviewItems = pending.filter(item => item.status === 'active');
          const unresolvedItems = pending.filter(item => item.status !== 'active');
          if (reviewItems.length > 0) {
            setReviewPrefill(reviewItems);
            setReviewPendingPrefill(unresolvedItems);
            setReviewModalOpen(true);
          } else {
            setRegisterPrefill(unresolvedItems);
            setRegisterModalOpen(true);
          }
        }}
      />

      <ReviewAgentsModal
        open={reviewModalOpen}
        onClose={() => setReviewModalOpen(false)}
        items={reviewPrefill}
        pendingRegistrationItems={reviewPendingPrefill}
        onRegisterPending={pending => {
          setReviewModalOpen(false);
          setRegisterPrefill(pending);
          setRegisterModalOpen(true);
        }}
      />

      <RegisterAgentsModal
        open={registerModalOpen}
        onClose={() => setRegisterModalOpen(false)}
        prefill={registerPrefill.length > 0 ? registerPrefill : undefined}
      />

      <DataBar
        project={project}
        projects={projects}
        timeWindow={timeWindow}
        setProject={setProject}
        setTimeWindow={setTimeWindow}
        isLoading={isLoading}
      />

      {/* KPI Row */}
      <div className="flex gap-3 flex-wrap">
        {isLoading ? (
          <>
            <div className="relative flex-1 min-w-36 rounded-xl p-3.5 border shadow-sm bg-sky-50/60 border-sky-100 animate-pulse"><div className="h-3 w-20 bg-sky-200 rounded mb-3" /><div className="h-5 w-16 bg-sky-200 rounded" /></div>
            <div className="relative flex-1 min-w-36 rounded-xl p-3.5 border shadow-sm bg-sky-50/60 border-sky-100 animate-pulse"><div className="h-3 w-20 bg-sky-200 rounded mb-3" /><div className="h-5 w-16 bg-sky-200 rounded" /></div>
            <div className="relative flex-1 min-w-36 rounded-xl p-3.5 border shadow-sm bg-sky-50/60 border-sky-100 animate-pulse"><div className="h-3 w-20 bg-sky-200 rounded mb-3" /><div className="h-5 w-16 bg-sky-200 rounded" /></div>
          </>
        ) : (
          <>
            <MetricTile
              icon={DollarSign}
              label="Total Spend"
              value={fmt(costPerTask?.total_cost_usd ?? 0)}
              sub="selected window"
            />
            <MetricTile
              icon={Activity}
              label="Tasks"
              value={(costPerTask?.task_count ?? 0).toLocaleString()}
              sub={costPerTask?.cost_per_task_usd != null ? `${fmtUsd3(costPerTask.cost_per_task_usd)}/task` : 'Cost/task: —'}
            />
            <MetricTile
              icon={Bot}
              label="Features"
              value={String(featureCount)}
              sub="distinct feature tags"
            />
          </>
        )}
      </div>

      {/* Agent / Feature ROI table — single merged table (real data) */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-slate-800">Agent ROI by Feature</h3>
            <p className="text-[11px] text-slate-400 mt-0.5">Monthly normalized spend · human value is LLM-estimated</p>
          </div>
          <span className="text-[11px] text-slate-400">{agentROI?.calculated_at ? `Calculated ${new Date(agentROI.calculated_at).toLocaleString()}` : 'Evaluation pending'}</span>
        </div>
        {isLoading || (project && !agentROI)
          ? <div className="px-4 pb-4"><table className="w-full"><tbody><SkeletonTableRows cols={8} rows={5} /></tbody></table></div>
          : !agentROI
            ? <div className="px-4 pb-4">
                <WipBlock title="No agent/feature data" description="No traces found for the selected projects and window." height="h-20" />
              </div>
            : (agentROI.agents?.length ?? 0) === 0
            ? <div className="px-4 pb-4">
                <WipBlock title="No agent/feature data" description="No traces found for the selected project and window." height="h-20" />
              </div>
            : <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-t border-slate-100 bg-slate-50 text-[10px] uppercase tracking-wide text-slate-500">
                      <th className="text-left px-4 py-2.5 font-bold">Feature</th>
                      <th className="text-left px-4 py-2.5 font-bold">Agent</th>
                      <th className="text-right px-4 py-2.5 font-bold">Spend</th>
                      <th className="text-right px-4 py-2.5 font-bold">Tasks</th>
                      <th className="text-right px-4 py-2.5 font-bold">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-50">
                    {[...agentROI!.agents].sort((a, b) => b.observed_llm_spend_usd - a.observed_llm_spend_usd).map((a, index) => (
                      <tr
                        key={`${a.project}-${a.feature}-${a.agent_name}-${index}`}
                        className="hover:bg-slate-50 transition-colors cursor-pointer group"
                        onClick={() => a.feature && setHistoryPanel({ agent: a, project })}
                      >
                        <td className="px-4 py-2.5 font-medium text-slate-700">
                          <span className="flex items-center gap-1.5">
                            {a.feature === 'untagged' ? <span className="text-slate-400 italic">untagged</span> : a.feature}
                            <History className="h-3 w-3 text-slate-300 group-hover:text-slate-500 transition-colors" />
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-medium text-slate-700">{a.agent_name}</td>
                        <td className="px-4 py-2.5 text-right font-mono font-semibold text-slate-700">{fmt(a.observed_llm_spend_usd)}</td>
                        <td className="px-4 py-2.5 text-right text-slate-500">{a.total_tasks.toLocaleString()}</td>
                        <td className="px-4 py-2.5 text-right">
                          <span className="rounded-full bg-amber-50 px-2 py-1 text-[10px] font-semibold text-amber-700">{a.status.replace('_', ' ')}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
        }
      </div>

      {/* Per-Agent Registry — WIP */}
      {/* <WipBlock
        title="Per-Agent Registry (Efficiency Score · Alerts · Spend Breakdown · Guardrail Status · Optimization Actions)"
        description="Full per-agent detail requires an agent registry API with session telemetry, guardrail config, and per-agent cost rollup. API design in progress."
        height="h-40"
      /> */}

      {/* Bottom pair — WIP */}
      {/* <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <WipBlock title="Per-Agent Session Drilldown" description="Individual session cost timeline and retry graph per agent. Requires session-level span API." height="h-28" />
        <WipBlock title="Agent Cache Hit Rate Trend" description="30-day rolling cache performance per agent. Requires per-agent cache metrics API." height="h-28" />
      </div> */}

      {historyPanel && (
        <AgentHistoryPanel
          feature={historyPanel.agent.feature}
          projectId={historyPanel.project || undefined}
          agent={historyPanel.agent}
          onClose={() => setHistoryPanel(null)}
        />
      )}
    </div>
  );
}
