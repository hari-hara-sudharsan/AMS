'use client'

import { useState, useEffect, useCallback } from 'react'
import { RefreshCw, Plus } from 'lucide-react'
import { api } from '@/lib/api'
import type { BudgetVersion } from '@/lib/types'

interface Props { projectId: string }
type Msg = { type: 'success' | 'error'; text: string }

const SCOPE_TYPES = ['project', 'team', 'feature', 'env', 'agent']
const PERIODS = ['day', 'week', 'month']
const ACTIONS = ['block', 'warn']

const inputCls = 'rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none w-full'
const selectCls = 'rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none w-full'

export default function BudgetPanel({ projectId }: Props) {
  const [versions, setVersions] = useState<BudgetVersion[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [listMsg, setListMsg] = useState<Msg | null>(null)
  const [scopeType, setScopeType] = useState('project')
  const [scopeValue, setScopeValue] = useState('')
  const [limitUsd, setLimitUsd] = useState('')
  const [period, setPeriod] = useState('month')
  const [action, setAction] = useState('block')
  const [createLoading, setCreateLoading] = useState(false)
  const [createMsg, setCreateMsg] = useState<Msg | null>(null)

  const load = useCallback(async () => {
    if (!projectId) return
    setListLoading(true); setListMsg(null)
    try {
      const data = await api.controlPlane.listBudgets(projectId)
      setVersions(Array.isArray(data) ? data : [])
    } catch (e) {
      setListMsg({ type: 'error', text: e instanceof Error ? e.message : 'Failed to load budgets' })
    } finally { setListLoading(false) }
  }, [projectId])

  useEffect(() => { load() }, [load])

  async function createBudget() {
    if (!projectId) { setCreateMsg({ type: 'error', text: 'Select a project first' }); return }
    if (!scopeValue.trim()) { setCreateMsg({ type: 'error', text: 'Scope value required' }); return }
    if (!limitUsd || isNaN(parseFloat(limitUsd))) { setCreateMsg({ type: 'error', text: 'Valid limit (USD) required' }); return }
    setCreateLoading(true); setCreateMsg(null)
    try {
      await api.controlPlane.createBudget({ scope_type: scopeType, scope_value: scopeValue.trim(), limit_usd: parseFloat(limitUsd), period, action })
      setCreateMsg({ type: 'success', text: 'Budget created and pushed to gateway' })
      setScopeValue(''); setLimitUsd(''); load()
    } catch (e) {
      setCreateMsg({ type: 'error', text: e instanceof Error ? e.message : 'Create failed' })
    } finally { setCreateLoading(false) }
  }

  return (
    <div className="space-y-4">
      {/* Budget list */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">Budget Rules</span>
          <button onClick={load} disabled={listLoading} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-600 disabled:opacity-40 transition-colors">
            <RefreshCw size={11} className={listLoading ? 'animate-spin' : ''} /> Refresh
          </button>
        </div>
        {listMsg && (
          <div className="mx-4 my-3 px-3 py-2 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">{listMsg.text}</div>
        )}
        {!projectId && <p className="px-4 py-6 text-xs text-slate-400 text-center">Select a project to view budgets.</p>}
        {projectId && versions.length === 0 && !listLoading && (
          <p className="px-4 py-6 text-xs text-slate-400 text-center">No budgets configured for this project.</p>
        )}
        {versions.length > 0 && (
          <table className="w-full text-xs">
            <thead><tr className="border-b border-slate-100 bg-slate-50">
              {['Scope Type','Scope Value','Limit (USD)','Period','Action'].map(h => (
                <th key={h} className="px-4 py-2 text-left font-medium text-slate-500">{h}</th>
              ))}
            </tr></thead>
            <tbody>
              {versions.map(v => (
                <tr key={v.id} className="border-b border-slate-50 hover:bg-slate-50 transition-colors">
                  <td className="px-4 py-2.5"><span className="px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 font-medium">{v.scope_type}</span></td>
                  <td className="px-4 py-2.5 font-mono text-slate-600">{v.scope_value}</td>
                  <td className="px-4 py-2.5 font-semibold text-slate-800">${v.limit_usd?.toFixed(2) ?? '—'}</td>
                  <td className="px-4 py-2.5 text-slate-600">{v.period}</td>
                  <td className="px-4 py-2.5">
                    <span className={`px-2 py-0.5 rounded-full font-medium ${v.action === 'block' ? 'bg-red-50 text-red-700' : 'bg-amber-50 text-amber-700'}`}>{v.action}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Create form */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">Create Budget Rule</span>
        </div>
        <div className="px-4 py-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Scope Type</label>
            <select value={scopeType} onChange={e => setScopeType(e.target.value)} className={selectCls}>
              {SCOPE_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Scope Value</label>
            <input type="text" value={scopeValue} placeholder="e.g. summarize" onChange={e => setScopeValue(e.target.value)} className={inputCls} />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Limit (USD)</label>
            <input type="number" min="0" step="0.01" value={limitUsd} placeholder="100.00" onChange={e => setLimitUsd(e.target.value)} className={inputCls} />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Period</label>
            <select value={period} onChange={e => setPeriod(e.target.value)} className={selectCls}>
              {PERIODS.map(p => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Action on Exceed</label>
            <select value={action} onChange={e => setAction(e.target.value)} className={selectCls}>
              {ACTIONS.map(a => <option key={a} value={a}>{a}</option>)}
            </select>
          </div>
        </div>
        <div className="px-4 pb-4 flex items-center gap-3">
          <button onClick={createBudget} disabled={createLoading}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
            <Plus size={12} />{createLoading ? 'Creating…' : 'Create Budget'}
          </button>
          {createMsg && (
            <span className={`text-xs ${createMsg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{createMsg.text}</span>
          )}
        </div>
      </div>
    </div>
  )
}
