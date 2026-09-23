'use client';

/**
 * The playground screen: a 4-agent before/after optimization demo.
 *
 * Extracted from app/(demo)/playground/page.tsx (ADR-0010 Phase 4) so the
 * route file stays a thin shell.
 */
import { AgentDetailDrawer } from '@/components/workflow/AgentDetailDrawer';
import { AgentUploadModal } from '@/components/workflow/AgentUploadModal';
import { LiveActionItems } from '@/components/workflow/LiveActionItems';
import { OptimizationSections, SkeletonOptimizationSections } from '@/components/workflow/OptimizationSections';
import { WorkflowCanvas } from '@/components/workflow/WorkflowCanvas';
import { type NormalizedAgentDoc, topoLevels, toSubAgentSpecs, usesGeneratedPrompt } from '@/lib/agent-doc';
import { exportAgentDocJson, type StoredAgentDoc, useAgentDocs } from '@/lib/agent-doc-store';
import { deriveActionItems, deriveCustomActionItems, reconcileActionItems } from '@/lib/playground-actions';
import { formatMs, formatUsd } from '@/lib/playground-format';
import { type SubAgentResult, type SubAgentSpec, type SyntheticActionItem, USECASES, WORKFLOW } from '@/lib/workflow';
import { Card, Text } from '@tremor/react';
import { AlertTriangle, ArrowRight, Download, Eye, Loader2, Play, Sparkles, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { buildAggregate } from '../lib/buildAggregate';
import { BUILTIN_ID } from '../types';
import type { RunPhase } from '../types';
import { MetricTile } from './MetricTile';
import { RunningBanner } from './RunningBanner';
import { SkeletonActionItems } from './SkeletonActionItems';
import { SkeletonMetrics } from './SkeletonMetrics';
import { isAmsPreviewMode } from '@/lib/demo/mode';
import { PreviewPlaygroundAnalyzer } from '@/components/preview/PreviewPlaygroundAnalyzer';

export function PlaygroundView() {
  const [usecaseId, setUsecaseId] = useState(USECASES[0].id);
  const { docs, saveDoc, deleteDoc } = useAgentDocs();
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string>(BUILTIN_ID);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [editingDoc, setEditingDoc] = useState<StoredAgentDoc | null>(null);
  const [viewOnly, setViewOnly] = useState(false);
  const [customPrompt, setCustomPrompt] = useState('');
  const [runPhase, setRunPhase] = useState<RunPhase>('idle');
  const [activeAgentIds, setActiveAgentIds] = useState<string[]>([]);
  const [unoptResults, setUnoptResults] = useState<Record<string, SubAgentResult>>({});
  const [optResults, setOptResults] = useState<Record<string, SubAgentResult>>({});
  const [actionItems, setActionItems] = useState<SyntheticActionItem[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [degraded, setDegraded] = useState(false);

  // ── Active workflow (built-in claims pipeline or an uploaded doc) ─────────
  const activeStored = selectedWorkflowId === BUILTIN_ID ? null : docs.find((d) => d.storageId === selectedWorkflowId) ?? null;
  const isCustom = activeStored != null;
  const activeDoc = activeStored?.doc ?? null;
  const activeSpecs = useMemo(() => (activeDoc ? toSubAgentSpecs(activeDoc) : WORKFLOW), [activeDoc]);
  const generatedPromptIds = useMemo(
    () => new Set((activeDoc?.agents ?? []).filter(usesGeneratedPrompt).map((a) => a.id)),
    [activeDoc],
  );
  // Custom workflows execute level-by-level (agents within a level in
  // parallel); the built-in pipeline keeps its original strict sequence.
  const executionLevels = useMemo(
    () => (isCustom ? topoLevels(activeSpecs) ?? activeSpecs.map((s) => [s]) : activeSpecs.map((s) => [s])),
    [isCustom, activeSpecs],
  );

  const usecase = USECASES.find((u) => u.id === usecaseId) ?? USECASES[0];
  const runPrompt = isCustom ? (customPrompt.trim() || activeDoc?.sampleRequest || '') : usecase.prompt;
  const isRunning = runPhase === 'running-unopt' || runPhase === 'running-opt';

  // Which results to show on the canvas
  const canvasResults =
    runPhase === 'running-opt' || runPhase === 'done-opt' ? optResults : unoptResults;

  // Aggregates — build from whatever results exist so far (partial during running-unopt)
  const hasAnyUnoptResults = Object.keys(unoptResults).length > 0;
  const optDone = runPhase === 'done-opt';
  const unoptAgg = useMemo(
    () => (hasAnyUnoptResults ? buildAggregate('baseline', unoptResults, activeSpecs) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [unoptResults],
  );
  const optAgg = useMemo(
    () => (optDone ? buildAggregate('optimized', optResults, activeSpecs) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [optDone, optResults],
  );

  const BATCH_DISCOUNT = 0.50;
  const hasBatch = !isCustom && usecase.issueHints.includes('batch_candidate');
  // When the scenario has a batch hint, simulate a 50% cost reduction in the optimized view
  const optDisplayCostUsd = optAgg != null
    ? (hasBatch ? optAgg.totalCostUsd * (1 - BATCH_DISCOUNT) : optAgg.totalCostUsd)
    : 0;
  const costDelta = unoptAgg && optAgg ? Math.max(0, unoptAgg.totalCostUsd - optDisplayCostUsd) : 0;
  const latencyDelta = unoptAgg && optAgg ? Math.max(0, unoptAgg.totalLatencyMs - optAgg.totalLatencyMs) : 0;
  const savingsPct =
    unoptAgg && unoptAgg.totalCostUsd > 0 ? (costDelta / unoptAgg.totalCostUsd) * 100 : 0;

  // Count optimizations the same way OptimizationSections tab badges do.
  // Custom workflows only demonstrate routing + compression (no cache/batch).
  const optAppliedCount = optAgg && unoptAgg ? (() => {
    const unoptById = Object.fromEntries(unoptAgg.subagents.map((a) => [a.id, a]));
    const routingChanges = optAgg.subagents.filter((a) => a.routedTo !== unoptById[a.id]?.routedTo).length;
    const compressed = optAgg.subagents.filter((a) => a.promptTokensAfter < a.promptTokensBefore).length;
    if (isCustom) return routingChanges + compressed;
    const cacheHits = optAgg.subagents.filter((a) => a.cacheState === 'hit').length;
    return routingChanges + compressed + cacheHits + (hasBatch ? 1 : 0);
  })() : 0;

  // ── Sequential run helpers ─────────────────────────────────────────────────

  const deriveItems = (results: SubAgentResult[]): SyntheticActionItem[] =>
    isCustom ? deriveCustomActionItems(results, generatedPromptIds) : deriveActionItems(usecase, results);

  async function fetchAgentStep(
    spec: SubAgentSpec,
    mode: 'unoptimized' | 'optimized',
    priorOutputs: Record<string, string>,
  ): Promise<SubAgentResult> {
    const res = await fetch('/api/gateway/agent-step', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        agentId: spec.id,
        prompt: runPrompt,
        mode,
        optimize:
          mode === 'optimized'
            ? { routing: true, cache: !isCustom, compression: true }
            : { routing: false, cache: false, compression: false },
        priorOutputs,
        usecaseId: isCustom ? undefined : usecase.id,
        // Uploaded workflows run statelessly: the spec travels with the request
        // and the run is attributed to the uploaded project's ae.* tags.
        ...(isCustom && activeDoc
          ? {
              spec,
              tags: {
                project: activeDoc.project,
                environment: activeDoc.environment,
                team: activeDoc.team,
                feature: activeDoc.feature,
              },
            }
          : {}),
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as SubAgentResult;
  }

  async function runPass(mode: 'unoptimized' | 'optimized'): Promise<Record<string, SubAgentResult> | null> {
    const priorOutputs: Record<string, string> = {};
    const accumulated: Record<string, SubAgentResult> = {};
    const setResults = mode === 'unoptimized' ? setUnoptResults : setOptResults;

    for (const level of executionLevels) {
      setActiveAgentIds(level.map((s) => s.id));
      try {
        await Promise.all(
          level.map(async (spec) => {
            const result = await fetchAgentStep(spec, mode, priorOutputs);
            priorOutputs[spec.id] = result.output;
            accumulated[spec.id] = result;
            if (result.source === 'demo') setDegraded(true);
            const snap = { ...accumulated };
            setResults(snap);
            if (mode === 'unoptimized') setActionItems(deriveItems(Object.values(snap)));
          }),
        );
      } catch (err) {
        setRunError(err instanceof Error ? err.message : mode === 'unoptimized' ? 'Agent step failed' : 'Optimize step failed');
        setRunPhase(mode === 'unoptimized' ? 'idle' : 'done-unopt');
        setActiveAgentIds([]);
        return null;
      }
    }

    setActiveAgentIds([]);
    return accumulated;
  }

  async function runUnoptimized() {
    setRunError(null);
    setDegraded(false);
    setRunPhase('running-unopt');
    setActiveAgentIds([]);
    setSelectedAgentId(null);
    setUnoptResults({});
    setOptResults({});
    setActionItems([]);

    const accumulated = await runPass('unoptimized');
    if (accumulated == null) return;
    setRunPhase('done-unopt');
  }

  async function runOptimized() {
    setRunError(null);
    setDegraded(false);
    setRunPhase('running-opt');
    setActiveAgentIds([]);
    setOptResults({});

    const accumulated = await runPass('optimized');
    if (accumulated == null) return;

    const reconciledItems = reconcileActionItems(
      actionItems,
      Object.values(unoptResults),
      Object.values(accumulated),
    );
    setActionItems(reconciledItems);
    setRunPhase('done-opt');
  }

  const resetRun = () => {
    setRunPhase('idle');
    setActiveAgentIds([]);
    setSelectedAgentId(null);
    setUnoptResults({});
    setOptResults({});
    setActionItems([]);
    setRunError(null);
    setDegraded(false);
  };

  const handleUsecaseChange = (val: string) => {
    setUsecaseId(val);
    resetRun();
  };

  const handleWorkflowChange = (val: string) => {
    if (val === '__upload__') {
      setEditingDoc(null);
      setViewOnly(false);
      setUploadOpen(true);
      return;
    }
    setSelectedWorkflowId(val);
    const stored = docs.find((d) => d.storageId === val);
    setCustomPrompt(stored?.doc.sampleRequest ?? '');
    resetRun();
  };

  const handleSaveDoc = async (doc: NormalizedAgentDoc, existingStorageId?: string) => {
    try {
      const stored = await saveDoc(doc, existingStorageId);
      setUploadOpen(false);
      setEditingDoc(null);
      setViewOnly(false);
      setSelectedWorkflowId(stored.storageId);
      setCustomPrompt(doc.sampleRequest);
      resetRun();
    } catch (err) {
      console.error('Failed to save workflow', err);
      if (typeof window !== 'undefined') {
        window.alert('Could not save the workflow — the backend is unreachable. Please try again.');
      }
    }
  };

  const handleDeleteDoc = async () => {
    if (!activeStored) return;
    try {
      await deleteDoc(activeStored.storageId);
      setSelectedWorkflowId(BUILTIN_ID);
      resetRun();
    } catch (err) {
      console.error('Failed to delete workflow', err);
      if (typeof window !== 'undefined') {
        window.alert('Could not delete the workflow — the backend is unreachable. Please try again.');
      }
    }
  };

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <div className="space-y-6">
      {isAmsPreviewMode() && <PreviewPlaygroundAnalyzer />}

      {/* ── Header ── */}
      <div className="max-w-3xl">
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite-400">Experimentation</p>
        <h1 className="mt-2 text-display-sm text-graphite-950 tracking-tight">
          {isCustom && activeDoc ? `${activeDoc.project} — Workflow` : 'Claims Processing Workflow'}
        </h1>
        <p className="mt-2 max-w-2xl text-body-md text-graphite-500 leading-relaxed">
          {isCustom && activeDoc
            ? `Your uploaded ${activeSpecs.length}-agent workflow — run unoptimized first to surface opportunities, then optimize with model routing and prompt compression.`
            : 'A 5-agent insurance claims pipeline — run unoptimized first to surface opportunities, then optimize with model routing, prompt compression, and semantic cache.'}
        </p>
      </div>

      {/* ── Workflow + scenario picker + canvas ── */}
      <Card className="border-graphite-200/70 shadow-ams-sm rounded-2xl">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-[260px] flex-wrap items-start gap-4">
            <div className="min-w-[240px]">
              <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                Workflow
              </Text>
              <div className="mt-2">
                <select
                  value={selectedWorkflowId}
                  onChange={(e) => handleWorkflowChange(e.target.value)}
                  disabled={isRunning}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <option value={BUILTIN_ID}>Insurance Claims (built-in)</option>
                  {docs.map((d) => (
                    <option key={d.storageId} value={d.storageId}>
                      {d.doc.project} ({d.doc.agents.length} agent{d.doc.agents.length > 1 ? 's' : ''})
                    </option>
                  ))}
                  <option value="__upload__">＋ Upload your agent…</option>
                </select>
              </div>
              {isCustom && activeStored && (
                <div className="mt-1.5 flex items-center gap-2">
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={() => { setEditingDoc(activeStored); setViewOnly(true); setUploadOpen(true); }}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-400 hover:text-slate-600 disabled:opacity-50"
                  >
                    <Eye size={11} /> View
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const blob = new Blob([exportAgentDocJson(activeStored.doc)], { type: 'application/json' });
                      const url = URL.createObjectURL(blob);
                      const a = document.createElement('a');
                      a.href = url;
                      a.download = `${activeStored.doc.id}.json`;
                      a.click();
                      URL.revokeObjectURL(url);
                    }}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-400 hover:text-slate-600"
                  >
                    <Download size={11} /> Export
                  </button>
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={handleDeleteDoc}
                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-400 hover:text-rose-500 disabled:opacity-50"
                  >
                    <Trash2 size={11} /> Delete
                  </button>
                </div>
              )}
            </div>

            {!isCustom && (
              <div className="min-w-[260px]">
                <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                  Claim scenario
                </Text>
                <div className="mt-2">
                  <select
                    value={usecaseId}
                    onChange={(e) => handleUsecaseChange(e.target.value)}
                    disabled={isRunning}
                    className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {USECASES.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.label}
                      </option>
                    ))}
                  </select>
                </div>
                <p className="mt-1.5 text-xs text-slate-400 leading-relaxed max-w-xs line-clamp-2">
                  {usecase.prompt.slice(0, 90)}…
                </p>
              </div>
            )}
          </div>

          {/* run controls — spacer label keeps buttons aligned with the select row */}
          <div>
            <Text aria-hidden className="select-none text-[10px] font-semibold uppercase tracking-[0.24em] text-transparent">
              Run
            </Text>
            <div className="mt-2 flex items-center gap-3">
            {runPhase === 'idle' && (
              <button
                type="button"
                onClick={runUnoptimized}
                className="inline-flex items-center gap-2 rounded-xl bg-[#2e308e] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#212266]"
              >
                <Play size={14} />
                Run workflow
              </button>
            )}
            {runPhase === 'done-unopt' && (
              <>
                <button
                  type="button"
                  onClick={runUnoptimized}
                  className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-400 transition-colors hover:text-slate-600"
                >
                  <Play size={12} />
                  Re-run
                </button>
                <button
                  type="button"
                  onClick={runOptimized}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-indigo-700"
                >
                  <Sparkles size={14} />
                  Optimize <ArrowRight size={14} />
                </button>
              </>
            )}
            {runPhase === 'done-opt' && (
              <button
                type="button"
                onClick={resetRun}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-600 transition-colors hover:border-slate-300"
              >
                Reset
              </button>
            )}
            {isRunning && (
              <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-500">
                <Loader2 size={14} className="animate-spin text-indigo-400" />
                {runPhase === 'running-unopt' ? 'Running unoptimized…' : 'Optimizing…'}
              </div>
            )}
            </div>
          </div>
        </div>

        {/* custom sample request — editable when idle */}
        {isCustom && (
          <div className="mt-4">
            <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
              Sample request {activeDoc?.generatedSampleRequest && !customPrompt.trim() ? '(generated — edit freely)' : ''}
            </Text>
            <textarea
              value={customPrompt}
              onChange={(e) => setCustomPrompt(e.target.value)}
              disabled={isRunning}
              rows={2}
              className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
              placeholder="The user request to run your workflow with…"
            />
          </div>
        )}

        {/* agent canvas — always visible */}
        <div className="mt-6 overflow-x-auto">
          {runPhase !== 'idle' && (
            <div className="mb-2 flex items-center gap-2">
              <span className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                {runPhase === 'running-opt' || runPhase === 'done-opt' ? 'Optimized run' : 'Unoptimized run'}
              </span>
              {runPhase === 'done-opt' && (
                <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                  {isCustom ? 'routing + compression active' : 'all 4 optimizations active'}
                </span>
              )}
              {hasAnyUnoptResults && (
                <span className="ml-auto text-[10px] font-medium text-slate-400">
                  Click any completed agent to see its inputs &amp; output →
                </span>
              )}
            </div>
          )}
          <WorkflowCanvas
            resultsById={canvasResults}
            activeId={activeAgentIds[0] ?? null}
            activeIds={activeAgentIds}
            isRunActive={isRunning}
            workflow={isCustom ? activeSpecs : undefined}
            onSelectAgent={setSelectedAgentId}
            selectedId={selectedAgentId}
          />
        </div>
      </Card>

      {/* ── Behind the scenes: per-agent input/output detail drawer ── */}
      <AgentDetailDrawer
        spec={selectedAgentId ? activeSpecs.find((s) => s.id === selectedAgentId) ?? null : null}
        unoptResult={selectedAgentId ? unoptResults[selectedAgentId] : undefined}
        optResult={selectedAgentId ? optResults[selectedAgentId] : undefined}
        onClose={() => setSelectedAgentId(null)}
      />

      {/* ── Error banner ── */}
      {runError && (
        <div className="flex items-start gap-3 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3">
          <AlertTriangle size={16} className="mt-0.5 shrink-0 text-rose-500" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-rose-800">Step failed</p>
            <p className="text-xs text-rose-600">{runError}</p>
          </div>
          <button
            type="button"
            onClick={() => setRunError(null)}
            className="shrink-0 rounded-lg border border-rose-300 bg-white px-3 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ── Demo-mode degraded banner ── */}
      {degraded && !isRunning && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3">
          <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-500" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-amber-800">Showing simulated results (gateway unreachable)</p>
            <p className="text-xs text-amber-700">
              One or more agents timed out and fell back to offline demo output. Tokens, cost, and tiers are
              estimated using real tier pricing. Reconnect the gateway for live completions.
            </p>
          </div>
        </div>
      )}

      {/* ── Running status line ── */}
      {runPhase === 'running-unopt' && (
        <RunningBanner label={`Running unoptimized — ${Object.keys(unoptResults).length} of ${activeSpecs.length} agents complete, action items streaming in…`} />
      )}
      {runPhase === 'running-opt' && (
        <RunningBanner label={isCustom
          ? `Optimizing — routing each agent to its cheapest tier and compressing prompts…`
          : `Optimizing — routing each agent to its cheapest tier, applying compression + semantic cache…`} />
      )}

      {/* ── Early skeleton — before the first unopt agent returns ── */}
      {runPhase === 'running-unopt' && !hasAnyUnoptResults && (
        <div className="grid gap-6 lg:grid-cols-[1fr,1.1fr]">
          <SkeletonMetrics />
          <SkeletonActionItems />
        </div>
      )}

      {/* ── Unopt metrics + live action items ── */}
      {(runPhase === 'running-unopt' || runPhase === 'done-unopt') && unoptAgg && (
        <div className="grid gap-6 lg:grid-cols-[1fr,1.1fr]">
          {/* left: unopt metrics */}
          <div className="space-y-4">
            <div>
              <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                Unoptimized run
              </Text>
              <h3 className="mt-1 text-base font-semibold text-slate-900">Workflow metrics</h3>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <MetricTile
                label="Total cost"
                value={formatUsd(unoptAgg.totalCostUsd)}
                hint={`${unoptAgg.subagents.length} agents, all tier-high`}
              />
              <MetricTile
                label="Total latency"
                value={formatMs(unoptAgg.totalLatencyMs)}
                hint="sequential end-to-end"
              />
              <MetricTile
                label="Input tokens"
                value={unoptAgg.totalInputTokens.toLocaleString()}
                hint="across all agents"
              />
              <MetricTile
                label="Output tokens"
                value={unoptAgg.totalOutputTokens.toLocaleString()}
                hint="across all agents"
              />
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs font-semibold text-slate-700">Cost by agent</p>
              <div className="mt-3 space-y-2">
                {unoptAgg.subagents.map((a) => {
                  const pct = unoptAgg.totalCostUsd > 0 ? (a.costUsd / unoptAgg.totalCostUsd) * 100 : 0;
                  return (
                    <div key={a.id}>
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-slate-700">{a.label}</span>
                        <span className="tabular-nums text-slate-500">{formatUsd(a.costUsd)}</span>
                      </div>
                      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                        <div className="h-full rounded-full bg-rose-300 transition-all duration-500" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* right: live action items */}
          <div className="space-y-4">
            <div>
              <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                Optimization opportunities
              </Text>
              <h3 className="mt-1 text-base font-semibold text-slate-900">
                {actionItems.length > 0
                  ? `${actionItems.length} opportunit${actionItems.length > 1 ? 'ies' : 'y'} found`
                  : 'Detecting issues…'}
              </h3>
            </div>
            <LiveActionItems items={actionItems} unoptResults={unoptResults} optResults={optResults} />

          </div>
        </div>
      )}

      {/* ── Opt run: metrics (left) + optimization sections or skeleton (right) ── */}
      {(runPhase === 'running-opt' || runPhase === 'done-opt') && unoptAgg && (
        <div className="grid gap-6 lg:grid-cols-[1fr,1.1fr]">
          {/* left: metrics — shows unopt during optimizing, opt when done */}
          {(() => {
            const displayAgg = optDone && optAgg ? optAgg : unoptAgg;
            const isOpt = optDone && optAgg != null;
            const barColor = isOpt ? 'bg-emerald-400' : 'bg-rose-300';
            return (
              <div className="space-y-4">
                <div>
                  <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                    {isOpt ? 'Optimized run' : 'Unoptimized run'}
                  </Text>
                  <h3 className="mt-1 text-base font-semibold text-slate-900">Workflow metrics</h3>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <MetricTile
                    label="Total cost"
                    value={formatUsd(isOpt ? optDisplayCostUsd : displayAgg.totalCostUsd)}
                    hint={isOpt
                      ? <>was {formatUsd(unoptAgg.totalCostUsd)} · <span className="font-semibold text-emerald-600">{savingsPct.toFixed(0)}% saved</span>{hasBatch ? ' (incl. batch)' : ''}</>

                      : `${displayAgg.subagents.length} agents, all tier-high`}
                    tone={isOpt && costDelta > 0 ? 'good' : 'default'}
                  />
                  <MetricTile
                    label="Total latency"
                    value={formatMs(displayAgg.totalLatencyMs)}
                    hint={isOpt ? `was ${formatMs(unoptAgg.totalLatencyMs)}` : 'sequential end-to-end'}
                    tone={isOpt && latencyDelta > 0 ? 'good' : 'default'}
                  />
                  <MetricTile
                    label="Input tokens"
                    value={displayAgg.totalInputTokens.toLocaleString()}
                    hint={isOpt ? `was ${unoptAgg.totalInputTokens.toLocaleString()} (compressed)` : 'across all agents'}
                    tone={isOpt && displayAgg.totalInputTokens < unoptAgg.totalInputTokens ? 'good' : 'default'}
                  />
                  <MetricTile
                    label="Output tokens"
                    value={displayAgg.totalOutputTokens.toLocaleString()}
                    hint="across all agents"
                  />
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <p className="text-xs font-semibold text-slate-700">Cost by agent</p>
                  <div className="mt-3 space-y-2">
                    {displayAgg.subagents.map((a) => {
                      const pct = displayAgg.totalCostUsd > 0 ? (a.costUsd / displayAgg.totalCostUsd) * 100 : 0;
                      const unoptAgent = isOpt ? unoptAgg.subagents.find((u) => u.id === a.id) : null;
                      return (
                        <div key={a.id}>
                          <div className="flex items-center justify-between text-xs">
                            <span className="font-medium text-slate-700">{a.label}</span>
                            <span className="tabular-nums text-slate-500">
                              {formatUsd(a.costUsd)}
                              {unoptAgent && (
                                <span className="ml-1.5 text-emerald-600">
                                  (was {formatUsd(unoptAgent.costUsd)})
                                </span>
                              )}
                            </span>
                          </div>
                          <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                            <div className={`h-full rounded-full transition-all duration-500 ${barColor}`} style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
            );
          })()}

          {/* right: skeleton while optimizing, tactic sections when done */}
          {runPhase === 'running-opt' ? (
            <div className="space-y-4">
              <div>
                <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                  Applying optimizations
                </Text>
                <h3 className="mt-1 text-base font-semibold text-slate-900">Optimization in progress…</h3>
              </div>
              <SkeletonOptimizationSections />
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">
                    Optimization results
                  </Text>
                  <h3 className="mt-1 text-base font-semibold text-slate-900">
                    {optAppliedCount} optimizations applied
                  </h3>
                </div>
              </div>
              <OptimizationSections
                unoptResults={unoptResults}
                optResults={optResults}
                hasBatch={hasBatch}
                workflow={isCustom ? activeSpecs : undefined}
              />
            </div>
          )}
        </div>
      )}

      {/* ── Upload / edit modal ── */}
      <AgentUploadModal
        open={uploadOpen}
        onClose={() => { setUploadOpen(false); setEditingDoc(null); setViewOnly(false); }}
        onSave={handleSaveDoc}
        editing={editingDoc}
        readOnly={viewOnly}
      />

    </div>
  );
}
