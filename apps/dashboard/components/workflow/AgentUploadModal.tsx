'use client';

import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, FileUp, Plus, Sparkles, Trash2, Upload, X } from 'lucide-react';
import { WorkflowCanvas } from './WorkflowCanvas';
import {
  AGENT_DOC_LIMITS,
  SAMPLE_AGENT_DOC_JSON,
  parseAgentDoc,
  parseAgentDocJson,
  toSubAgentSpecs,
  usesGeneratedPrompt,
  type AgentDoc,
  type NormalizedAgentDoc,
} from '@/lib/agent-doc';
import { exportAgentDocJson, type StoredAgentDoc } from '@/lib/agent-doc-store';
import { TIER_LABEL } from '@/lib/gateway';

type TabId = 'upload' | 'builder';

interface BuilderAgent {
  name: string;
  description: string;
  receivesFrom: string[];
  systemPrompt: string;
}

const EMPTY_AGENT: BuilderAgent = { name: '', description: '', receivesFrom: [], systemPrompt: '' };

function downloadJson(filename: string, content: string): void {
  const blob = new Blob([content], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

const inputClass =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100';
const labelClass = 'text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400';

/**
 * "Upload your agent" dialog — ingest a simple business-level document
 * (project, tags, agents + hand-offs) via JSON upload/paste or a builder form.
 * Shows a live DAG preview and flags agents whose verbose system prompt will
 * be auto-generated. No technical fields are ever asked for.
 */
export function AgentUploadModal({
  open,
  onClose,
  onSave,
  editing,
  readOnly = false,
}: {
  open: boolean;
  onClose: () => void;
  /** Called with the validated doc; the caller persists + selects it. */
  onSave: (doc: NormalizedAgentDoc, existingStorageId?: string) => void;
  /** When set, the modal edits an existing saved doc. */
  editing?: StoredAgentDoc | null;
  /** When true, the doc is shown in the builder UI format but not editable. */
  readOnly?: boolean;
}) {
  const [tab, setTab] = useState<TabId>('upload');
  const [rawJson, setRawJson] = useState('');
  const [builderDoc, setBuilderDoc] = useState({ project: '', team: '', feature: '', environment: '', sampleRequest: '' });
  const [builderAgents, setBuilderAgents] = useState<BuilderAgent[]>([{ ...EMPTY_AGENT }]);
  const [builderErrors, setBuilderErrors] = useState<string[]>([]);

  // Prefill when opening (fresh or edit)
  useEffect(() => {
    if (!open) return;
    if (editing) {
      setTab('builder');
      setRawJson(exportAgentDocJson(editing.doc));
      setBuilderDoc({
        project: editing.doc.project,
        team: editing.doc.team,
        feature: editing.doc.feature,
        environment: editing.doc.environment,
        sampleRequest: editing.doc.generatedSampleRequest ? '' : editing.doc.sampleRequest,
      });
      setBuilderAgents(
        editing.doc.agents.map((a) => ({
          name: a.name,
          description: a.description,
          receivesFrom: a.receivesFrom,
          systemPrompt: a.systemPrompt ?? '',
        })),
      );
    } else {
      setTab('upload');
      setRawJson('');
      setBuilderDoc({ project: '', team: '', feature: '', environment: '', sampleRequest: '' });
      setBuilderAgents([{ ...EMPTY_AGENT }]);
    }
    setBuilderErrors([]);
  }, [open, editing]);

  // Live parse of the pasted/uploaded JSON
  const uploadResult = useMemo(() => {
    if (!rawJson.trim()) return null;
    return parseAgentDocJson(rawJson);
  }, [rawJson]);

  const previewDoc = uploadResult?.ok ? uploadResult.doc : null;
  const previewSpecs = useMemo(() => (previewDoc ? toSubAgentSpecs(previewDoc) : null), [previewDoc]);
  const generatedAgents = previewDoc ? previewDoc.agents.filter(usesGeneratedPrompt) : [];

  if (!open) return null;

  const handleFile = (file: File | undefined) => {
    if (!file) return;
    file.text().then((text) => {
      setRawJson(text);
      setTab('upload');
    });
  };

  const saveFromUpload = () => {
    if (previewDoc) onSave(previewDoc, editing?.storageId);
  };

  const saveFromBuilder = () => {
    const doc: AgentDoc = {
      project: builderDoc.project,
      ...(builderDoc.team ? { team: builderDoc.team } : {}),
      ...(builderDoc.feature ? { feature: builderDoc.feature } : {}),
      ...(builderDoc.environment ? { environment: builderDoc.environment } : {}),
      agents: builderAgents.map((a) => ({
        name: a.name,
        ...(a.description ? { description: a.description } : {}),
        ...(a.receivesFrom.length ? { receivesFrom: a.receivesFrom } : {}),
        model: 'tier-high',
        ...(a.systemPrompt.trim() ? { systemPrompt: a.systemPrompt } : {}),
      })),
      ...(builderDoc.sampleRequest.trim() ? { sampleRequest: builderDoc.sampleRequest } : {}),
    };
    const result = parseAgentDoc(doc);
    if (!result.ok) {
      setBuilderErrors(result.errors);
      return;
    }
    setBuilderErrors([]);
    onSave(result.doc, editing?.storageId);
  };

  return createPortal(
    <>
      <div className="fixed inset-0 z-[9998] bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="pointer-events-none fixed inset-0 z-[9999] flex items-center justify-center p-4">
        <div className="pointer-events-auto flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl">

          {/* Header */}
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <div>
              <p className={labelClass}>Playground</p>
              <h2 className="mt-0.5 text-base font-bold text-slate-900">
                {readOnly ? `View — ${editing?.doc.project ?? ''}` : editing ? `Edit — ${editing.doc.project}` : 'Upload your agent'}
              </h2>
            </div>
            <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
              <X size={16} />
            </button>
          </div>

          {/* Tab bar */}
          {!readOnly && (
          <div className="flex gap-0 border-b border-slate-100 px-6 pt-3">
            {([
              { id: 'upload' as TabId, label: 'Upload document' },
              { id: 'builder' as TabId, label: 'Build step by step' },
            ]).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={[
                  'border-b-2 px-4 pb-2.5 text-sm font-semibold transition-colors',
                  tab === t.id ? 'border-indigo-500 text-slate-900' : 'border-transparent text-slate-400 hover:text-slate-600',
                ].join(' ')}
              >
                {t.label}
              </button>
            ))}
          </div>
          )}

          <div className="flex-1 overflow-y-auto px-6 py-5">
            {/* ── Upload tab ── */}
            {tab === 'upload' && (
              <div className="space-y-4">
                <p className="text-xs leading-relaxed text-slate-500">
                  Describe your agent in a simple JSON document — just the project name, tags, and your
                  agents with optional <code className="rounded bg-slate-100 px-1 font-mono text-[11px]">receivesFrom</code> hand-offs.
                  No technical settings needed: model tiers, routing, and compression are handled automatically.
                  Agents without a <code className="rounded bg-slate-100 px-1 font-mono text-[11px]">systemPrompt</code> get
                  a generated baseline prompt.
                </p>

                <div className="flex flex-wrap items-center gap-2">
                  <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 shadow-sm hover:border-slate-300">
                    <FileUp size={13} />
                    Choose .json file
                    <input
                      type="file"
                      accept=".json,application/json"
                      className="hidden"
                      onChange={(e) => handleFile(e.target.files?.[0])}
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => downloadJson('aep-agent-doc-sample.json', SAMPLE_AGENT_DOC_JSON)}
                    className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 shadow-sm hover:border-slate-300"
                  >
                    <Download size={13} />
                    Download sample document
                  </button>
                </div>

                <textarea
                  value={rawJson}
                  onChange={(e) => setRawJson(e.target.value)}
                  placeholder='…or paste your JSON here, e.g. { "project": "support-copilot", "agents": [ { "name": "Ticket Triage" } ] }'
                  spellCheck={false}
                  rows={8}
                  className={`${inputClass} font-mono text-xs`}
                />

                {uploadResult && !uploadResult.ok && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3">
                    <p className="text-xs font-semibold text-rose-800">Document needs a fix:</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-rose-600">
                      {uploadResult.errors.map((err, i) => (
                        <li key={i}>{err}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {previewDoc && previewSpecs && (
                  <div className="space-y-3">
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3">
                      <p className="text-xs font-semibold text-emerald-800">
                        Looks good — {previewDoc.agents.length} agent{previewDoc.agents.length > 1 ? 's' : ''} in project “{previewDoc.project}”.
                      </p>
                      {generatedAgents.length > 0 && (
                        <p className="mt-1 flex items-start gap-1.5 text-xs text-emerald-700">
                          <Sparkles size={12} className="mt-0.5 shrink-0" />
                          <span>
                            No system prompt provided for{' '}
                            <span className="font-semibold">{generatedAgents.map((a) => a.name).join(', ')}</span> — a verbose
                            baseline prompt will be generated (the optimized run then compresses it).
                          </span>
                        </p>
                      )}
                    </div>
                    <div>
                      <p className={labelClass}>Workflow preview</p>
                      <div className="mt-2 rounded-xl border border-slate-200 bg-slate-50/50 p-3">
                        <WorkflowCanvas workflow={previewSpecs} resultsById={{}} activeId={null} />
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* ── Builder tab ── */}
            {tab === 'builder' && (
              <div className="space-y-4">
                <div>
                  <p className={labelClass}>Project name *</p>
                  <input className={`${inputClass} mt-1`} value={builderDoc.project} maxLength={AGENT_DOC_LIMITS.maxTagLen} readOnly={readOnly}
                    onChange={(e) => setBuilderDoc({ ...builderDoc, project: e.target.value })} placeholder="support-copilot" />
                </div>

                <div className="space-y-3">
                  {builderAgents.map((agent, i) => (
                    <div key={i} className="rounded-xl border border-slate-200 bg-slate-50/50 p-3.5">
                      <div className="flex items-start gap-3">
                        <div className="grid flex-1 grid-cols-2 gap-3">
                          <div>
                            <p className={labelClass}>Agent name *</p>
                            <input className={`${inputClass} mt-1`} value={agent.name} maxLength={AGENT_DOC_LIMITS.maxNameLen} readOnly={readOnly}
                              onChange={(e) => {
                                const next = [...builderAgents];
                                next[i] = { ...agent, name: e.target.value };
                                setBuilderAgents(next);
                              }} placeholder="Ticket Triage" />
                          </div>
                          <div>
                            <p className={labelClass}>Description</p>
                            <input className={`${inputClass} mt-1`} value={agent.description} maxLength={AGENT_DOC_LIMITS.maxDescriptionLen} readOnly={readOnly}
                              onChange={(e) => {
                                const next = [...builderAgents];
                                next[i] = { ...agent, description: e.target.value };
                                setBuilderAgents(next);
                              }} placeholder="classifies ticket urgency and product area" />
                          </div>
                        </div>
                        {!readOnly && (
                        <button
                          type="button"
                          onClick={() => setBuilderAgents(builderAgents.filter((_, j) => j !== i))}
                          disabled={builderAgents.length === 1}
                          className="mt-5 shrink-0 rounded-lg p-1.5 text-slate-300 hover:bg-rose-50 hover:text-rose-500 disabled:cursor-not-allowed disabled:opacity-40"
                          aria-label={`Remove agent ${i + 1}`}
                        >
                          <Trash2 size={14} />
                        </button>
                        )}
                      </div>

                      <div className="mt-3">
                        <p className={labelClass}>Model</p>
                        <div className="mt-1 flex flex-wrap items-center gap-2">
                          <select className={`${inputClass} max-w-[240px]`} value="tier-high" disabled={readOnly} onChange={() => { /* high tier only — baseline runs unoptimized */ }}>
                            <option value="tier-high">High Tier — {TIER_LABEL['tier-high']}</option>
                          </select>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-400">
                          New agents run on the frontier tier — the optimized run routes them to the cheapest capable tier.
                        </p>
                      </div>

                      {builderAgents.filter((_, j) => j !== i).some((a) => a.name.trim()) && (
                        <div className="mt-3">
                          <p className={labelClass}>Input from</p>
                          <div className="mt-1.5 flex flex-wrap gap-2">
                            {builderAgents
                              .filter((_, j) => j !== i)
                              .map((other) => other.name.trim())
                              .filter(Boolean)
                              .map((name) => {
                                const checked = agent.receivesFrom.includes(name);
                                return (
                                  <button
                                    key={name}
                                    type="button"
                                    disabled={readOnly}
                                    onClick={() => {
                                      const next = [...builderAgents];
                                      next[i] = {
                                        ...agent,
                                        receivesFrom: checked
                                          ? agent.receivesFrom.filter((n) => n !== name)
                                          : [...agent.receivesFrom, name],
                                      };
                                      setBuilderAgents(next);
                                    }}
                                    className={[
                                      'rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors',
                                      checked
                                        ? 'border-indigo-300 bg-indigo-50 text-indigo-700'
                                        : 'border-slate-200 bg-white text-slate-500 hover:border-slate-300',
                                      readOnly ? 'cursor-default' : '',
                                    ].join(' ')}
                                  >
                                    {name}
                                  </button>
                                );
                              })}
                          </div>
                        </div>
                      )}

                      <div className="mt-3">
                        <p className={labelClass}>System prompt (optional — leave empty to auto-generate)</p>
                        <textarea
                          className={`${inputClass} mt-1 font-mono text-xs`}
                          rows={2}
                          maxLength={AGENT_DOC_LIMITS.maxSystemPromptLen}
                          value={agent.systemPrompt}
                          readOnly={readOnly}
                          onChange={(e) => {
                            const next = [...builderAgents];
                            next[i] = { ...agent, systemPrompt: e.target.value };
                            setBuilderAgents(next);
                          }}
                          placeholder="Leave empty — a verbose baseline prompt is generated so the optimized run can show compression savings."
                        />
                      </div>
                    </div>
                  ))}

                  {!readOnly && (
                  <button
                    type="button"
                    onClick={() => setBuilderAgents([...builderAgents, { ...EMPTY_AGENT }])}
                    disabled={builderAgents.length >= AGENT_DOC_LIMITS.maxAgents}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-dashed border-slate-300 px-3 py-2 text-xs font-semibold text-slate-500 hover:border-slate-400 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Plus size={13} />
                    Add agent
                  </button>
                  )}
                </div>

                <div>
                  <p className={labelClass}>Sample request (optional)</p>
                  <textarea
                    className={`${inputClass} mt-1`}
                    rows={2}
                    maxLength={AGENT_DOC_LIMITS.maxSampleRequestLen}
                    value={builderDoc.sampleRequest}
                    readOnly={readOnly}
                    onChange={(e) => setBuilderDoc({ ...builderDoc, sampleRequest: e.target.value })}
                    placeholder="An example user request to run the workflow with — generated if left empty."
                  />
                </div>

                {builderErrors.length > 0 && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3">
                    <p className="text-xs font-semibold text-rose-800">Needs a fix:</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-rose-600">
                      {builderErrors.map((err, i) => (
                        <li key={i}>{err}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-6 py-4">
            {readOnly ? (
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl bg-indigo-600 px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-indigo-700"
              >
                Close
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-600 hover:border-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={tab === 'upload' ? saveFromUpload : saveFromBuilder}
                  disabled={tab === 'upload' && !previewDoc}
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Upload size={14} />
                  {editing ? 'Save changes' : 'Save workflow'}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}

export default AgentUploadModal;
