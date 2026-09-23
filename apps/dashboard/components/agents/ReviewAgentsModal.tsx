'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react';
import { ChevronDown, Loader2, X } from 'lucide-react';
import type { PendingAgent } from '@/components/agents/UntaggedBanner';

interface ReviewResult {
  results: {
    fingerprint: string;
    status: 'accepted' | 'renamed' | 'not_found' | 'invalid';
    tags?: Record<string, string>;
  }[];
}

export interface ReviewAgentsModalProps {
  open: boolean;
  onClose: () => void;
  items: PendingAgent[];
  pendingRegistrationItems?: PendingAgent[];
  onRegisterPending?: (pending: PendingAgent[]) => void;
}

const inputCls =
  'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-300 focus:outline-none focus:ring-2 focus:ring-indigo-100';
const labelCls = 'block text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400 mb-1';
const REVIEW_TAGS = [
  'ae.agent_name',
  'ae.feature',
  'ae.team',
  'ae.usecase',
  'ae.environment',
  'ae.project',
] as const;
const TRAFFIC_TAG_SOURCES = new Set(['capture', 'alias', 'stamped', 'manual']);

function ReviewPrompt({ prompt }: { prompt?: string }) {
  const [expanded, setExpanded] = useState(false);
  if (!prompt) {
    return <p className="text-xs text-slate-400">No sample system prompt captured.</p>;
  }
  const truncated = prompt.length > 600;
  const display = expanded || !truncated ? prompt : `${prompt.slice(0, 600)}…`;
  return (
    <div className="space-y-1.5">
      <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800">
        {display}
      </pre>
      {truncated && (
        <button
          type="button"
          onClick={() => setExpanded(v => !v)}
          className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
        >
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
    </div>
  );
}

function isFromTraffic(item: PendingAgent, key: string): boolean {
  const provenanceSource = item.tag_provenance?.[key]?.source;
  if (provenanceSource && TRAFFIC_TAG_SOURCES.has(provenanceSource)) return true;
  return item.status === 'pending' && Boolean(item.tags[key]?.trim());
}

function diffTags(item: PendingAgent, draftTags: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    REVIEW_TAGS
      .filter(key => (draftTags[key] ?? '') !== (item.tags[key] ?? ''))
      .map(key => [key, draftTags[key] ?? '']),
  );
}

function ReviewAgentsModalInner({
  open,
  onClose,
  items,
  pendingRegistrationItems = [],
  onRegisterPending,
}: ReviewAgentsModalProps) {
  const router = useRouter();
  const [reviewItems, setReviewItems] = useState<PendingAgent[]>(items);
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({});
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(items[0] ? [items[0].fingerprint] : []));
  const [submittingKey, setSubmittingKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setReviewItems(items);
    setDrafts(Object.fromEntries(items.map(item => [item.fingerprint, { ...item.tags }])));
    setExpanded(new Set(items[0] ? [items[0].fingerprint] : []));
    setSubmittingKey(null);
    setError(null);
  }, [open, items]);

  useEffect(() => {
    setExpanded(current => {
      const currentFingerprints = new Set(reviewItems.map(item => item.fingerprint));
      const next = new Set([...current].filter(fingerprint => currentFingerprints.has(fingerprint)));
      if (next.size === 0 && reviewItems[0]) next.add(reviewItems[0].fingerprint);
      return next;
    });
  }, [reviewItems]);

  async function submitReview(itemsToSubmit: { fingerprint: string; action: 'accept' | 'rename'; tags?: Record<string, string> }[], key: string) {
    setSubmittingKey(key);
    setError(null);
    try {
      const resp = await fetch('/api/discovery/review', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: itemsToSubmit }),
      });
      const data = await resp.json() as ReviewResult | { error: string };
      if (!resp.ok || 'error' in data) {
        setError(('error' in data ? data.error : null) ?? `Request failed (${resp.status})`);
        return;
      }
      const completed = new Set(
        (data as ReviewResult).results
          .filter(r => r.status === 'accepted' || r.status === 'renamed')
          .map(r => r.fingerprint),
      );
      setReviewItems(current => {
        const next = current.filter(item => !completed.has(item.fingerprint));
        if (next.length === 0 && pendingRegistrationItems.length === 0) {
          onClose();
          router.refresh();
        }
        return next;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Network error');
    } finally {
      setSubmittingKey(null);
    }
  }

  function handleSave(item: PendingAgent) {
    const tags = diffTags(item, drafts[item.fingerprint] ?? item.tags);
    if (Object.keys(tags).length === 0) {
      void submitReview([{ fingerprint: item.fingerprint, action: 'accept' }], item.fingerprint);
      return;
    }
    void submitReview([{ fingerprint: item.fingerprint, action: 'rename', tags }], item.fingerprint);
  }

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-black/40 backdrop-blur-sm" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="flex max-h-[90vh] w-full max-w-2xl flex-col rounded-2xl bg-white shadow-2xl">
          <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
            <h2 className="text-base font-semibold text-slate-900">Review auto-classified agents</h2>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"
              aria-label="Close"
            >
              <X size={16} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-6 py-4">
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-3 rounded-xl border border-amber-100 bg-amber-50/70 px-4 py-3">
                <div>
                  <p className="text-sm font-semibold text-amber-900">Accept or rename discovered agents</p>
                  <p className="mt-0.5 text-xs text-amber-800">
                    Green fields were present on traffic; neutral fields are inferred suggestions.
                  </p>
                </div>
                {reviewItems.length > 1 && (
                  <button
                    type="button"
                    disabled={Boolean(submittingKey)}
                    onClick={() =>
                      void submitReview(
                        reviewItems.map(item => ({ fingerprint: item.fingerprint, action: 'accept' as const })),
                        'all',
                      )
                    }
                    className="flex-shrink-0 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    Accept all
                  </button>
                )}
              </div>

              {error && (
                <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                  {error}
                </div>
              )}

              {reviewItems.length === 0 ? (
                <div className="rounded-xl border border-emerald-100 bg-emerald-50 px-4 py-4 text-sm text-emerald-800">
                  <p className="font-semibold">All suggested agents reviewed.</p>
                  {pendingRegistrationItems.length > 0 && (
                    <button
                      type="button"
                      onClick={() => onRegisterPending?.(pendingRegistrationItems)}
                      className="mt-2 text-xs font-semibold text-indigo-700 underline underline-offset-2 hover:text-indigo-800"
                    >
                      {pendingRegistrationItems.length} unresolved agent{pendingRegistrationItems.length !== 1 ? 's' : ''} need registration →
                    </button>
                  )}
                </div>
              ) : (
                <div className="space-y-3">
                  {reviewItems.map(item => {
                    const draft = drafts[item.fingerprint] ?? item.tags;
                    const isOpen = expanded.has(item.fingerprint);
                    const bodyId = `review-agent-${item.fingerprint}`;
                    return (
                      <div key={item.fingerprint} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          aria-controls={bodyId}
                          onClick={() =>
                            setExpanded(current => {
                              const next = new Set(current);
                              if (next.has(item.fingerprint)) next.delete(item.fingerprint);
                              else next.add(item.fingerprint);
                              return next;
                            })
                          }
                          className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-200"
                        >
                          <ChevronDown
                            size={16}
                            className={`flex-shrink-0 text-slate-400 transition-transform ${isOpen ? '' : '-rotate-90'}`}
                          />
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-bold text-slate-900">
                              {draft['ae.agent_name'] || item.tags['ae.agent_name'] || item.fingerprint.slice(0, 10)}
                            </p>
                          </div>
                          <span className="rounded-full border border-indigo-100 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
                            {draft['ae.project'] || item.project_key || 'unknown'}
                          </span>
                        </button>

                        {isOpen && (
                          <div id={bodyId} className="border-t border-slate-100 p-4">
                            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                              {REVIEW_TAGS.map(key => {
                                const fromTraffic = isFromTraffic(item, key);
                                return (
                                  <div key={key}>
                                    <label className={labelCls}>
                                      {key.replace('ae.', '')}
                                      {fromTraffic && (
                                        <span className="ml-2 normal-case tracking-normal text-emerald-600">✓ from traffic</span>
                                      )}
                                    </label>
                                    <input
                                      aria-label={key}
                                      className={`${inputCls} ${
                                        fromTraffic
                                          ? 'border-emerald-200 bg-emerald-50 focus:border-emerald-300 focus:ring-emerald-100'
                                          : ''
                                      }`}
                                      value={draft[key] ?? ''}
                                      onChange={e =>
                                        setDrafts(current => ({
                                          ...current,
                                          [item.fingerprint]: { ...(current[item.fingerprint] ?? {}), [key]: e.target.value },
                                        }))
                                      }
                                    />
                                  </div>
                                );
                              })}
                            </div>

                            <div className="mt-3">
                              <label className={labelCls}>System prompt</label>
                              <ReviewPrompt prompt={item.sample_system_prompt} />
                            </div>

                            <div className="mt-4 flex justify-end gap-2">
                              <button
                                type="button"
                                disabled={Boolean(submittingKey)}
                                onClick={() => void submitReview([{ fingerprint: item.fingerprint, action: 'accept' }], item.fingerprint)}
                                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                              >
                                Accept suggestion
                              </button>
                              <button
                                type="button"
                                disabled={Boolean(submittingKey)}
                                onClick={() => handleSave(item)}
                                className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                              >
                                {submittingKey === item.fingerprint && <Loader2 size={12} className="animate-spin" />}
                                Save changes
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-6 py-4">
            {reviewItems.length === 0 && pendingRegistrationItems.length === 0 ? (
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg bg-slate-100 px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-200"
              >
                Close
              </button>
            ) : (
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100"
              >
                Cancel
              </button>
            )}
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  );
}

export function ReviewAgentsModal(props: ReviewAgentsModalProps) {
  if (!props.open) return null;
  return <ReviewAgentsModalInner {...props} />;
}
