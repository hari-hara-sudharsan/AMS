'use client'

import { useState } from 'react'
import { createPortal } from 'react-dom'
import { ChevronDown, ChevronRight, ListChecks, X } from 'lucide-react'

type Sample = Record<string, unknown>

function contentText(value: unknown): string | null {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) {
    const parts = value
      .map(part => contentText(part))
      .filter((part): part is string => Boolean(part))
    return parts.length ? parts.join('\n') : null
  }
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.text === 'string') return record.text
    const directContent = contentText(record.content)
    if (directContent != null) return directContent
    const messageContent = contentText(record.message)
    if (messageContent != null) return messageContent
    const messagesContent = contentText(record.messages)
    if (messagesContent != null) return messagesContent
    const choicesContent = contentText(record.choices)
    if (choicesContent != null) return choicesContent
  }
  return null
}

function formatEvidenceText(text: string): string {
  let value: unknown = text
  // Langfuse can persist an object JSON-encoded one or more times. Unwrap it
  // before display so literal "\\n" becomes a real newline and JSON is readable.
  for (let i = 0; i < 3 && typeof value === 'string'; i++) {
    const trimmed = value.trim()
    if (!(trimmed.startsWith('{') || trimmed.startsWith('[') || (trimmed.startsWith('"') && trimmed.endsWith('"')))) break
    try { value = JSON.parse(trimmed) } catch { break }
  }
  // Trace output is commonly an OpenAI/Langfuse response envelope. Show the
  // actual model text instead of its transport metadata and JSON structure.
  const content = contentText(value)
  if (content != null) return content
  const formatted = typeof value !== 'string'
    ? (() => { try { return JSON.stringify(value, null, 2) } catch { return String(value) } })()
    : value
  // Keep the enclosing JSON indented, but render escaped line-breaks embedded
  // in captured prompt/content strings as the line-breaks users actually sent.
  return formatted.replace(/\\n/g, '\n').replace(/\\t/g, '\t').replace(/\\"/g, '"')
}

function words(text: string): Set<string> {
  return new Set((text.toLowerCase().match(/[\p{L}\p{N}_-]+/gu) ?? []))
}

function sharedWords(texts: string[]): Set<string> {
  const nonEmpty = texts.filter(Boolean).map(words)
  if (nonEmpty.length < 2) return new Set()
  return nonEmpty.slice(1).reduce((shared, current) => (
    new Set([...shared].filter(word => current.has(word)))
  ), new Set(nonEmpty[0]))
}

function HighlightedText({ text, matching }: { text: string; matching?: Set<string> }) {
  if (!matching?.size) return <>{text}</>
  return <>{text.split(/(\s+)/).map((part, index) => {
    const normalized = part.toLowerCase().replace(/[^\p{L}\p{N}_-]/gu, '')
    return normalized && matching.has(normalized)
      ? <mark key={index} className="rounded bg-amber-200 px-0.5 text-slate-800">{part}</mark>
      : <span key={index}>{part}</span>
  })}</>
}

function CodePane({ label, value, tone = 'before', matching }: { label: string; value: unknown; tone?: 'before' | 'after'; matching?: Set<string> }) {
  const text = typeof value === 'string' ? formatEvidenceText(value) : ''
  return <div className={`rounded-lg border p-3 min-w-0 ${tone === 'after' ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-slate-50'}`}><p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</p><pre className="m-0 max-h-48 overflow-y-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-slate-700">{text ? <HighlightedText text={text} matching={matching} /> : 'Not captured.'}</pre></div>
}

function SampleRow({ sample, index, kind }: { sample: Sample; index: number; kind: string }) {
  const [open, setOpen] = useState(false)
  const metric = kind === 'verbose_output' ? `${Math.round(Number(sample.preamble_share ?? 0) * 100)}% wrapper` : kind === 'context_chain' ? `${Number(sample.growth_ratio ?? 0).toFixed(1)}× growth` : kind === 'parent_child_overlap' ? `${Math.round(Number(sample.overlap_ratio ?? 0) * 100)}% overlap` : `${Math.round(Number(sample.similarity ?? 0) * 100)}% similar`
  const parent = sample.parent as Sample | undefined
  const child = sample.child as Sample | undefined
  const shared = kind === 'parent_child_overlap' ? new Set([...words(String(parent?.input ?? ''))].filter(word => words(String(child?.input ?? '')).has(word))) : undefined
  const suggested = typeof sample.suggested_context === 'string'
    ? sample.suggested_context
    : String(child?.input ?? '').split(/\s+/).filter(word => !words(String(parent?.input ?? '')).has(word.toLowerCase().replace(/[^\p{L}\p{N}_-]/gu, ''))).join(' ')
  const hops = (sample.hops as Sample[] | undefined) ?? []
  const siblings = (sample.siblings as Sample[] | undefined) ?? []
  const siblingMatching = kind === 'sibling_output_similarity'
    ? sharedWords(siblings.map(sibling => String(sibling.output ?? '')))
    : undefined
  return <div className="overflow-hidden rounded-lg border border-slate-200"><button onClick={() => setOpen(v => !v)} className="flex w-full items-center gap-3 px-3 py-2.5 text-left transition-colors hover:bg-slate-50">{open ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}<span className="rounded bg-indigo-100 px-2 py-0.5 font-mono text-xs font-semibold text-indigo-800">{metric}</span><span className="text-xs text-slate-500">Sample {index + 1} · trace {String(sample.trace_id ?? 'unavailable').slice(0, 8)}…</span></button>{open && <div className="space-y-3 border-t border-slate-100 bg-slate-50/40 px-3 py-3">{kind === 'verbose_output' && <div className="grid gap-2 sm:grid-cols-2"><CodePane label="Original response" value={sample.output} /><CodePane label="Structured payload" value={sample.json_payload} tone="after" /></div>}{kind === 'context_chain' && <><p className="text-xs text-slate-500"><span className="rounded bg-amber-200 px-1 text-slate-700">Highlighted text</span> is repeated context carried from the previous hop. Each hop is compared with the hop immediately before it.</p>{hops.map((hop, i) => { const previous = hops[i - 1]; const matching = previous ? new Set([...words(String(previous.input ?? ''))].filter(word => words(String(hop.input ?? '')).has(word))) : undefined; return <CodePane key={i} label={`Context shared with hop ${i + 1} · ${Number(hop.input_tokens ?? 0).toLocaleString()} input tokens`} value={hop.input} matching={matching} /> })}</>}{kind === 'parent_child_overlap' && <><p className="text-xs text-slate-500"><span className="rounded bg-amber-200 px-1 text-slate-700">Highlighted text</span> is copied verbatim between the parent and spawned agent.</p><div className="grid gap-2 sm:grid-cols-2"><CodePane label="Parent context" value={parent?.input} matching={shared} /><CodePane label="Context shared with spawned agent" value={child?.input} tone="after" matching={shared} /></div><CodePane label={`Suggested focused handoff · ${sample.suggested_context_source === 'llm' ? 'LLM generated' : 'sequence-diff fallback'}`} value={suggested} tone="after" /><p className="text-[11px] text-slate-500">Review before applying: the suggestion removes duplicated context and may need parent facts added back.</p></>}{kind === 'sibling_output_similarity' && <><p className="text-xs text-slate-500"><span className="rounded bg-amber-200 px-1 text-slate-700">Highlighted text</span> appears in every sibling output.</p><div className="grid gap-2 sm:grid-cols-2">{siblings.map((sibling, i) => <CodePane key={i} label={`Sibling ${i + 1} output`} value={sibling.output} matching={siblingMatching} />)}</div></>}</div>}</div>
}

export function DetectionEvidenceButton({ evidence, feature, aggregateOverlap }: { evidence: unknown; feature: string; aggregateOverlap?: number | null }) {
  const [open, setOpen] = useState(false)
  const data = (() => {
    if (typeof evidence !== 'string') return evidence as { kind?: string; samples?: Sample[]; aggregate_overlap_ratio?: number } | null
    try {
      const parsed = JSON.parse(evidence)
      return parsed as { kind?: string; samples?: Sample[]; aggregate_overlap_ratio?: number } | null
    } catch {
      return null
    }
  })()
  if (!data?.samples?.length) return null
  const average = aggregateOverlap ?? (typeof data.aggregate_overlap_ratio === 'number' ? data.aggregate_overlap_ratio : null)
  return <><button onClick={() => setOpen(true)} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-50"><ListChecks className="h-3.5 w-3.5" />View {data.samples.length} detection sample{data.samples.length === 1 ? '' : 's'}</button>{open && createPortal(<><div className="fixed inset-0 z-[10000] bg-black/40 backdrop-blur-sm" onClick={() => setOpen(false)} /><div className="pointer-events-none fixed inset-0 z-[10001] flex items-center justify-center p-4"><div className="pointer-events-auto max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white shadow-2xl"><div className="sticky top-0 z-10 flex items-start justify-between border-b border-slate-100 bg-white px-6 py-4"><div><p className="text-sm font-semibold text-slate-800">Detection evidence — {feature}</p><p className="mt-0.5 text-xs text-slate-500">{data.samples.length} strongest triggering observation{data.samples.length === 1 ? '' : 's'} retained from the rule evaluation.</p>{data.kind === 'parent_child_overlap' && average !== null && <p className="mt-1 text-[11px] text-slate-500">Action-item average: <strong className="text-slate-700">{Math.round(average * 100)}%</strong> across all spawns. Each row shows that individual trace, so its percentage can be higher.</p>}</div><button onClick={() => setOpen(false)} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"><X className="h-4 w-4" /></button></div><div className="space-y-2 px-6 py-4">{data.samples.map((sample, index) => <SampleRow key={index} sample={sample} index={index} kind={data.kind ?? ''} />)}</div></div></div></>, document.body)}</>
}
