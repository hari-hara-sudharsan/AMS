'use client';

import { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Minimize2, X } from 'lucide-react';
import type { SubAgentResult } from '@/lib/workflow';
import { formatTokens } from '@/lib/playground-format';

/**
 * Focused modal that shows ONLY how prompt compression changed an agent's
 * system prompt — the before/after text and the token savings. Unlike the full
 * AgentDetailDrawer, it deliberately omits tier/cost/latency/input/output.
 */
export function PromptCompressionModal({
  result,
  onClose,
}: {
  result: SubAgentResult | null;
  onClose: () => void;
}) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (result) setTimeout(() => setVisible(true), 10);
    else setVisible(false);
  }, [result]);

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

  if (!result) return null;

  const original = result.systemPromptOriginal || '';
  const sent = result.systemPromptSent || '';
  const beforeTok = result.promptTokensBefore;
  const afterTok = result.promptTokensAfter;
  const pct = beforeTok > 0 ? Math.round((1 - afterTok / beforeTok) * 100) : 0;

  return createPortal(
    <>
      <div
        className={`fixed inset-0 z-[9998] bg-black/40 backdrop-blur-sm transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={handleClose}
      />
      <div
        className={`fixed left-1/2 top-1/2 z-[9999] flex max-h-[85vh] w-[92vw] max-w-[880px] -translate-x-1/2 -translate-y-1/2 flex-col rounded-2xl bg-white shadow-2xl transition-all duration-200 ${visible ? 'opacity-100 scale-100' : 'opacity-0 scale-95'}`}
      >
        {/* Header */}
        <div className="flex items-start justify-between border-b border-slate-100 px-6 py-4">
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">
              <Minimize2 size={11} /> Prompt compression
            </p>
            <h3 className="mt-0.5 truncate text-lg font-semibold text-slate-900">{result.label}</h3>
          </div>
          <div className="flex items-center gap-2">
            <span className="whitespace-nowrap rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-600">
              −{pct}% · {formatTokens(beforeTok)} → {formatTokens(afterTok)}
            </span>
            <button
              type="button"
              onClick={handleClose}
              className="shrink-0 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              aria-label="Close"
            >
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Body — only the before/after prompt */}
        <div className="grid flex-1 gap-3 overflow-y-auto px-6 py-5 sm:grid-cols-2">
          <div className="flex min-h-0 flex-col">
            <p className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              <span className="inline-block h-2 w-2 rounded-full bg-rose-400" /> Original system prompt
            </p>
            <pre className="flex-1 overflow-auto whitespace-pre-wrap rounded-lg border border-rose-100 bg-rose-50 px-3 py-2 text-[11px] leading-relaxed text-rose-800">
              {original || '(none)'}
            </pre>
          </div>
          <div className="flex min-h-0 flex-col">
            <p className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" /> Compressed system prompt
            </p>
            <pre className="flex-1 overflow-auto whitespace-pre-wrap rounded-lg border border-emerald-100 bg-emerald-50 px-3 py-2 text-[11px] leading-relaxed text-emerald-800">
              {sent || '(none)'}
            </pre>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}
