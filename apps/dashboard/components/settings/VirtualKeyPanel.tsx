'use client'

import { useState } from 'react'
import { Copy, Check, KeyRound } from 'lucide-react'
import { api } from '@/lib/api'

interface Props { projectId: string }

type Msg = { type: 'success' | 'error'; text: string }

const DURATIONS = ['1d', '7d', '30d']

const inputCls = 'rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none w-full'
const selectCls = 'rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none'

export default function VirtualKeyPanel({ projectId }: Props) {
  const [maxBudget, setMaxBudget] = useState('')
  const [budgetDuration, setBudgetDuration] = useState('30d')
  const [tags, setTags] = useState('')
  const [loading, setLoading] = useState(false)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [virtualKey, setVirtualKey] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  async function create() {
    if (!projectId) { setMsg({ type: 'error', text: 'Select a project first' }); return }
    if (!maxBudget || isNaN(parseFloat(maxBudget))) { setMsg({ type: 'error', text: 'Valid max budget required' }); return }
    setLoading(true); setMsg(null); setVirtualKey(null)
    try {
      const parsedTags = tags.split(',').map(t => t.trim()).filter(Boolean)
      const res = await api.controlPlane.createVirtualKey(projectId, {
        max_budget: parseFloat(maxBudget),
        budget_duration: budgetDuration,
        tags: parsedTags,
      })
      setVirtualKey(res.virtual_key)
      setMsg({ type: 'success', text: `Virtual key created — $${res.max_budget} / ${res.budget_duration}. Copy it now.` })
      setMaxBudget(''); setTags('')
    } catch (e) {
      setMsg({ type: 'error', text: e instanceof Error ? e.message : 'Create failed' })
    } finally { setLoading(false) }
  }

  async function copyKey() {
    if (!virtualKey) return
    await navigator.clipboard.writeText(virtualKey)
    setCopied(true); setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-4 py-3 border-b border-slate-100">
        <span className="text-sm font-semibold text-slate-800">Create LiteLLM Virtual Key</span>
        <p className="text-xs text-slate-400 mt-0.5">Creates a project-scoped <code className="bg-slate-100 px-1 rounded">sk-…</code> key with a spend cap.</p>
      </div>
      <div className="px-4 py-4 space-y-4">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Max Budget (USD)</label>
            <input type="number" min="0" step="0.01" value={maxBudget} placeholder="50.00"
              onChange={e => setMaxBudget(e.target.value)} className={inputCls} />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Budget Duration</label>
            <select value={budgetDuration} onChange={e => setBudgetDuration(e.target.value)} className={selectCls}>
              {DURATIONS.map(d => <option key={d} value={d}>{d}</option>)}
            </select>
          </div>
          <div className="col-span-2 sm:col-span-1">
            <label className="block text-xs font-medium text-slate-500 mb-1">Tags</label>
            <input type="text" value={tags} placeholder="team:eng, env:prod"
              onChange={e => setTags(e.target.value)} className={inputCls} />
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button onClick={create} disabled={loading}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
            <KeyRound size={12} />{loading ? 'Creating…' : 'Create Virtual Key'}
          </button>
          {msg && (
            <span className={`text-xs ${msg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{msg.text}</span>
          )}
        </div>
        {virtualKey && (
          <div className="flex items-center gap-2 bg-slate-50 rounded-lg border border-slate-200 px-3 py-2 max-w-lg">
            <code className="flex-1 text-xs font-mono text-slate-800 break-all">{virtualKey}</code>
            <button onClick={copyKey} className="flex-shrink-0 text-slate-400 hover:text-slate-700 transition-colors">
              {copied ? <Check size={14} className="text-emerald-600" /> : <Copy size={14} />}
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
