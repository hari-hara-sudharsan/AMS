'use client';

/**
 * The attribution screen.
 *
 * Extracted from app/(demo)/attribution/page.tsx (ADR-0010 Phase 4) so the
 * route file stays a thin shell.
 */
import { FixAgentTagsModal } from '../../../components/agents/FixAgentTagsModal';
import { RegisterAgentsModal } from '../../../components/agents/RegisterAgentsModal';
import { ReviewAgentsModal } from '../../../components/agents/ReviewAgentsModal';
import { type PendingAgent, UntaggedBanner } from '../../../components/agents/UntaggedBanner';
import { api } from '../../../lib/api';
import { mergeAgentGate, mergeBreakdowns, mergeChargeback, mergeCompliance, mergeTrend } from '../../../lib/attributionMerge';
import { DEFAULT_TIME_WINDOW, type TimeWindow as TW, windowToIso } from '../../../lib/time';
import {
  type AgentGateItem,
  type AgentGateResponse,
  type AttributionBreakdownResponse,
  type AttributionTrendResponse,
  type BatchResponse,
  type BreakdownDimension,
  type ChargebackResponse,
  type ComplianceResponse,
} from '../../../lib/types';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { normalizeAgentName } from '../lib/format';
import { TABS } from '../lib/tabs';
import type { TabKey } from '../lib/tabs';
import { BreakdownTab } from './BreakdownTab';
import { ChargebackTab } from './ChargebackTab';
import { ComplianceTab } from './ComplianceTab';
import { DataBar } from './DataBar';
import { usePreviewRevision } from '../../../lib/demo/PreviewPortfolioProvider';
import { isAmsPreviewMode } from '../../../lib/demo/mode';
import { setWorkspacePeriod } from '../../../lib/demo/store';
import type { WorkspacePeriod } from '../../../lib/demo/workspace';
import { getPreviewProjectsResponse } from '../../../lib/demo/store';
import { PREVIEW_PROJECTS } from '../../../lib/demo/portfolio';
import { ProjectDetailDrawer } from '../../../components/preview/ProjectDetailDrawer';

export function AttributionView() {
  const previewRevision = usePreviewRevision();
  const [project, setProject] = useState('');
  const [projects, setProjects] = useState<string[]>([]);
  const [timeWindow, setTimeWindow] = useState<TW>(DEFAULT_TIME_WINDOW);
  const [tab, setTab] = useState<TabKey>('breakdown');
  const [dim, setDim] = useState<BreakdownDimension>('team');

  const [loading, setLoading] = useState(false);
  const [breakdown, setBreakdown] = useState<AttributionBreakdownResponse | null>(null);
  const [chargeback, setChargeback] = useState<ChargebackResponse | null>(null);
  const [trend, setTrend] = useState<AttributionTrendResponse | null>(null);
  const [compliance, setCompliance] = useState<ComplianceResponse | null>(null);
  const [gate, setGate] = useState<AgentGateResponse | null>(null);
  // Keep a single end timestamp while users switch Attribution tabs. Otherwise
  // each tab query ends at a different "now" and live traffic can make the
  // same team appear to have different spend or task counts.
  const timeRange = useMemo(() => windowToIso(timeWindow), [timeWindow]);

  // ── Agent registration modal ──────────────────────────────
  const [registerModalOpen, setRegisterModalOpen] = useState(false);
  const [registerPrefill, setRegisterPrefill] = useState<PendingAgent[]>([]);
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [reviewPrefill, setReviewPrefill] = useState<PendingAgent[]>([]);
  const [reviewPendingPrefill, setReviewPendingPrefill] = useState<PendingAgent[]>([]);
  const [fixAgent, setFixAgent] = useState<AgentGateItem | null>(null);
  const [fixDiscoveredAgent, setFixDiscoveredAgent] = useState<PendingAgent | undefined>();
  const [detailProjectKey, setDetailProjectKey] = useState<string | null>(null);

  const openDiscoveredAgents = useCallback((pending: PendingAgent[]) => {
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
  }, []);

  const handleFixAgent = useCallback(async (agent: AgentGateItem) => {
    setFixAgent(agent);
    setFixDiscoveredAgent(undefined);
    try {
      // Unlike /pending, this includes already-reviewed active agents too.
      // That lets the editor recover ae.project when the dashboard is showing
      // the merged "All Projects" compliance view.
      const response = await fetch('/api/discovery/agents');
      const pending = response.ok ? await response.json() as PendingAgent[] : [];
      const discoveredAgents = Array.isArray(pending) ? pending : [];
      const agentKey = normalizeAgentName(agent.agent_name);
      const match = discoveredAgents.find(item => normalizeAgentName(item.tags['ae.agent_name']) === agentKey);
      setFixDiscoveredAgent(match);
    } catch {
      // The modal can still correct the visible tags and register the agent.
    }
  }, []);

  useEffect(() => {
    if (isAmsPreviewMode()) {
      const d = getPreviewProjectsResponse();
      if (d.projects.length) setProjects(d.projects);
      return;
    }
    fetch('/api/metrics/projects').then(r => r.json())
      .then((d: { projects?: string[] }) => { if (d.projects?.length) setProjects(d.projects); })
      .catch(() => {});
  }, [previewRevision]);

  const load = useCallback(async () => {
    // A specific project → query just it. "All Projects" (empty) → fan out to
    // every project and merge, so the tags from all projects are visible.
    // Keep All Projects as one backend query. Fan-out creates one slow request
    // per project and makes the compliance screen susceptible to timeouts.
    const targets = [project || 'all'];
    const { from, to } = timeRange;
    setLoading(true);

    // Run fn for every target, keep only successful responses.
    const settle = async <T,>(fn: (p: string) => Promise<T>): Promise<T[]> => {
      const rs = await Promise.allSettled(targets.map(fn));
      return rs.flatMap(r => (r.status === 'fulfilled' ? [r.value] : []));
    };
    // "All Projects" fast path: try the single batch endpoint; fall back to the
    // per-project fan-out on ANY batch failure — 404 (older backend without
    // /batch), 504 (proxy upstream timeout while the backend is busy), 5xx or
    // network error. The batch is an optimization, never a availability cliff.
    // Single-project views skip the batch entirely and keep their existing
    // behavior. `errors` entries are simply absent from `results`, so failed
    // projects drop out just like a rejected per-project promise would.
    const batchOrSettle = async <T,>(
      batchFn: () => Promise<BatchResponse<T>>,
      perProject: (p: string) => Promise<T>,
    ): Promise<T[]> => {
      if (targets.length <= 1) return settle(perProject);
      try {
        const resp = await batchFn();
        const values = Object.values(resp.results ?? {});
        // Defensive: an empty/malformed batch payload also falls back.
        if (values.length === 0 && Object.keys(resp.errors ?? {}).length === 0) {
          return settle(perProject);
        }
        return values;
      } catch {
        return settle(perProject);
      }
    };
    const pick = <T,>(rs: T[], merge: (xs: T[]) => T): T | null =>
      rs.length === 0 ? null : rs.length === 1 ? rs[0] : merge(rs);

    try {
      if (tab === 'breakdown') {
        const rs = await batchOrSettle(
          () => api.metrics.attributionBreakdownBatch(targets, from, to),
          p => api.metrics.attributionBreakdown({ project: p, from, to }),
        );
        setBreakdown(pick(rs, mergeBreakdowns));
      } else if (tab === 'chargeback') {
        const [cbs, trs] = await Promise.all([
          settle(p => api.metrics.chargeback({ project: p, from, to })),
          settle(p => api.metrics.attributionTrend({ project: p, from, to })),
        ]);
        setChargeback(pick(cbs, mergeChargeback));
        setTrend(pick(trs, mergeTrend));
      } else {
        const [cps, gs] = await Promise.all([
          batchOrSettle(
            () => api.metrics.complianceBatch(targets, from, to),
            p => api.metrics.compliance({ project: p, from, to }),
          ),
          settle(p => api.metrics.agentGate({ project: p, from, to })),
        ]);
        setCompliance(pick(cps, mergeCompliance));
        setGate(pick(gs, mergeAgentGate));
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, [project, projects, timeWindow, tab, timeRange, previewRevision]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!isAmsPreviewMode()) return
    setWorkspacePeriod(timeWindow as WorkspacePeriod)
  }, [timeWindow])

  return (
    <div className="space-y-6">
      <div className="max-w-2xl space-y-2 -mt-2">
        <h1 className="sr-only">Cost Attribution</h1>
        <p className="text-body-md text-graphite-500 leading-relaxed">
          Where spend lands across teams, features, environments, and agents — with chargeback and compliance views.
        </p>
      </div>

      <UntaggedBanner
        onRegister={openDiscoveredAgents}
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
        prefill={registerPrefill}
      />

      <FixAgentTagsModal
        open={Boolean(fixAgent)}
        onClose={() => setFixAgent(null)}
        onSaved={() => { void load(); }}
        agent={fixAgent}
        projectKey={project}
        discovered={fixDiscoveredAgent}
      />

      <DataBar project={project} projects={projects} timeWindow={timeWindow}
        setProject={setProject} setTimeWindow={setTimeWindow} isLoading={loading} />

      {/* Tabs */}
      <div className="flex gap-1 rounded-2xl border border-graphite-200/70 bg-canvas-100/80 p-1">
        {TABS.map(t => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={[
              'flex-1 rounded-xl px-4 py-2.5 text-sm font-medium transition-colors duration-200 ams-focus-ring',
              tab === t.key
                ? 'bg-graphite-950 text-white shadow-ams-sm'
                : 'text-graphite-600 hover:bg-white/80 hover:text-graphite-900',
            ].join(' ')}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'breakdown' && (
        <BreakdownTab
          data={breakdown}
          loading={loading}
          dim={dim}
          setDim={setDim}
          interactive={isAmsPreviewMode()}
          onRowClick={
            isAmsPreviewMode()
              ? (tag) => {
                  const byName = PREVIEW_PROJECTS.find((p) => p.name === tag || p.team === tag)
                  if (byName) setDetailProjectKey(byName.key)
                }
              : undefined
          }
        />
      )}
      {isAmsPreviewMode() && (
        <ProjectDetailDrawer
          projectKey={detailProjectKey}
          open={!!detailProjectKey}
          onClose={() => setDetailProjectKey(null)}
        />
      )}
      {tab === 'chargeback' && <ChargebackTab data={chargeback} trend={trend} loading={loading} />}
      {tab === 'compliance' && <ComplianceTab data={compliance} gate={gate} loading={loading} onFixAgent={handleFixAgent} />}
    </div>
  );
}
