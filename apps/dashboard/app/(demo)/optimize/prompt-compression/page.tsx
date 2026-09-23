'use client';

import { useState, useEffect, useRef, useCallback, Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { api } from '../../../../lib/api';
import type { AgentItem, ActionItemRow, CompressResponse } from '../../../../lib/types';
import { MODEL_PRICING } from '../../../../lib/modelPricing';

function fmt(n: number): string {
  if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(4)}`;
}

function PromptCompressionInner() {
  // Deep-link params: ?project=<id|key>&agent=<feature>. Applied once on first match.
  const searchParams = useSearchParams();
  const projectParam = searchParams.get('project');
  const agentParam = searchParams.get('agent');
  const appliedProject = useRef(false);
  const appliedAgent = useRef(false);

  // Step 1: project
  const [projects, setProjects] = useState<{ id: string; key: string; name: string }[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [projectId, setProjectId] = useState('');
  const [projectKey, setProjectKey] = useState('');

  // Step 2: agents
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [flaggedKeys, setFlaggedKeys] = useState<Set<string>>(new Set());
  const [flaggedMeta, setFlaggedMeta] = useState<Record<string, ActionItemRow>>({});
  const [loadingAgents, setLoadingAgents] = useState(false);
  const [selectedAgent, setSelectedAgent] = useState<AgentItem | null>(null);

  // Step 3: compression
  const [targetRatio, setTargetRatio] = useState(0.5);
  const [compressing, setCompressing] = useState(false);
  const [compressResult, setCompressResult] = useState<CompressResponse | null>(null);
  const [compressError, setCompressError] = useState('');
  const [selectedModel, setSelectedModel] = useState('gpt-5.6-terra');
  const [callsPerDay, setCallsPerDay] = useState(500);

  // Load projects
  useEffect(() => {
    setLoadingProjects(true);
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((d: { projects: string[]; projectMap?: Record<string, string> }) => {
        const list = (d.projects ?? []).map(k => ({
          id: Object.entries(d.projectMap ?? {}).find(([, v]) => v === k)?.[0] ?? k,
          key: k,
          name: k,
        }));
        setProjects(list);
      })
      .catch(() => {})
      .finally(() => setLoadingProjects(false));
  }, []);

  // Load agents + flagged items when project changes
  useEffect(() => {
    if (!projectId) { setAgents([]); setFlaggedKeys(new Set()); setSelectedAgent(null); return; }
    setLoadingAgents(true);
    setSelectedAgent(null);
    setCompressResult(null);

    Promise.allSettled([
      api.agents.list(projectId),
      api.actionItems.list(projectKey || projectId, 'open'),
    ]).then(([agentsResult, aiResult]) => {
      if (agentsResult.status === 'fulfilled') {
        const list = agentsResult.value ?? [];
        const flagged = new Set<string>();
        const meta: Record<string, ActionItemRow> = {};
        if (aiResult.status === 'fulfilled') {
          aiResult.value.items
            .filter(i => i.kind === 'prompt_compress')
            .forEach(i => {
              const f = String(i.scope?.feature ?? '');
              if (f) { flagged.add(f); meta[f] = i; }
            });
        }
        setFlaggedKeys(flagged);
        setFlaggedMeta(meta);
        // Sort: flagged first, then alpha
        const sorted = [...list].sort((a, b) => {
          const af = flagged.has(a.key) ? 0 : 1;
          const bf = flagged.has(b.key) ? 0 : 1;
          return af - bf || a.key.localeCompare(b.key);
        });
        setAgents(sorted);
      }
    }).finally(() => setLoadingAgents(false));
  }, [projectId, projectKey]);

  const selectAgent = useCallback((agent: AgentItem) => {
    setSelectedAgent(agent);
    setCompressResult(null);
    setCompressError('');
    if (agent.model && agent.model in MODEL_PRICING) {
      setSelectedModel(agent.model);
    }
  }, []);

  // Deep-link: pre-select project from ?project once the project list loads.
  // Matches against project id OR key so callers can pass either.
  useEffect(() => {
    if (appliedProject.current || !projectParam || projects.length === 0) return;
    const proj = projects.find(p => p.id === projectParam || p.key === projectParam);
    if (proj) {
      appliedProject.current = true;
      setProjectId(proj.id);
      setProjectKey(proj.key);
    }
  }, [projects, projectParam]);

  // Deep-link: pre-select agent from ?agent once agents load for the project.
  useEffect(() => {
    if (appliedAgent.current || !agentParam || agents.length === 0) return;
    const agent = agents.find(a => a.key === agentParam);
    if (agent) {
      appliedAgent.current = true;
      selectAgent(agent);
    }
  }, [agents, agentParam, selectAgent]);

  async function compress() {
    if (!selectedAgent?.system_prompt) return;
    setCompressing(true);
    setCompressError('');
    setCompressResult(null);
    try {
      const res = await api.compressor.compress({ text: selectedAgent.system_prompt, target_ratio: targetRatio });
      setCompressResult(res);
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Compression failed';
      setCompressError(msg.includes('503') ? 'Compressor service unavailable' : msg);
    } finally {
      setCompressing(false);
    }
  }

  const pricing = MODEL_PRICING[selectedModel];
  const tokensSaved = compressResult ? compressResult.original_tokens - compressResult.compressed_tokens : 0;
  const savingsPerCall = tokensSaved * (pricing.input_per_1m / 1_000_000);

  // Deep-link arrivals (?project=…) carry a project before it resolves to a row;
  // treat that gap as loading so the agent panel never flashes "Select a project".
  const deepLinkResolving = !!projectParam && !projectId;
  const agentsLoading = loadingProjects || deepLinkResolving || loadingAgents;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex items-center gap-3">
        <Link href="/optimize" className="w-7 h-7 flex items-center justify-center rounded-md text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors">
          <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
            <path fillRule="evenodd" d="M17 10a.75.75 0 0 1-.75.75H5.612l4.158 3.96a.75.75 0 1 1-1.04 1.08l-5.5-5.25a.75.75 0 0 1 0-1.08l5.5-5.25a.75.75 0 1 1 1.04 1.08L5.612 9.25H16.25A.75.75 0 0 1 17 10Z" clipRule="evenodd" />
          </svg>
        </Link>
        <div>
          <h1 className="text-lg font-bold text-slate-900">Prompt Compression</h1>
          <p className="text-xs text-slate-500">LLMLingua-2 · agents auto-register on first call</p>
        </div>
      </div>

      {/* Project selector */}
      <div className="flex items-center gap-2">
        <label className="text-xs font-medium text-slate-500">Project</label>
        <select
          value={projectId}
          disabled={loadingProjects}
          onChange={e => {
            const id = e.target.value;
            const proj = projects.find(p => p.id === id);
            setProjectId(id);
            setProjectKey(proj?.key ?? '');
          }}
          className="text-xs border border-slate-200 rounded-md px-2.5 py-1.5 bg-white text-slate-800 focus:outline-none focus:ring-1 focus:ring-slate-400 disabled:opacity-50 disabled:cursor-wait"
        >
          <option value="">{loadingProjects ? 'Loading projects…' : 'Select project…'}</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        {loadingProjects && <span className="w-3 h-3 rounded-full border-2 border-slate-300 border-t-slate-600 animate-spin" />}
      </div>

      {/* Two-column layout */}
      <div className="grid grid-cols-1 lg:grid-cols-[280px_1fr] gap-5 items-start">

        {/* Agent list */}
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <p className="text-sm font-semibold text-slate-800">Agents</p>
            {agentsLoading && <span className="w-3 h-3 rounded-full border-2 border-slate-300 border-t-slate-600 animate-spin" />}
          </div>
          {agentsLoading ? (
            <div className="space-y-px p-2">
              {[1,2,3].map(i => <div key={i} className="h-12 rounded-lg bg-slate-100 animate-pulse" />)}
            </div>
          ) : !projectId ? (
            <p className="text-xs text-slate-400 px-4 py-6 text-center">Select a project</p>
          ) : agents.length === 0 ? (
            <p className="text-xs text-slate-400 px-4 py-6 text-center">No agents registered yet.<br/>Agents appear on first LLM call.</p>
          ) : (
            <div className="divide-y divide-slate-50">
              {agents.map(agent => {
                const isFlagged = flaggedKeys.has(agent.key);
                const flag = flaggedMeta[agent.key];
                const isSelected = selectedAgent?.id === agent.id;
                return (
                  <button
                    key={agent.id}
                    onClick={() => selectAgent(agent)}
                    className={`w-full text-left px-4 py-3 flex items-start gap-2.5 transition-colors ${isSelected ? 'bg-blue-50' : 'hover:bg-slate-50'}`}
                  >
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className={`text-xs font-semibold truncate ${isSelected ? 'text-blue-700' : 'text-slate-800'}`}>{agent.key}</span>
                        {isFlagged && (
                          <span className="text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 uppercase tracking-wide flex-shrink-0">Flag</span>
                        )}
                      </div>
                      {agent.model && (
                        <p className={`text-[10px] font-mono mt-0.5 truncate ${isSelected ? 'text-blue-500' : 'text-slate-400'}`}>{agent.model}</p>
                      )}
                      <p className="text-[10px] text-slate-400 mt-0.5 truncate">
                        {agent.system_prompt
                          ? `${agent.system_prompt.slice(0, 48)}…`
                          : <span className="italic">no prompt captured yet</span>}
                      </p>
                      {isFlagged && flag?.est_savings_usd_yr != null && (
                        <p className="text-[10px] text-amber-600 font-semibold mt-0.5">{fmt(flag.est_savings_usd_yr / 12)}/mo est.</p>
                      )}
                    </div>
                    {isSelected && <span className="w-1.5 h-1.5 rounded-full bg-blue-500 mt-1.5 flex-shrink-0" />}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Right panel */}
        {agentsLoading && !selectedAgent ? (
          <div className="bg-white border border-slate-200 rounded-xl flex items-center justify-center min-h-[300px] gap-2">
            <span className="w-4 h-4 rounded-full border-2 border-slate-300 border-t-slate-600 animate-spin" />
            <p className="text-xs text-slate-400">Loading…</p>
          </div>
        ) : !selectedAgent ? (
          <div className="bg-white border border-dashed border-slate-200 rounded-xl flex items-center justify-center min-h-[300px]">
            <p className="text-xs text-slate-400">Select an agent to compress its system prompt</p>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Flagged banner */}
            {flaggedKeys.has(selectedAgent.key) && flaggedMeta[selectedAgent.key] && (
              <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 flex items-center gap-3">
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4 text-amber-500 flex-shrink-0">
                  <path fillRule="evenodd" d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 5a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 5Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" clipRule="evenodd" />
                </svg>
                <div className="flex-1 text-xs text-amber-800">
                  <span className="font-semibold">Flagged by action engine</span>
                  {' · '}avg {Math.round(Number(flaggedMeta[selectedAgent.key].payload?.mean_input_tokens ?? 0)).toLocaleString()} tokens/call
                  {flaggedMeta[selectedAgent.key].est_savings_usd_yr != null && (
                    <span className="font-semibold"> · {fmt((flaggedMeta[selectedAgent.key].est_savings_usd_yr ?? 0) / 12)}/mo est. savings</span>
                  )}
                </div>
              </div>
            )}

            {/* System prompt */}
            <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-sm font-semibold text-slate-800">System Prompt — {selectedAgent.key}</p>
                {selectedAgent.model && <span className="text-[10px] text-slate-400 font-mono">{selectedAgent.model}</span>}
              </div>
              {selectedAgent.system_prompt ? (
                <>
                  <div className="bg-slate-50 rounded-lg border border-slate-200 px-3 py-2.5 text-xs text-slate-800 whitespace-pre-wrap break-words max-h-48 overflow-y-auto font-mono leading-relaxed">
                    {selectedAgent.system_prompt}
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-medium text-slate-500 whitespace-nowrap">Keep</span>
                    <input type="range" min="0.1" max="0.9" step="0.05" value={targetRatio}
                      onChange={e => setTargetRatio(parseFloat(e.target.value))} className="flex-1" />
                    <span className="text-xs font-mono font-semibold text-slate-700 w-10 text-right">{(targetRatio * 100).toFixed(0)}%</span>
                    <button onClick={compress} disabled={compressing}
                      className="px-4 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-700 disabled:opacity-40 transition-colors flex items-center gap-1.5">
                      {compressing && <span className="w-3 h-3 rounded-full border-2 border-white/30 border-t-white animate-spin" />}
                      {compressing ? 'Compressing…' : 'Compress'}
                    </button>
                  </div>
                  {compressError && <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">{compressError}</p>}
                </>
              ) : (
                <p className="text-xs text-slate-400 py-4 text-center">No system prompt captured yet — will populate on next LLM call through the gateway.</p>
              )}
            </div>

            {/* Results */}
            {compressResult && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
                  <p className="text-sm font-semibold text-slate-800">Compression Result</p>
                  <div className="grid grid-cols-2 gap-2">
                    {[
                      { label: 'Original', value: compressResult.original_tokens.toLocaleString(), hi: false },
                      { label: 'Compressed', value: compressResult.compressed_tokens.toLocaleString(), hi: false },
                      { label: 'Saved', value: tokensSaved.toLocaleString(), hi: true },
                      { label: 'Reduction', value: `${((1 - compressResult.ratio_achieved) * 100).toFixed(1)}%`, hi: true },
                    ].map(({ label, value, hi }) => (
                      <div key={label} className={`rounded-lg px-3 py-2 ${hi ? 'bg-emerald-50 border border-emerald-100' : 'bg-slate-50'}`}>
                        <p className="text-[10px] text-slate-500 uppercase tracking-wide">{label}</p>
                        <p className={`text-lg font-bold font-mono mt-0.5 ${hi ? 'text-emerald-700' : 'text-slate-900'}`}>{value}</p>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
                  <p className="text-sm font-semibold text-slate-800">Potential Savings</p>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <div className="flex items-center gap-1.5">
                        <label className="text-xs font-medium text-slate-500">Model</label>
                        {selectedAgent?.model && selectedAgent.model in MODEL_PRICING && selectedModel === selectedAgent.model && (
                          <span className="text-[9px] font-semibold px-1.5 py-0.5 rounded-full bg-blue-100 text-blue-600">from agent</span>
                        )}
                      </div>
                      <select value={selectedModel} onChange={e => setSelectedModel(e.target.value)}
                        className="mt-1 w-full text-xs border border-slate-200 rounded-md px-2 py-1.5 bg-white text-slate-800 focus:outline-none">
                        {Object.entries(MODEL_PRICING).map(([k, { label }]) => <option key={k} value={k}>{label}</option>)}
                      </select>
                    </div>
                    <div>
                      <label className="text-xs font-medium text-slate-500">Calls/day</label>
                      <input type="number" min={1} value={callsPerDay}
                        onChange={e => setCallsPerDay(Math.max(1, parseInt(e.target.value) || 1))}
                        className="mt-1 w-full text-xs border border-slate-200 rounded-md px-2 py-1.5 bg-white text-slate-800 focus:outline-none" />
                    </div>
                  </div>
                  <div className="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100">
                    {[
                      { label: 'Per Call', value: fmt(savingsPerCall) },
                      { label: 'Monthly', value: fmt(savingsPerCall * callsPerDay * 30) },
                      { label: 'Annual', value: fmt(savingsPerCall * callsPerDay * 365) },
                    ].map(({ label, value }) => (
                      <div key={label} className="bg-slate-50 rounded-lg px-2 py-2">
                        <p className="text-[10px] text-slate-500 uppercase tracking-wide">{label}</p>
                        <p className="text-sm font-bold font-mono text-slate-900 mt-0.5">{value}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {/* Compressed output */}
            {compressResult && (
              <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-semibold text-slate-800">Compressed Output</p>
                  <button onClick={() => navigator.clipboard.writeText(compressResult.compressed_text)}
                    className="text-[10px] text-slate-400 hover:text-slate-700 transition-colors">Copy</button>
                </div>
                <div className="bg-slate-50 rounded-lg border border-slate-200 px-3 py-2.5 text-xs text-slate-800 whitespace-pre-wrap break-words max-h-48 overflow-y-auto font-mono leading-relaxed">
                  {compressResult.compressed_text}
                </div>
                {compressResult.fallback_used && <p className="text-[10px] text-amber-600">LLM fallback used</p>}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default function PromptCompressionPage() {
  return (
    <Suspense fallback={null}>
      <PromptCompressionInner />
    </Suspense>
  );
}
