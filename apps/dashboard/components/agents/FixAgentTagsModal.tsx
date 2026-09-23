'use client';

import { useEffect, useState } from 'react';
import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react';
import { Loader2, X } from 'lucide-react';
import type { AgentGateItem } from '@/lib/types';
import type { PendingAgent } from '@/components/agents/UntaggedBanner';

type TagKey = 'ae.project' | 'ae.environment' | 'ae.team' | 'ae.feature' | 'ae.usecase' | 'ae.agent_name';

const fields: { key: TagKey; label: string; placeholder: string }[] = [
  { key: 'ae.project', label: 'Project key', placeholder: 'my-project' },
  { key: 'ae.environment', label: 'Environment', placeholder: 'production' },
  { key: 'ae.team', label: 'Team', placeholder: 'platform' },
  { key: 'ae.feature', label: 'Feature', placeholder: 'claims-processing' },
  { key: 'ae.usecase', label: 'Use-case', placeholder: 'triage' },
  { key: 'ae.agent_name', label: 'Agent name', placeholder: 'Triage agent' },
];

function initialTags(agent: AgentGateItem, projectKey: string, discovered?: PendingAgent): Record<TagKey, string> {
  const source = discovered?.tags ?? {};
  return {
    'ae.project': source['ae.project'] || discovered?.project_key || agent.project_key || projectKey,
    'ae.environment': source['ae.environment'] || '',
    'ae.team': source['ae.team'] || agent.team || '',
    'ae.feature': source['ae.feature'] || '',
    'ae.usecase': source['ae.usecase'] || '',
    'ae.agent_name': source['ae.agent_name'] || (agent.agent_name === '(no agent_name)' ? '' : agent.agent_name),
  };
}

export function FixAgentTagsModal({ open, onClose, onSaved, agent, projectKey, discovered }: {
  open: boolean;
  onClose: () => void;
  onSaved?: () => void;
  agent: AgentGateItem | null;
  projectKey: string;
  discovered?: PendingAgent;
}) {
  const [tags, setTags] = useState<Record<TagKey, string>>(() => initialTags(agent ?? { agent_name: '', team: null } as AgentGateItem, projectKey, discovered));
  const [prompt, setPrompt] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !agent) return;
    setTags(initialTags(agent, projectKey, discovered));
    setPrompt(discovered?.sample_system_prompt ?? '');
    setSubmitting(false);
    setError(null);
  }, [open, agent, projectKey, discovered]);

  if (!agent) return null;
  const missing = new Set(fields.filter(field => !tags[field.key].trim()).map(field => field.key));
  const canSubmit = missing.size === 0 && (!discovered || Boolean(discovered.fingerprint));

  async function submit() {
    setSubmitting(true);
    setError(null);
    try {
      const response = discovered?.fingerprint
        ? await fetch('/api/discovery/review', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: [{ fingerprint: discovered.fingerprint, action: 'rename', tags }] }),
          })
        : await fetch('/api/discovery/register', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              project_key: tags['ae.project'], environment: tags['ae.environment'], team: tags['ae.team'],
              agents: [{ name: tags['ae.agent_name'], feature: tags['ae.feature'], usecase: tags['ae.usecase'], system_prompt: prompt || undefined }],
            }),
          });
      if (!response.ok) throw new Error((await response.json().catch(() => ({})) as { error?: string }).error || 'Unable to save tags.');
      onClose();
      onSaved?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to save tags.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-black/40 backdrop-blur-sm" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="w-full max-w-xl rounded-2xl bg-white shadow-2xl">
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Complete agent tags</h2>
              <p className="mt-0.5 text-xs text-slate-500">Add the missing attribution values for this agent.</p>
            </div>
            <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close"><X size={16} /></button>
          </div>
          <div className="space-y-4 px-6 py-5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {fields.map(field => (
                <div key={field.key}>
                  <label className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">{field.label}</label>
                  <input value={tags[field.key]} placeholder={field.placeholder} onChange={e => setTags(current => ({ ...current, [field.key]: e.target.value }))}
                    className={`w-full rounded-lg border bg-white px-3 py-2 text-sm text-slate-800 shadow-sm outline-none focus:ring-2 ${missing.has(field.key) ? 'border-red-300 focus:border-red-400 focus:ring-red-100' : 'border-slate-200 focus:border-indigo-300 focus:ring-indigo-100'}`} />
                </div>
              ))}
            </div>
            {!discovered && <div><label className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">System prompt <span className="normal-case font-normal">— enables automatic future attribution</span></label><textarea value={prompt} onChange={e => setPrompt(e.target.value)} className="min-h-20 w-full resize-y rounded-lg border border-slate-200 px-3 py-2 font-mono text-xs text-slate-800 outline-none focus:border-indigo-300 focus:ring-2 focus:ring-indigo-100" /></div>}
            {error && <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{error}</p>}
          </div>
          <div className="flex justify-end gap-2 border-t border-slate-100 px-6 py-4"><button type="button" onClick={onClose} className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100">Cancel</button><button type="button" onClick={() => void submit()} disabled={!canSubmit || submitting} className="inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50">{submitting && <Loader2 size={14} className="mr-1.5 animate-spin" />}Submit</button></div>
        </DialogPanel>
      </div>
    </Dialog>
  );
}
