'use client'

import { useState, useEffect, useCallback } from 'react'
import { RefreshCw, RotateCcw, ArrowUpCircle, Layers, Copy, Check } from 'lucide-react'
import { api } from '@/lib/api'
import type { RoutingTableVersion } from '@/lib/types'

interface Props { projectId: string }
type Msg = { type: 'success' | 'error'; text: string }

// Canonical 3-tier routing configuration served by the AEP LiteLLM gateway
// (mirrors services/gateway/proxy_config.remote.yaml). SDK clients call the
// tier alias (e.g. "tier-auto"); the router resolves it to a Gemini model.
interface TierDef {
  tier: string
  model: string
  label: string
  inputCostPerToken: number
  outputCostPerToken: number
}
const TIER_CONFIG: TierDef[] = [
  { tier: 'tier-high', model: 'gemini/gemini-3.1-pro-preview', label: 'Highest quality (frontier)', inputCostPerToken: 0.0000035, outputCostPerToken: 0.0000105 },
  { tier: 'tier-mid',  model: 'gemini/gemini-3-flash-preview', label: 'Balanced',                   inputCostPerToken: 0.0000005, outputCostPerToken: 0.0000015 },
  { tier: 'tier-low',  model: 'gemini/gemini-3.1-flash-lite',  label: 'Cheapest / fastest',          inputCostPerToken: 0.0000001, outputCostPerToken: 0.0000004 },
]
const ROUTING_STRATEGY = 'usage-based-routing-v2'

// Pretty-printed YAML view of the live tier→model routing config.
function buildTierYaml(): string {
  const lines: string[] = ['model_list:']
  for (const t of TIER_CONFIG) {
    lines.push(
      `  - model_name: ${t.tier}`,
      `    litellm_params:`,
      `      model: ${t.model}`,
      `      api_key: os.environ/GEMINI_API_KEY`,
      `    model_info:`,
      `      tier: paid`,
      `      metadata:`,
      `        input_cost_per_token: ${t.inputCostPerToken}`,
      `        output_cost_per_token: ${t.outputCostPerToken}`,
    )
  }
  // tier-auto: one virtual model with all three deployments; router picks one.
  lines.push(
    '',
    '  # tier-auto: one virtual model with 3 deployments; the router picks',
    `  # high / mid / low via ${ROUTING_STRATEGY}.`,
  )
  for (const t of TIER_CONFIG) {
    lines.push(
      `  - model_name: tier-auto`,
      `    litellm_params:`,
      `      model: ${t.model}`,
      `      api_key: os.environ/GEMINI_API_KEY`,
    )
  }
  lines.push('', 'router_settings:', `  routing_strategy: ${ROUTING_STRATEGY}`)
  return lines.join('\n')
}
const TIER_YAML = buildTierYaml()

const DEFAULT_PAYLOAD = JSON.stringify(
  {
    model_name: 'tier-mid',
    litellm_params: { model: 'gemini/gemini-3-flash-preview', api_key: 'os.environ/GEMINI_API_KEY' },
    model_info: { tier: 'paid' },
  },
  null, 2,
)

export default function RoutingTablePanel({ projectId }: Props) {
  const [versions, setVersions] = useState<RoutingTableVersion[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [listMsg, setListMsg] = useState<Msg | null>(null)
  const [payloadJson, setPayloadJson] = useState(DEFAULT_PAYLOAD)
  const [createLoading, setCreateLoading] = useState(false)
  const [createMsg, setCreateMsg] = useState<Msg | null>(null)
  const [revertingId, setRevertingId] = useState<string | null>(null)
  const [revertMsg, setRevertMsg] = useState<Msg | null>(null)
  const [copied, setCopied] = useState(false)

  const copyYaml = async () => {
    try {
      await navigator.clipboard.writeText(TIER_YAML)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { /* clipboard unavailable */ }
  }

  const load = useCallback(async () => {
    if (!projectId) return
    setListLoading(true); setListMsg(null)
    try {
      const data = await api.controlPlane.listRoutingTables(projectId)
      setVersions(Array.isArray(data) ? data : [])
    } catch (e) {
      setListMsg({ type: 'error', text: e instanceof Error ? e.message : 'Failed to load routing tables' })
    } finally { setListLoading(false) }
  }, [projectId])

  useEffect(() => { load() }, [load])

  async function createRoutingTable() {
    if (!projectId) { setCreateMsg({ type: 'error', text: 'Select a project first' }); return }
    let parsed: Record<string, unknown>
    try { parsed = JSON.parse(payloadJson) } catch { setCreateMsg({ type: 'error', text: 'Invalid JSON payload' }); return }
    setCreateLoading(true); setCreateMsg(null)
    try {
      const res = await api.controlPlane.createRoutingTable(parsed)
      setCreateMsg({ type: 'success', text: `Routing table v${res.version} created — ${res.status}` })
      load()
    } catch (e) {
      setCreateMsg({ type: 'error', text: e instanceof Error ? e.message : 'Create failed' })
    } finally { setCreateLoading(false) }
  }

  async function revert(versionId: string) {
    if (!projectId) { setRevertMsg({ type: 'error', text: 'Project ID required' }); return }
    setRevertingId(versionId); setRevertMsg(null)
    try {
      const res = await api.controlPlane.revertRoutingTable(versionId, projectId)
      setRevertMsg({ type: 'success', text: `Reverted to v${res.version} — ${res.status}` })
      load()
    } catch (e) {
      setRevertMsg({ type: 'error', text: e instanceof Error ? e.message : 'Revert failed' })
    } finally { setRevertingId(null) }
  }

  function fmtDate(iso?: string) {
    if (!iso) return '—'
    return new Date(iso).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
  }

  return (
    <div className="space-y-4">
      {/* Tier & Model routing configuration (live gateway config) */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <Layers size={13} className="text-slate-400" />
            <span className="text-sm font-semibold text-slate-800">Tier &amp; Model Routing Configuration</span>
          </div>
          <span className="text-[11px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 font-medium">
            {ROUTING_STRATEGY}
          </span>
        </div>

        {/* Tier → model table */}
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-slate-100 bg-slate-50">
              <th className="px-4 py-2 text-left font-medium text-slate-500">Tier</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Model</th>
              <th className="px-4 py-2 text-left font-medium text-slate-500">Use</th>
              <th className="px-4 py-2 text-right font-medium text-slate-500">Input $/1K tok</th>
              <th className="px-4 py-2 text-right font-medium text-slate-500">Output $/1K tok</th>
            </tr>
          </thead>
          <tbody>
            {TIER_CONFIG.map(t => (
              <tr key={t.tier} className="border-b border-slate-50 last:border-0">
                <td className="px-4 py-2.5">
                  <span className="font-mono font-semibold text-slate-700">{t.tier}</span>
                </td>
                <td className="px-4 py-2.5 font-mono text-slate-600">{t.model.replace('gemini/', '')}</td>
                <td className="px-4 py-2.5 text-slate-500">{t.label}</td>
                <td className="px-4 py-2.5 text-right font-mono text-slate-600">${(t.inputCostPerToken * 1000).toFixed(4)}</td>
                <td className="px-4 py-2.5 text-right font-mono text-slate-600">${(t.outputCostPerToken * 1000).toFixed(4)}</td>
              </tr>
            ))}
            <tr className="border-t border-slate-100 bg-slate-50/60">
              <td className="px-4 py-2.5">
                <span className="font-mono font-semibold text-slate-700">tier-auto</span>
              </td>
              <td className="px-4 py-2.5 text-slate-500" colSpan={4}>
                Router picks high / mid / low automatically by live load ({ROUTING_STRATEGY}).
              </td>
            </tr>
          </tbody>
        </table>

        {/* Raw YAML */}
        <div className="border-t border-slate-100">
          <div className="flex items-center justify-between px-4 py-2 bg-slate-50">
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">YAML config</span>
            <button onClick={copyYaml} className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-600 transition-colors">
              {copied ? <Check size={11} className="text-emerald-600" /> : <Copy size={11} />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <pre className="px-4 py-3 text-[11px] leading-relaxed font-mono text-slate-700 bg-slate-50/40 overflow-x-auto whitespace-pre">{TIER_YAML}</pre>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">Routing Table Versions</span>
          <button onClick={load} disabled={listLoading} className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-600 disabled:opacity-40 transition-colors">
            <RefreshCw size={11} className={listLoading ? 'animate-spin' : ''} /> Refresh
          </button>
        </div>
        {(listMsg || revertMsg) && (
          <div className={`mx-4 my-3 px-3 py-2 rounded-lg text-xs border ${(revertMsg || listMsg)?.type === 'success' ? 'bg-emerald-50 border-emerald-200 text-emerald-700' : 'bg-red-50 border-red-200 text-red-700'}`}>
            {revertMsg?.text ?? listMsg?.text}
          </div>
        )}
        {!projectId && <p className="px-4 py-6 text-xs text-slate-400 text-center">Select a project to view routing tables.</p>}
        {projectId && versions.length === 0 && !listLoading && (
          <p className="px-4 py-6 text-xs text-slate-400 text-center">No routing tables configured for this project.</p>
        )}
        {versions.length > 0 && (
          <table className="w-full text-xs">
            <thead><tr className="border-b border-slate-100 bg-slate-50">
              {['Version','Status','Applied At',''].map((h,i) => (
                <th key={i} className="px-4 py-2 text-left font-medium text-slate-500">{h}</th>
              ))}
            </tr></thead>
            <tbody>
              {versions.map(v => (
                <tr key={v.id} className="border-b border-slate-50 hover:bg-slate-50 transition-colors">
                  <td className="px-4 py-2.5 font-mono font-semibold text-slate-700">v{v.version}</td>
                  <td className="px-4 py-2.5">
                    <span className={`px-2 py-0.5 rounded-full font-medium ${v.active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>
                      {v.active ? 'active' : 'inactive'}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-slate-500">{fmtDate(v.applied_at)}</td>
                  <td className="px-4 py-2.5">
                    {!v.active && (
                      <button onClick={() => revert(v.id)} disabled={revertingId === v.id}
                        className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800 disabled:opacity-40 transition-colors">
                        <RotateCcw size={11} /> Revert
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">Push New Routing Table</span>
          <p className="text-xs text-slate-400 mt-0.5">LiteLLM model config payload (JSON)</p>
        </div>
        <div className="px-4 py-3">
          <textarea value={payloadJson} onChange={e => setPayloadJson(e.target.value)} rows={10}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-xs font-mono text-slate-900 focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none resize-y bg-slate-50" />
        </div>
        <div className="px-4 pb-4 flex items-center gap-3">
          <button onClick={createRoutingTable} disabled={createLoading}
            className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
            <ArrowUpCircle size={12} />{createLoading ? 'Pushing…' : 'Push Routing Table'}
          </button>
          {createMsg && (
            <span className={`text-xs ${createMsg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{createMsg.text}</span>
          )}
        </div>
      </div>
    </div>
  )
}
