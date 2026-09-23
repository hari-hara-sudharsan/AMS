'use client';

import { useEffect, useMemo, useState } from 'react';
import { Dialog, DialogPanel, DialogBackdrop } from '@headlessui/react';
import { ChevronLeft, Plus, Trash2, X, AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react';
import { WorkflowCanvas } from '@/components/workflow/WorkflowCanvas';
import { slugify, parseAgentDocAuto, type ParseResult } from '@/lib/agent-doc';
import type { SubAgentSpec } from '@/lib/workflow';
import type { PendingAgent } from '@/components/agents/UntaggedBanner';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface AgentRow {
  name: string;
  feature: string;
  usecase: string;
  system_prompt: string;
  model?: string;
  // carried from pending for DAG preview
  receivesFrom?: string[];
}

interface DraftState {
  project_key: string;
  environment: string;
  team: string;
  agents: AgentRow[];
}

type Step = 'source' | 'preview' | 'result';
type SourceTab = 'builder' | 'upload';

interface RegisterResult {
  project_key: string;
  results: { name: string; fingerprint: string | null; status: 'registered' | 'updated' | 'no_prompt'; tags: Record<string, string> }[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Style constants
// ---------------------------------------------------------------------------

const inputCls =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100';
const labelCls = 'block text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400 mb-1';

const STATUS_PILL: Record<string, string> = {
  registered: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  updated: 'bg-blue-50 text-blue-700 border-blue-200',
  no_prompt: 'bg-amber-50 text-amber-700 border-amber-200',
};
const STATUS_LABEL: Record<string, string> = {
  registered: 'Registered',
  updated: 'Updated',
  no_prompt: 'No system prompt',
};

// ---------------------------------------------------------------------------
// Helper: build SubAgentSpec[] from draft for DAG preview
// ---------------------------------------------------------------------------

function draftToSpecs(agents: AgentRow[]): SubAgentSpec[] {
  const idByName = new Map(agents.map(a => [a.name, slugify(a.name) || `agent-${agents.indexOf(a)}`]));
  return agents.map((a, i) => {
    const id = idByName.get(a.name) ?? `agent-${i}`;
    const deps = (a.receivesFrom ?? []).map(n => idByName.get(n)).filter((v): v is string => Boolean(v));
    return {
      id,
      label: a.name || `Agent ${i + 1}`,
      role: a.usecase || a.feature || 'Workflow agent',
      tool: 'llm',
      dependsOn: deps,
      systemPrompt: a.system_prompt || '',
      expectedTier: 'tier-high' as const,
      noCache: true,
    };
  });
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function AgentFormRow({
  agent,
  index,
  allNames,
  onChange,
  onRemove,
  canRemove,
}: {
  agent: AgentRow;
  index: number;
  allNames: string[];
  onChange: (updated: AgentRow) => void;
  onRemove: () => void;
  canRemove: boolean;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-slate-500">Agent {index + 1}</span>
        {canRemove && (
          <button
            type="button"
            onClick={onRemove}
            className="rounded p-1 text-slate-400 hover:text-red-500 hover:bg-red-50 transition-colors"
            aria-label="Remove agent"
          >
            <Trash2 size={13} />
          </button>
        )}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className={labelCls}>Name *</label>
          <input
            className={inputCls}
            value={agent.name}
            onChange={e => onChange({ ...agent, name: e.target.value })}
            placeholder="e.g. Triage Agent"
          />
        </div>
        <div>
          <label className={labelCls}>Feature</label>
          <input
            className={inputCls}
            value={agent.feature}
            onChange={e => onChange({ ...agent, feature: e.target.value })}
            placeholder="e.g. claims-processing"
          />
        </div>
        <div>
          <label className={labelCls}>Use-case</label>
          <input
            className={inputCls}
            value={agent.usecase}
            onChange={e => onChange({ ...agent, usecase: e.target.value })}
            placeholder="e.g. triage"
          />
        </div>
        <div>
          <label className={labelCls}>Model (optional)</label>
          <input
            className={inputCls}
            value={agent.model ?? ''}
            onChange={e => onChange({ ...agent, model: e.target.value || undefined })}
            placeholder="e.g. gpt-5.6-terra"
          />
        </div>
      </div>
      {/* receivesFrom multi-select (text input for simplicity) */}
      {allNames.filter(n => n && n !== agent.name).length > 0 && (
        <div>
          <label className={labelCls}>Receives from (hand-offs)</label>
          <div className="flex flex-wrap gap-1.5">
            {allNames.filter(n => n && n !== agent.name).map(n => (
              <button
                key={n}
                type="button"
                onClick={() => {
                  const current = agent.receivesFrom ?? [];
                  const next = current.includes(n) ? current.filter(x => x !== n) : [...current, n];
                  onChange({ ...agent, receivesFrom: next });
                }}
                className={`px-2.5 py-0.5 rounded-full text-xs font-medium border transition-colors ${
                  (agent.receivesFrom ?? []).includes(n)
                    ? 'bg-indigo-600 text-white border-indigo-600'
                    : 'bg-white text-slate-600 border-slate-200 hover:border-indigo-300'
                }`}
              >
                {n}
              </button>
            ))}
          </div>
        </div>
      )}
      <div>
        <label className={labelCls}>
          System prompt{' '}
          <span className="normal-case text-[10px] font-normal text-slate-400">
            — required for traffic attribution
          </span>
        </label>
        <textarea
          className={`${inputCls} min-h-[80px] resize-y font-mono text-xs`}
          value={agent.system_prompt}
          onChange={e => onChange({ ...agent, system_prompt: e.target.value })}
          placeholder="You are a triage agent that classifies inbound support tickets..."
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Step 1: Source
// ---------------------------------------------------------------------------

function SourceStep({
  draft,
  onDraftChange,
  tab,
  onTabChange,
  uploadRaw,
  onUploadRawChange,
  uploadResult,
  prefillProjectKey,
}: {
  draft: DraftState;
  onDraftChange: (d: DraftState) => void;
  tab: SourceTab;
  onTabChange: (t: SourceTab) => void;
  uploadRaw: string;
  onUploadRawChange: (r: string) => void;
  uploadResult: ParseResult | null;
  prefillProjectKey?: string;
}) {
  const allNames = draft.agents.map(a => a.name);

  function handleFile(file: File | undefined) {
    if (!file) return;
    file.text().then(text => {
      onUploadRawChange(text);
      onTabChange('upload');
    }).catch(() => {});
  }

  return (
    <div className="space-y-4">
      {/* Tabs */}
      <div className="flex gap-1 rounded-lg bg-slate-100 p-0.5">
        {(['builder', 'upload'] as SourceTab[]).map(t => (
          <button
            key={t}
            type="button"
            onClick={() => onTabChange(t)}
            className={`flex-1 rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
              tab === t ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {t === 'builder' ? 'Manual builder' : 'Upload / paste'}
          </button>
        ))}
      </div>

      {tab === 'builder' && (
        <div className="space-y-4">
          {/* Project fields */}
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-3 sm:col-span-1">
              <label className={labelCls}>Project key *</label>
              <input
                className={inputCls}
                value={draft.project_key}
                onChange={e => onDraftChange({ ...draft, project_key: slugify(e.target.value) || e.target.value.toLowerCase().trim() })}
                placeholder={prefillProjectKey ?? 'my-project'}
              />
              {draft.project_key && (
                <p className="mt-1 text-[10px] text-slate-400 font-mono">{slugify(draft.project_key)}</p>
              )}
            </div>
            <div>
              <label className={labelCls}>Environment</label>
              <input
                className={inputCls}
                value={draft.environment}
                onChange={e => onDraftChange({ ...draft, environment: e.target.value })}
                placeholder="production"
              />
            </div>
            <div>
              <label className={labelCls}>Team</label>
              <input
                className={inputCls}
                value={draft.team}
                onChange={e => onDraftChange({ ...draft, team: e.target.value })}
                placeholder="platform"
              />
            </div>
          </div>

          {/* Agent rows */}
          <div className="space-y-3">
            {draft.agents.map((agent, i) => (
              <AgentFormRow
                key={i}
                agent={agent}
                index={i}
                allNames={allNames}
                onChange={updated => {
                  const next = [...draft.agents];
                  next[i] = updated;
                  onDraftChange({ ...draft, agents: next });
                }}
                onRemove={() => {
                  onDraftChange({ ...draft, agents: draft.agents.filter((_, j) => j !== i) });
                }}
                canRemove={draft.agents.length > 1}
              />
            ))}
          </div>

          <button
            type="button"
            onClick={() =>
              onDraftChange({
                ...draft,
                agents: [
                  ...draft.agents,
                  { name: '', feature: '', usecase: '', system_prompt: '', receivesFrom: [] },
                ],
              })
            }
            className="flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-700"
          >
            <Plus size={13} />
            Add agent
          </button>
        </div>
      )}

      {tab === 'upload' && (
        <div className="space-y-3">
          {/* File input */}
          <div>
            <label className={labelCls}>Upload .json / .yaml / .yml</label>
            <input
              type="file"
              accept=".json,.yaml,.yml"
              className="block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-indigo-50 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-indigo-700 hover:file:bg-indigo-100"
              onChange={e => handleFile(e.target.files?.[0])}
            />
          </div>
          {/* Paste textarea */}
          <div>
            <label className={labelCls}>Or paste JSON / YAML</label>
            <textarea
              className={`${inputCls} min-h-[160px] resize-y font-mono text-xs`}
              value={uploadRaw}
              onChange={e => onUploadRawChange(e.target.value)}
              placeholder={`project: my-project\nagents:\n  - name: Triage Agent\n    systemPrompt: You are...`}
            />
          </div>

          {/* Parse feedback */}
          {uploadRaw.trim() && uploadResult && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs ${
                uploadResult.ok
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-red-200 bg-red-50 text-red-700'
              }`}
            >
              {uploadResult.ok ? (
                <span>
                  <CheckCircle2 size={12} className="inline mr-1" />
                  Looks good — {uploadResult.doc.agents.length} agent
                  {uploadResult.doc.agents.length !== 1 ? 's' : ''} parsed.
                </span>
              ) : (
                <ul className="space-y-0.5">
                  {uploadResult.errors.map((e, i) => (
                    <li key={i}>• {e}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Step 2: Preview
// ---------------------------------------------------------------------------

function TagPill({ label, value }: { label: string; value: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[11px]">
      <span className="font-semibold text-slate-400">{label}</span>
      <span className="text-slate-700">{value || <em className="text-slate-300">—</em>}</span>
    </span>
  );
}

function AgentPreviewCard({
  agent,
  projectKey,
  environment,
  team,
}: {
  agent: AgentRow;
  projectKey: string;
  environment: string;
  team: string;
}) {
  const hasPrompt = Boolean(agent.system_prompt.trim());
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-2.5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-semibold text-slate-800">{agent.name || <em className="text-slate-400">unnamed</em>}</p>
        <span
          className={`flex-shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            hasPrompt
              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
              : 'border-amber-200 bg-amber-50 text-amber-700'
          }`}
        >
          {hasPrompt ? 'will register' : 'no system prompt — cannot auto-attribute traffic'}
        </span>
      </div>

      {/* Six tags */}
      <div className="flex flex-wrap gap-1.5">
        <TagPill label="project" value={projectKey} />
        <TagPill label="environment" value={environment || 'production'} />
        <TagPill label="team" value={team || 'platform'} />
        <TagPill label="feature" value={agent.feature} />
        <TagPill label="usecase" value={agent.usecase} />
        <TagPill label="agent_name" value={agent.name} />
      </div>

      {/* Prompt snippet */}
      {agent.system_prompt && (
        <p className="text-[11px] font-mono text-slate-500 bg-slate-50 rounded-lg px-3 py-2 line-clamp-3">
          {agent.system_prompt.slice(0, 150)}
          {agent.system_prompt.length > 150 ? '…' : ''}
        </p>
      )}
    </div>
  );
}

function PreviewStep({
  draft,
  specs,
  warnings,
}: {
  draft: DraftState;
  specs: SubAgentSpec[];
  warnings: string[];
}) {
  const [previewTab, setPreviewTab] = useState<'details' | 'workflow'>('details');
  return (
    <div className="space-y-4">
      {/* Summary header */}
      <div className="rounded-xl border border-indigo-100 bg-indigo-50/60 px-4 py-3 text-sm">
        <p className="font-semibold text-indigo-900">
          {draft.project_key || <em>no project</em>}
          {draft.environment && (
            <span className="ml-1.5 text-indigo-600 font-normal">· {draft.environment}</span>
          )}
          {draft.team && <span className="ml-1.5 text-indigo-500 font-normal">· {draft.team}</span>}
        </p>
        <p className="text-indigo-600 text-xs mt-0.5">
          {draft.agents.length} agent{draft.agents.length !== 1 ? 's' : ''} to register
        </p>
      </div>

      {/* Warnings */}
      {warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800 space-y-0.5">
          {warnings.map((w, i) => (
            <p key={i} className="flex items-start gap-1.5">
              <AlertTriangle size={12} className="mt-0.5 flex-shrink-0 text-amber-500" />
              {w}
            </p>
          ))}
        </div>
      )}

      {/* Preview tabs: per-agent details vs whole-system workflow view */}
      <div className="flex gap-1 rounded-lg bg-slate-100 p-1 w-fit">
        {(
          [
            ['details', 'Agent details'],
            ['workflow', 'Workflow view'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setPreviewTab(id)}
            className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
              previewTab === id
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {previewTab === 'details' && (
        <div className="space-y-3">
          {draft.agents.map((a, i) => (
            <AgentPreviewCard
              key={i}
              agent={a}
              projectKey={draft.project_key}
              environment={draft.environment}
              team={draft.team}
            />
          ))}
        </div>
      )}

      {previewTab === 'workflow' && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400 mb-3">Workflow DAG preview</p>
          {specs.length > 0 ? (
            <div className="overflow-x-auto">
              <WorkflowCanvas
                workflow={specs}
                resultsById={{}}
                activeId={null}
              />
            </div>
          ) : (
            <p className="text-xs text-slate-500">No agents to visualize yet.</p>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Step 3: Result
// ---------------------------------------------------------------------------

function ResultStep({
  result,
  error,
}: {
  result: RegisterResult | null;
  error: string | null;
}) {
  if (error) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-4 text-sm text-red-800 space-y-1">
        <p className="font-semibold">Registration failed</p>
        <p className="text-xs">{error}</p>
      </div>
    );
  }
  if (!result) return null;

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <CheckCircle2 size={18} className="text-emerald-500" />
        <p className="text-sm font-semibold text-slate-800">
          Registered {result.results.filter(r => r.status !== 'no_prompt').length} agent
          {result.results.filter(r => r.status !== 'no_prompt').length !== 1 ? 's' : ''} for{' '}
          <span className="text-indigo-700">{result.project_key}</span>
        </p>
      </div>

      <div className="space-y-2">
        {result.results.map((r, i) => (
          <div key={i} className="flex items-center gap-3 rounded-lg border border-slate-100 bg-white px-3 py-2.5 text-xs">
            <span className="flex-1 font-semibold text-slate-800">{r.name}</span>
            {r.fingerprint && (
              <span className="font-mono text-slate-400">{r.fingerprint.slice(0, 8)}</span>
            )}
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${STATUS_PILL[r.status] ?? 'bg-slate-50 text-slate-500 border-slate-200'}`}
            >
              {STATUS_LABEL[r.status] ?? r.status}
            </span>
          </div>
        ))}
      </div>

      {result.warnings.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700 space-y-0.5">
          {result.warnings.map((w, i) => (
            <p key={i}>⚠ {w}</p>
          ))}
        </div>
      )}

      <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-3 text-xs text-slate-600 space-y-1">
        <p className="font-semibold text-slate-700">What happens next</p>
        <ul className="space-y-0.5 list-disc list-inside">
          <li>Historical traces will be backfilled on the next discovery run.</li>
          <li>New calls will be tagged live within ~60 s.</li>
          <li>Cost attribution and governance scores update on the next sync.</li>
        </ul>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Validation helpers
// ---------------------------------------------------------------------------

function validateDraft(draft: DraftState): string[] {
  const warnings: string[] = [];
  if (!draft.project_key.trim()) warnings.push('Project key is required.');
  const agentsWithoutPrompt = draft.agents.filter(a => a.name && !a.system_prompt.trim());
  if (agentsWithoutPrompt.length > 0) {
    warnings.push(
      `${agentsWithoutPrompt.length} agent${agentsWithoutPrompt.length > 1 ? 's have' : ' has'} no system prompt — traffic attribution will be limited.`,
    );
  }
  const names = draft.agents.map(a => a.name.trim()).filter(Boolean);
  const unique = new Set(names);
  if (unique.size < names.length) warnings.push('Duplicate agent names detected.');
  const unnamed = draft.agents.filter(a => !a.name.trim()).length;
  if (unnamed > 0) warnings.push(`${unnamed} agent${unnamed > 1 ? 's are' : ' is'} missing a name.`);
  return warnings;
}

function hasBlockingErrors(draft: DraftState): boolean {
  return !draft.project_key.trim() || draft.agents.some(a => !a.name.trim());
}

// ---------------------------------------------------------------------------
// Main modal
// ---------------------------------------------------------------------------

export interface RegisterAgentsModalProps {
  open: boolean;
  onClose: () => void;
  /** Pre-populate the modal from pending fingerprints (opened from banner). */
  prefill?: PendingAgent[];
}

const EMPTY_AGENT: AgentRow = { name: '', feature: '', usecase: '', system_prompt: '', receivesFrom: [] };

function pendingToRows(pending: PendingAgent[]): AgentRow[] {
  return pending.filter(p => p.status !== 'active').map((p, i) => ({
    name: p.tags['ae.agent_name'] || `unknown-agent-${i + 1}`,
    feature: p.tags['ae.feature'] || '',
    usecase: p.tags['ae.usecase'] || '',
    system_prompt: p.sample_system_prompt ?? '',
    receivesFrom: [],
  }));
}

function pendingToProjectKey(pending: PendingAgent[]): string {
  const first = pending.find(p => p.status !== 'active') ?? pending[0];
  if (!first) return '';
  const pk = first.tags['ae.project'] || first.project_key || '';
  return pk === 'unknown' ? '' : pk;
}

function RegisterAgentsModalInner({ open, onClose, prefill }: RegisterAgentsModalProps) {
  const [step, setStep] = useState<Step>('source');
  const [sourceTab, setSourceTab] = useState<SourceTab>('builder');
  const [uploadRaw, setUploadRaw] = useState('');
  const [draft, setDraft] = useState<DraftState>(() => ({
    project_key: '',
    environment: '',
    team: '',
    agents: [{ ...EMPTY_AGENT }],
  }));
  const [submitting, setSubmitting] = useState(false);
  const [registerResult, setRegisterResult] = useState<RegisterResult | null>(null);
  const [registerError, setRegisterError] = useState<string | null>(null);

  // Reset on open
  useEffect(() => {
    if (!open) return;
    setStep('source');
    setSourceTab('builder');
    setUploadRaw('');
    setRegisterResult(null);
    setRegisterError(null);

    const manualPrefill = (prefill ?? []).filter(p => p.status !== 'active');
    if (manualPrefill.length > 0) {
      setDraft({
        project_key: pendingToProjectKey(manualPrefill),
        environment: manualPrefill[0]?.tags['ae.environment'] || '',
        team: manualPrefill[0]?.tags['ae.team'] || '',
        agents: pendingToRows(manualPrefill),
      });
    } else {
      setDraft({ project_key: '', environment: '', team: '', agents: [{ ...EMPTY_AGENT }] });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Live parse for upload tab
  const uploadResult = useMemo(() => {
    if (!uploadRaw.trim()) return null;
    return parseAgentDocAuto(uploadRaw);
  }, [uploadRaw]);

  // Sync upload parse result into draft
  useEffect(() => {
    if (sourceTab !== 'upload' || !uploadResult?.ok) return;
    const doc = uploadResult.doc;
    setDraft({
      project_key: doc.project,
      environment: doc.environment !== 'demo' ? doc.environment : '',
      team: doc.team !== 'platform' ? doc.team : '',
      agents: doc.agents.map(a => ({
        name: a.name,
        feature: doc.feature !== `${slugify(doc.project)}-workflow` ? doc.feature : '',
        usecase: '',
        system_prompt: a.systemPrompt ?? '',
        receivesFrom: a.receivesFrom,
      })),
    });
  }, [uploadResult, sourceTab]);

  // Build SubAgentSpecs for the preview DAG
  const previewSpecs = useMemo(() => draftToSpecs(draft.agents), [draft.agents]);

  const warnings = useMemo(() => validateDraft(draft), [draft]);
  const blocking = hasBlockingErrors(draft);

  async function handleRegister() {
    setSubmitting(true);
    setRegisterError(null);
    try {
      const body = {
        project_key: draft.project_key,
        environment: draft.environment || undefined,
        team: draft.team || undefined,
        agents: draft.agents
          .filter(a => a.name.trim())
          .map(a => ({
            name: a.name,
            system_prompt: a.system_prompt || undefined,
            feature: a.feature || undefined,
            usecase: a.usecase || undefined,
            team: draft.team || undefined,
            environment: draft.environment || undefined,
            model: a.model || undefined,
          })),
      };
      const resp = await fetch('/api/discovery/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await resp.json() as RegisterResult | { error: string };
      if (!resp.ok || 'error' in data) {
        setRegisterError(('error' in data ? data.error : null) ?? `Request failed (${resp.status})`);
      } else {
        setRegisterResult(data as RegisterResult);
        setStep('result');
      }
    } catch (e) {
      setRegisterError(e instanceof Error ? e.message : 'Network error');
    } finally {
      setSubmitting(false);
    }
  }

  const STEP_TITLE: Record<Step, string> = {
    source: 'Register project & agents',
    preview: 'Preview registration',
    result: 'Registration complete',
  };

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-black/40 backdrop-blur-sm" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl bg-white shadow-2xl">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <div className="flex items-center gap-2">
              {step !== 'source' && step !== 'result' && (
                <button
                  type="button"
                  onClick={() => setStep('source')}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition-colors"
                  aria-label="Back"
                >
                  <ChevronLeft size={16} />
                </button>
              )}
              <h2 className="text-base font-semibold text-slate-900">{STEP_TITLE[step]}</h2>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition-colors"
              aria-label="Close"
            >
              <X size={16} />
            </button>
          </div>

          {/* Step indicator */}
          <div className="flex items-center gap-2 px-6 pt-4 pb-2">
            {(['source', 'preview', 'result'] as Step[]).map((s, i) => (
              <div key={s} className="flex items-center gap-2">
                <span
                  className={`flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-bold ${
                    step === s
                      ? 'bg-indigo-600 text-white'
                      : i < ['source', 'preview', 'result'].indexOf(step)
                      ? 'bg-indigo-200 text-indigo-700'
                      : 'bg-slate-100 text-slate-400'
                  }`}
                >
                  {i + 1}
                </span>
                {i < 2 && <div className="h-px w-6 bg-slate-200" />}
              </div>
            ))}
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto px-6 py-4">
            {step === 'source' && (
              <SourceStep
                draft={draft}
                onDraftChange={setDraft}
                tab={sourceTab}
                onTabChange={setSourceTab}
                uploadRaw={uploadRaw}
                onUploadRawChange={setUploadRaw}
                uploadResult={uploadResult}
                prefillProjectKey={prefill?.[0]?.project_key}
              />
            )}
            {step === 'preview' && (
              <PreviewStep draft={draft} specs={previewSpecs} warnings={warnings} />
            )}
            {step === 'result' && (
              <ResultStep result={registerResult} error={registerError} />
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-6 py-4">
            {step === 'source' && (
              <>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={
                    blocking ||
                    (sourceTab === 'upload' && (!uploadResult || !uploadResult.ok))
                  }
                  onClick={() => setStep('preview')}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  Preview →
                </button>
              </>
            )}
            {step === 'preview' && (
              <>
                <button
                  type="button"
                  onClick={() => setStep('source')}
                  className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 transition-colors"
                >
                  Back
                </button>
                <button
                  type="button"
                  disabled={submitting || blocking}
                  onClick={handleRegister}
                  className="flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  {submitting && <Loader2 size={14} className="animate-spin" />}
                  Register
                </button>
              </>
            )}
            {step === 'result' && (
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-200 transition-colors"
              >
                Close
              </button>
            )}
          </div>

          {/* Error shown on preview step (from previous failed attempt) */}
          {step === 'preview' && registerError && (
            <div className="mx-6 mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {registerError}
            </div>
          )}
        </DialogPanel>
      </div>
    </Dialog>
  );
}

export function RegisterAgentsModal(props: RegisterAgentsModalProps) {
  if (!props.open) return null;
  return <RegisterAgentsModalInner {...props} />;
}
