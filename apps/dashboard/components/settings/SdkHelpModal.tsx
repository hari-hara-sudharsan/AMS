'use client'
 
import { useState } from 'react'
import { Dialog, DialogPanel, DialogTitle } from '@headlessui/react'
import { X, Copy, Check, AlertTriangle, BookOpen, Lightbulb, CheckCircle2, ListChecks } from 'lucide-react'
import { InfoCallout } from '@/components/shared/InfoCallout'
import {
  SDK_HELP_TABS,
  SDK_HELP_REASSURANCE,
  SDK_HELP_ENDPOINTS,
  type SdkHelpStep,
  type SdkHelpTable,
} from '@/lib/sdkHelpContent'
 
interface Props {
  open: boolean
  onClose: () => void
}
 
function CodeBlock({ code }: { code: string }) {
  const [copied, setCopied] = useState(false)
 
  async function copy() {
    await navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
 
  return (
    <div className="relative group">
      <pre className="font-mono text-xs bg-slate-900 text-slate-100 rounded-lg p-4 overflow-x-auto">
        {code}
      </pre>
      <button
        onClick={copy}
        aria-label="Copy code"
        className="absolute top-2 right-2 text-slate-400 hover:text-slate-200 transition-colors"
      >
        {copied ? (
          <Check size={14} className="text-emerald-400" />
        ) : (
          <Copy size={14} />
        )}
      </button>
    </div>
  )
}
 
function HelpTable({ table }: { table: SdkHelpTable }) {
  return (
    <div className="rounded-lg border border-slate-200 overflow-hidden text-xs">
      <div
        className="grid bg-slate-50 border-b border-slate-200 px-4 py-2 text-[11px] font-semibold text-slate-400 uppercase tracking-wider"
        style={{ gridTemplateColumns: `repeat(${table.headers.length}, minmax(0, 1fr))` }}
      >
        {table.headers.map(h => (
          <span key={h}>{h}</span>
        ))}
      </div>
      {table.rows.map((row, i) => (
        <div
          key={i}
          className="grid px-4 py-2.5 border-b border-slate-100 last:border-0 items-start gap-2"
          style={{ gridTemplateColumns: `repeat(${table.headers.length}, minmax(0, 1fr))` }}
        >
          {row.map((cell, j) => (
            <span key={j} className={j === 0 ? 'font-mono text-slate-700' : 'text-slate-600'}>
              {cell}
            </span>
          ))}
        </div>
      ))}
    </div>
  )
}
 
function Step({ step, index }: { step: SdkHelpStep; index: number }) {
  return (
    <div className="relative space-y-2.5 pl-9">
      <span className="absolute left-0 top-0 flex h-6 w-6 items-center justify-center rounded-full bg-blue-600 text-[11px] font-semibold text-white shadow-sm">
        {index}
      </span>
      <h3 className="text-sm font-semibold text-slate-800">{step.title}</h3>
      {step.body && <p className="text-xs text-slate-500 leading-relaxed">{step.body}</p>}
      {step.instructions && step.instructions.length > 0 && (
        <ol className="space-y-1.5 text-xs text-slate-600">
          {step.instructions.map((line, i) => (
            <li key={i} className="flex gap-2 leading-relaxed">
              <span className="mt-0.5 shrink-0 font-mono text-[10px] font-semibold text-blue-500">
                {index}.{i + 1}
              </span>
              <span>{line}</span>
            </li>
          ))}
        </ol>
      )}
      {step.code && <CodeBlock code={step.code.code} />}
      {step.result && (
        <div className="flex items-start gap-2 rounded-lg border border-emerald-100 bg-emerald-50/60 px-3 py-2 text-xs text-emerald-800">
          <CheckCircle2 size={13} className="mt-0.5 shrink-0 text-emerald-500" />
          <span>
            <span className="font-semibold">Expected result: </span>
            {step.result}
          </span>
        </div>
      )}
      {step.table && <HelpTable table={step.table} />}
      {step.gotcha && (
        <div className="flex items-start gap-2 rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-xs text-amber-800">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          <span>{step.gotcha}</span>
        </div>
      )}
      {step.info && <InfoCallout message={step.info} />}
    </div>
  )
}
 
export default function SdkHelpModal({ open, onClose }: Props) {
  const [activeTab, setActiveTab] = useState(SDK_HELP_TABS[0].id)
  const tab = SDK_HELP_TABS.find(t => t.id === activeTab) ?? SDK_HELP_TABS[0]
 
  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <div className="fixed inset-0 bg-black/40 backdrop-blur-sm" aria-hidden="true" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="bg-white rounded-2xl shadow-2xl w-full max-w-4xl max-h-[85vh] flex flex-col">
          {/* Header */}
          <div className="flex items-start gap-3 px-5 py-4 border-b border-slate-100">
            <div className="w-8 h-8 rounded-lg bg-slate-100 flex items-center justify-center shrink-0">
              <BookOpen size={15} className="text-slate-500" />
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-base font-semibold text-slate-900">
                SDK Setup Guide
              </DialogTitle>
              <p className="text-xs text-slate-400 mt-0.5">
                Install and route the AE SDK across frameworks.
              </p>
            </div>
            <button
              onClick={onClose}
              aria-label="Close"
              className="ml-auto text-slate-400 hover:text-slate-600 transition-colors"
            >
              <X size={18} />
            </button>
          </div>
 
          {/* Scrollable body */}
          <div className="overflow-y-auto px-5 py-4 space-y-4">
            {/* Reassurance strip + endpoint table */}
            <p className="text-xs text-slate-600 leading-relaxed">{SDK_HELP_REASSURANCE}</p>
            <HelpTable table={SDK_HELP_ENDPOINTS} />
 
            {/* Tab bar */}
            <div className="overflow-x-auto [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden">
              <div className="flex gap-1 bg-slate-100 rounded-xl p-1 w-max min-w-full">
                {SDK_HELP_TABS.map(t => {
                  const Icon = t.icon
                  const active = t.id === activeTab
                  return (
                    <button
                      key={t.id}
                      onClick={() => setActiveTab(t.id)}
                      aria-pressed={active}
                      className={`text-xs font-medium px-3 py-1.5 rounded-lg flex items-center gap-1.5 whitespace-nowrap flex-shrink-0 transition-colors
                        ${active
                          ? 'bg-white text-slate-900 shadow-sm'
                          : 'text-slate-500 hover:text-slate-700'
                        }`}
                    >
                      <Icon size={13} />
                      {t.label}
                    </button>
                  )
                })}
              </div>
            </div>
 
            {/* Active tab content */}
            <div className="space-y-5">
              {tab.plain && (
                <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3">
                  <Lightbulb size={15} className="mt-0.5 shrink-0 text-emerald-600" />
                  <div className="min-w-0">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700">
                      In plain terms
                    </p>
                    <p className="mt-0.5 text-xs leading-relaxed text-emerald-900">{tab.plain}</p>
                  </div>
                </div>
              )}
              <p className="text-xs text-slate-500 italic">{tab.intro}</p>
              {tab.prerequisites && tab.prerequisites.length > 0 && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                  <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <ListChecks size={13} />
                    Before you start
                  </p>
                  <ul className="mt-2 space-y-1 text-xs text-slate-600">
                    {tab.prerequisites.map((p, i) => (
                      <li key={i} className="flex gap-2">
                        <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-slate-400" />
                        <span>{p}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="space-y-6 border-l border-slate-100 pl-1">
                {tab.steps.map((step, i) => (
                  <Step key={i} step={step} index={i + 1} />
                ))}
              </div>
            </div>
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
 