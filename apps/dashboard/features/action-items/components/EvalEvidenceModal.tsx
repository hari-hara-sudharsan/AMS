'use client'

import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { X, CheckCircle, XCircle, ChevronRight, ChevronDown, ExternalLink } from 'lucide-react'
import type { PerTraceScore } from '@/lib/types'

interface Props {
  open: boolean
  onClose: () => void
  /** Human-readable feature / agent name for the header. */
  feature: string
  /** Action item kind — drives the before/after column labels. */
  kind: string
  perTraceScores: PerTraceScore[]
  threshold: number
  evalScore: number | null
  evalScoreAt?: string | null
  langfuseHost?: string
}

/** Column labels for the before/after comparison, per lever + testcase shape. */
function sideLabels(kind: string, t: PerTraceScore): { before: string; after: string } {
  if (kind === 'model_downgrade') {
    return { before: 'Original model', after: t.candidate_label ? `Candidate · ${t.candidate_label}` : 'Candidate model' }
  }
  // prompt_compress (and any future prompt-level lever)
  if (!t.trace_id) return { before: 'Original prompt', after: 'Compressed prompt' }
  return { before: 'Original output', after: 'Compressed output' }
}

function traceLabel(t: PerTraceScore, index: number): string {
  if (!t.trace_id) return `Testcase ${index + 1} · prompt preview (no live trace)`
  return `Testcase ${index + 1} · trace ${t.trace_id.slice(0, 8)}…`
}

/**
 * Best-effort indentation for JSON-*looking* text that isn't actually valid
 * JSON (e.g. a backend bug embedded an unescaped inner object into an outer
 * string, like `{"content":"{"key":[...]}"}`). Because the input is malformed,
 * quote characters can't be reliably matched into string-literal spans (an
 * unescaped `"` inside what was meant to be a string looks identical to a real
 * boundary) — so this only ADDS newlines/indent around `{ } [ ] ,` and never
 * removes or reorders any existing character, which keeps it safe even when
 * brace-matching goes off the rails on genuinely broken input.
 */
function indentLoosely(text: string): string {
  let out = ''
  let depth = 0
  const indent = () => '  '.repeat(Math.max(depth, 0))
  for (const c of text) {
    if (c === '{' || c === '[') {
      depth++
      out += c + '\n' + indent()
    } else if (c === '}' || c === ']') {
      depth = Math.max(depth - 1, 0)
      out += '\n' + indent() + c
    } else if (c === ',') {
      out += c + '\n' + indent()
    } else {
      out += c
    }
  }
  return out
}

/**
 * Trace artifacts are stored as JSON-stringified text (sometimes with escaped
 * quotes/newlines baked in from a nested str()/json.dumps() on the backend).
 * Unescape and re-parse until it's a real object, then pretty-print — falls
 * back to a loosely-indented version of the unescaped text if it's not valid
 * JSON (rather than one flat unreadable line).
 */
function prettyPrint(text: string): string {
  let value: unknown = text
  for (let i = 0; i < 4 && typeof value === 'string'; i++) {
    const trimmed = value.trim()
    if (!(trimmed.startsWith('{') || trimmed.startsWith('['))) break
    try {
      value = JSON.parse(trimmed)
    } catch {
      break
    }
  }
  if (typeof value !== 'string') {
    try {
      return JSON.stringify(value, null, 2)
    } catch {
      // fall through to raw text below
    }
  }
  const unescaped = text.replace(/\\n/g, '\n').replace(/\\"/g, '"').replace(/\\t/g, '\t')
  const trimmed = unescaped.trim()
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) return indentLoosely(unescaped)
  return unescaped
}

function OutputPane({ label, text, tone }: { label: string; text?: string; tone: 'before' | 'after' }) {
  const cls = tone === 'after' ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-slate-50'
  return (
    <div className={`rounded-lg border ${cls} p-3 flex flex-col min-w-0`}>
      <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-1.5">{label}</p>
      {text ? (
        <pre className="text-[11px] text-slate-700 leading-relaxed whitespace-pre-wrap break-words max-h-48 overflow-y-auto font-mono m-0">
          {prettyPrint(text)}
        </pre>
      ) : (
        <p className="text-[11px] text-slate-400 italic">Not captured for this testcase.</p>
      )}
    </div>
  )
}

function TestcaseRow({
  t, index, kind, threshold, langfuseHost,
}: { t: PerTraceScore; index: number; kind: string; threshold: number; langfuseHost?: string }) {
  const [expanded, setExpanded] = useState(false)
  const passed = t.passed ?? t.score >= threshold
  const labels = sideLabels(kind, t)
  const traceUrl = langfuseHost && t.trace_id
    ? `${langfuseHost.replace(/\/$/, '')}/trace/${t.trace_id}`
    : null
  const hasDetail = Boolean(t.reasoning || t.input_preview || t.original_output || t.candidate_output)

  return (
    <div className="rounded-lg border border-slate-200 overflow-hidden">
      <button
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="w-full flex items-center gap-3 px-3 py-2.5 text-left hover:bg-slate-50 transition-colors"
      >
        {hasDetail
          ? (expanded ? <ChevronDown className="h-4 w-4 text-slate-400 shrink-0" /> : <ChevronRight className="h-4 w-4 text-slate-400 shrink-0" />)
          : <span className="w-4 shrink-0" />}
        <span
          className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-xs font-mono font-semibold shrink-0 ${
            passed ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'
          }`}
        >
          {passed ? <CheckCircle className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
          {t.score.toFixed(2)}
        </span>
        <span className="text-xs text-slate-500 shrink-0 hidden sm:inline">{traceLabel(t, index)}</span>
        {t.reasoning && (
          <span className="text-xs text-slate-600 truncate min-w-0 flex-1">{t.reasoning}</span>
        )}
      </button>

      {expanded && hasDetail && (
        <div className="border-t border-slate-100 px-3 py-3 space-y-3 bg-slate-50/40">
          {t.reasoning && (
            <div>
              <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-1">Judge reasoning</p>
              <p className="text-xs text-slate-700 leading-relaxed">{t.reasoning}</p>
            </div>
          )}
          {t.input_preview && (
            <div>
              <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-1">Request input</p>
              <pre className="text-[11px] text-slate-600 leading-relaxed whitespace-pre-wrap break-words max-h-32 overflow-y-auto font-mono rounded-lg border border-slate-200 bg-white p-2.5 m-0">
                {prettyPrint(t.input_preview)}
              </pre>
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <OutputPane label={labels.before} text={t.original_output} tone="before" />
            <OutputPane label={labels.after} text={t.candidate_output} tone="after" />
          </div>
          {traceUrl && (
            <a
              href={traceUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 hover:text-blue-700"
            >
              <ExternalLink className="h-3 w-3" />
              Open trace in Langfuse
            </a>
          )}
        </div>
      )}
    </div>
  )
}

export function EvalEvidenceModal({
  open, onClose, feature, kind, perTraceScores, threshold, evalScore, evalScoreAt, langfuseHost,
}: Props) {
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    if (open) setTimeout(() => setVisible(true), 10)
    else setVisible(false)
  }, [open])

  useEffect(() => {
    if (!open) return
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, onClose])

  if (!open) return null

  const meanPassed = evalScore !== null && evalScore >= threshold
  const evaluatedAt = evalScoreAt ? new Date(evalScoreAt) : null

  return createPortal(
    <>
      <div
        className={`fixed inset-0 z-[10000] bg-black/40 backdrop-blur-sm transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={onClose}
      />
      <div className="fixed inset-0 z-[10001] flex items-center justify-center p-4 pointer-events-none">
        <div
          className={`pointer-events-auto bg-white rounded-xl shadow-2xl w-full max-w-3xl max-h-[90vh] overflow-y-auto transition-all duration-200 ${
            visible ? 'opacity-100 scale-100' : 'opacity-0 scale-95'
          }`}
        >
          {/* Header */}
          <div className="flex items-start justify-between px-6 py-4 border-b border-slate-100 sticky top-0 bg-white z-10">
            <div className="min-w-0">
              <p className="text-sm font-semibold text-slate-800">Quality evaluation — {feature}</p>
              <p className="text-xs text-slate-500 mt-0.5">
                {perTraceScores.length} testcase{perTraceScores.length === 1 ? '' : 's'} evaluated ·{' '}
                mean {evalScore !== null ? evalScore.toFixed(2) : '—'}{' '}
                <span className={meanPassed ? 'text-emerald-600 font-semibold' : 'text-red-600 font-semibold'}>
                  {meanPassed ? `PASS (≥ ${threshold})` : `FAIL (< ${threshold})`}
                </span>
              </p>
              {evaluatedAt && (
                <p className="text-[11px] text-slate-400 mt-0.5">
                  Evaluated {evaluatedAt.toLocaleString()}
                </p>
              )}
            </div>
            <button
              onClick={onClose}
              aria-label="Close evaluation details"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors shrink-0"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Body */}
          <div className="px-6 py-4 space-y-2">
            <p className="text-xs text-slate-500 mb-1">
              Each testcase is a sampled request scored 0–1 by an LLM judge comparing the
              current output against the proposed optimization. Expand a row to see the
              reasoning and the before/after the judge compared.
            </p>
            {perTraceScores.length === 0 ? (
              <p className="text-sm text-slate-400 py-6 text-center">No per-testcase scores available yet.</p>
            ) : (
              perTraceScores.map((t, i) => (
                <TestcaseRow key={i} t={t} index={i} kind={kind} threshold={threshold} langfuseHost={langfuseHost} />
              ))
            )}
          </div>
        </div>
      </div>
    </>,
    document.body,
  )
}
