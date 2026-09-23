'use client';

import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowRight, MessageSquareText, Sparkles, Wrench, X } from 'lucide-react';
import { TIER_COLOR, TIER_SHORT, type SubAgentResult, type SubAgentSpec } from '@/lib/workflow';
import { formatMs, formatTokens, formatUsd } from '@/lib/playground-format';

type RunView = 'unoptimized' | 'optimized';

function TierPill({ tier, muted = false }: { tier: SubAgentResult['routedTo']; muted?: boolean }) {
  const c = TIER_COLOR[tier];
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[10px] font-semibold ${muted ? 'opacity-55' : ''}`}
      style={{ borderColor: c.stroke, backgroundColor: c.fill, color: c.text }}
    >
      {TIER_SHORT[tier]}
    </span>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-slate-900">{value}</p>
      {sub && <p className="text-[10px] text-slate-400">{sub}</p>}
    </div>
  );
}

function Block({
  icon,
  label,
  tone = 'slate',
  children,
}: {
  icon: React.ReactNode;
  label: string;
  tone?: 'slate' | 'indigo';
  children: React.ReactNode;
}) {
  const head = tone === 'indigo' ? 'text-indigo-400' : 'text-slate-400';
  const box =
    tone === 'indigo'
      ? 'border-indigo-100 bg-indigo-50/40 text-slate-700'
      : 'border-slate-200 bg-slate-50 text-slate-600';
  return (
    <div>
      <div className={`flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] ${head}`}>
        {icon} {label}
      </div>
      <pre className={`mt-1.5 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border px-3 py-2 text-xs leading-relaxed ${box}`}>
        {children}
      </pre>
    </div>
  );
}

/**
 * Prompt panel. In the optimized view, when compression actually shortened the
 * prompt (systemPromptSent ≠ original) we show a before/after diff so users see
 * exactly what compression removed; otherwise we show the single prompt sent.
 */
function PromptPanel({ result, view }: { result: SubAgentResult; view: RunView }) {
  const original = result.systemPromptOriginal || '';
  const sent = result.systemPromptSent || '';
  const compressed = view === 'optimized' && sent && sent !== original;

  if (!compressed) {
    return (
      <Block icon={<Wrench size={11} />} label="System prompt">
        {sent || original || '(none)'}
      </Block>
    );
  }

  const beforeTok = result.promptTokensBefore;
  const afterTok = result.promptTokensAfter;
  const pct = beforeTok > 0 ? Math.round((1 - afterTok / beforeTok) * 100) : 0;

  return (
    <div>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">
          <Wrench size={11} /> Compression
        </div>
        <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-600">
          −{pct}% · {formatTokens(beforeTok)} → {formatTokens(afterTok)}
        </span>
      </div>
      <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold text-slate-500">
            <span className="inline-block h-2 w-2 rounded-full bg-rose-400" /> Original system prompt
          </p>
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-rose-100 bg-rose-50 px-3 py-2 text-[11px] leading-relaxed text-rose-800">
            {original}
          </pre>
        </div>
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold text-slate-500">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" /> Compressed system prompt
          </p>
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg border border-emerald-100 bg-emerald-50 px-3 py-2 text-[11px] leading-relaxed text-emerald-800">
            {sent}
          </pre>
        </div>
      </div>
    </div>
  );
}

/**
 * Right-side drawer showing the full "behind the scenes" for one agent: the
 * input it received, the system prompt sent (with compression diff), and the
 * completion it produced — for the unoptimized or optimized run.
 */
export function AgentDetailDrawer({
  spec,
  unoptResult,
  optResult,
  onClose,
}: {
  spec: SubAgentSpec | null;
  unoptResult?: SubAgentResult;
  optResult?: SubAgentResult;
  onClose: () => void;
}) {
  const [visible, setVisible] = useState(false);
  const [view, setView] = useState<RunView>('unoptimized');

  const hasOpt = optResult != null;

  useEffect(() => {
    if (spec) setTimeout(() => setVisible(true), 10);
    else setVisible(false);
  }, [spec]);

  // Prefer the optimized run when it's available for the opened agent.
  useEffect(() => {
    setView(hasOpt ? 'optimized' : 'unoptimized');
  }, [hasOpt, spec]);

  const handleClose = useCallback(() => {
    setVisible(false);
    setTimeout(onClose, 200);
  }, [onClose]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') handleClose();
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [handleClose]);

  if (!spec) return null;

  const activeView: RunView = view === 'optimized' && hasOpt ? 'optimized' : 'unoptimized';
  const result = activeView === 'optimized' ? optResult : unoptResult;

  return createPortal(
    <>
      <div
        className={`fixed inset-0 z-[9998] bg-black/40 backdrop-blur-sm transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={handleClose}
      />
      <div
        className={`fixed right-0 top-0 z-[9999] flex h-full w-full max-w-[560px] flex-col bg-white shadow-2xl transition-transform duration-200 ${visible ? 'translate-x-0' : 'translate-x-full'}`}
      >
        {/* Header */}
        <div className="flex items-start justify-between border-b border-slate-100 px-6 py-4">
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Behind the scenes</p>
            <h3 className="mt-0.5 truncate text-lg font-semibold text-slate-900">{spec.label}</h3>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-slate-400">{spec.role}</span>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            className="shrink-0 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>

        {/* Run toggle */}
        {hasOpt && (
          <div className="border-b border-slate-100 px-6 py-3">
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs font-semibold">
              <button
                type="button"
                onClick={() => setView('unoptimized')}
                className={`rounded-md px-3 py-1 transition-colors ${activeView === 'unoptimized' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'}`}
              >
                Unoptimized
              </button>
              <button
                type="button"
                onClick={() => setView('optimized')}
                className={`rounded-md px-3 py-1 transition-colors ${activeView === 'optimized' ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-500'}`}
              >
                Optimized
              </button>
            </div>
          </div>
        )}

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {!result ? (
            <p className="rounded-lg border border-dashed border-slate-200 bg-slate-50/60 px-4 py-8 text-center text-xs text-slate-400">
              This agent hasn&apos;t run in the {activeView} pass yet.
            </p>
          ) : (
            <>
              {/* Metrics */}
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <div className="rounded-lg border border-slate-200 bg-white px-3 py-2">
                  <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">Tier</p>
                  <div className="mt-1 flex flex-wrap items-center gap-1">
                    {result.routedFrom !== result.routedTo && (
                      <>
                        <TierPill tier={result.routedFrom} muted />
                        <ArrowRight size={11} className="shrink-0 text-emerald-500" />
                      </>
                    )}
                    <TierPill tier={result.routedTo} />
                  </div>
                  {result.routedFrom !== result.routedTo && (
                    <p className="mt-1 text-[10px] font-medium text-emerald-600">routed down</p>
                  )}
                  <p className="mt-0.5 truncate text-[10px] text-slate-400">{result.model}</p>
                </div>
                <Stat
                  label="Cost"
                  value={formatUsd(result.costUsd)}
                  sub={result.cacheState === 'hit' ? 'cache hit' : 'per run'}
                />
                <Stat label="Latency" value={formatMs(result.latencyMs)} />
                <Stat label="Input tokens" value={formatTokens(result.inputTokens)} />
                <Stat label="Output tokens" value={formatTokens(result.outputTokens)} />
              </div>

              <PromptPanel result={result} view={activeView} />

              <Block icon={<MessageSquareText size={11} />} label="Input">
                {result.userMessage.trim() || '(no input)'}
              </Block>

              <Block icon={<Sparkles size={11} />} label="Output" tone="indigo">
                {result.output.trim() || '(no text output)'}
              </Block>
            </>
          )}
        </div>
      </div>
    </>,
    document.body,
  );
}

export default AgentDetailDrawer;
